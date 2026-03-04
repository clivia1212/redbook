"""
小红书内容工坊 - Web 服务端

功能：采集 → 分析排名 → 内容拆解 → AI 仿写 → 一键发布
运行：python app.py  或  uvicorn app:app --reload
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
from typing import Any

import subprocess
import time

from fastapi import FastAPI, HTTPException, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

# ── 日志 ─────────────────────────────────────────────────────────────────────
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
logger = logging.getLogger(__name__)

# ── 应用 ─────────────────────────────────────────────────────────────────────
app = FastAPI(title="小红书内容工坊", version="2.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

BASE_DIR = Path(__file__).parent
OUTPUTS_DIR = BASE_DIR / "outputs"
OUTPUTS_DIR.mkdir(exist_ok=True)
UPLOAD_DIR = OUTPUTS_DIR / "uploads"
UPLOAD_DIR.mkdir(exist_ok=True)
GENERATIONS_DIR = OUTPUTS_DIR / "generations"
GENERATIONS_DIR.mkdir(exist_ok=True)

# 静态文件 & 模板
TEMPLATES_DIR = BASE_DIR / "templates"
TEMPLATES_DIR.mkdir(exist_ok=True)
STATIC_DIR = BASE_DIR / "static"
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# MCP 配置
MCP_URL = os.getenv("MCP_URL", "http://localhost:18060/mcp")
MCP_BINARY = str(BASE_DIR / "xiaohongshu-mcp-darwin-arm64")
_mcp_proc: subprocess.Popen | None = None


@app.on_event("startup")
async def startup_event():
    """应用启动时确保 MCP 服务已运行，初始化 CMS 数据库。"""
    _ensure_mcp_running()
    try:
        from xhs_cms.db import init_db
        init_db()
    except Exception as e:
        logger.warning("CMS 数据库初始化失败: %s", e)


def _ensure_mcp_running() -> None:
    """若 MCP 服务未运行，自动启动本地二进制。"""
    global _mcp_proc
    import httpx as _httpx
    try:
        with _httpx.Client(timeout=2) as c:
            r = c.post(MCP_URL.replace("/mcp", "/mcp"),
                       json={"jsonrpc": "2.0", "id": 0, "method": "initialize",
                             "params": {"protocolVersion": "2024-11-05",
                                        "clientInfo": {"name": "probe", "version": "0"},
                                        "capabilities": {}}},
                       headers={"Content-Type": "application/json",
                                "Accept": "application/json, text/event-stream"})
        if r.status_code == 200:
            logger.info("MCP 服务已就绪: %s", MCP_URL)
            return
    except Exception:
        pass

    binary = Path(MCP_BINARY)
    if not binary.exists():
        logger.warning("MCP 二进制不存在: %s，部分功能不可用", MCP_BINARY)
        return
    try:
        _mcp_proc = subprocess.Popen(
            [str(binary)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        time.sleep(3)
        logger.info("MCP 服务已启动 (pid=%s)", _mcp_proc.pid)
    except Exception as e:
        logger.warning("MCP 服务启动失败: %s", e)


@app.on_event("shutdown")
async def shutdown_event():
    global _mcp_proc
    if _mcp_proc:
        _mcp_proc.terminate()
        logger.info("MCP 服务已停止")

# CMS 路由
try:
    from xhs_cms.routes import router as cms_router
    app.include_router(cms_router)
except ImportError as e:
    logger.warning("CMS 模块未加载: %s", e)

# ── 全局状态（进程内简单缓存） ────────────────────────────────────────────────
_crawl_task: asyncio.Task | None = None
_crawl_status: dict = {"running": False, "progress": "", "total": 0, "done": 0}
_note_scores: list[dict] = []


# ═══════════════════════════════════════════════════════════════════════════════
#  UI 入口
# ═══════════════════════════════════════════════════════════════════════════════

@app.get("/", response_class=HTMLResponse)
@app.get("/manage", response_class=HTMLResponse)
@app.get("/img-gen", response_class=HTMLResponse)
async def index():
    """主入口与内容管理页共用同一 HTML（SPA 根据 pathname 切换视图）。"""
    html_path = TEMPLATES_DIR / "index.html"
    if not html_path.exists():
        return HTMLResponse("<h1>前端文件未找到，请检查 templates/index.html</h1>", status_code=500)
    return HTMLResponse(html_path.read_text(encoding="utf-8"))


# ═══════════════════════════════════════════════════════════════════════════════
#  Step 0 — 登录状态
# ═══════════════════════════════════════════════════════════════════════════════

@app.get("/api/login/status")
async def login_status():
    from xhs_crawler.mcp_client import XhsMcp
    mcp = XhsMcp()
    status = await mcp.get_login_status()
    return status


@app.get("/api/login/qrcode")
async def login_qrcode():
    from xhs_crawler.mcp_client import XhsMcp
    mcp = XhsMcp()
    result = await mcp.get_login_qrcode()
    return result


@app.post("/api/login/logout")
async def login_logout():
    """清空当前登录态，供切换账号使用。"""
    from xhs_crawler.mcp_client import XhsMcp
    mcp = XhsMcp()
    try:
        result = await mcp.logout()
        return {"success": True, "message": "已退出登录，请重新扫码登录", "raw": result}
    except Exception as exc:
        raise HTTPException(500, f"退出登录失败：{exc}") from exc


# ═══════════════════════════════════════════════════════════════════════════════
#  Step 1 — 采集
# ═══════════════════════════════════════════════════════════════════════════════

class CrawlRequest(BaseModel):
    keywords: list[str]
    note_type: str = "all"      # all / image / video
    sort: str = "general"       # general / latest / hottest
    max_notes: int = 50
    use_mcp: bool = True        # True=MCP search_feeds, False=Playwright API


@app.post("/api/crawl/start")
async def crawl_start(req: CrawlRequest):
    global _crawl_task, _crawl_status, _note_scores
    if _crawl_status["running"]:
        raise HTTPException(400, "采集任务正在进行中，请稍候")

    _crawl_status = {"running": True, "progress": "初始化中…", "total": len(req.keywords), "done": 0}
    _note_scores = []

    async def _run():
        global _note_scores
        results = []
        for kw in req.keywords:
            _crawl_status["progress"] = f"正在采集：{kw}"
            try:
                if req.use_mcp:
                    items = await _mcp_search(kw, req.sort, req.max_notes)
                else:
                    items = []
                for item in items:
                    item["_keyword"] = kw
                results.extend(items)
            except Exception as exc:
                logger.exception("采集关键词 %s 失败", kw)
                _crawl_status["progress"] = f"采集「{kw}」失败: {exc}"
            _crawl_status["done"] += 1
            await asyncio.sleep(0.5)

        from xhs_crawler.analyzer import load_scores_from_mcp_results
        scored = load_scores_from_mcp_results(results)
        _note_scores = [s.to_dict() for s in scored]

        # 保存本次采集结果
        _save_notes_cache(_note_scores)
        _crawl_status["running"] = False
        _crawl_status["progress"] = f"采集完成，共 {len(_note_scores)} 条"

    _crawl_task = asyncio.create_task(_run())
    return {"message": "采集任务已启动", "keywords": req.keywords}


@app.get("/api/crawl/status")
async def crawl_status_api():
    return _crawl_status


@app.get("/api/notes")
async def get_notes(keyword: str | None = None, limit: int = 100):
    global _note_scores
    # 优先从内存返回，内存为空则从文件加载
    if not _note_scores:
        _note_scores = _load_notes_cache()
    scores = _note_scores
    if keyword:
        scores = [n for n in scores if keyword in n.get("keyword", "")]
    return {"notes": scores[:limit], "total": len(scores)}


async def _mcp_search(keyword: str, sort: str, limit: int) -> list[dict]:
    from xhs_crawler.mcp_client import XhsMcp
    sort_map = {"general": "综合", "latest": "最新", "hottest": "最多点赞"}
    mcp = XhsMcp()
    result = await mcp.search_feeds(keyword, sort_by=sort_map.get(sort, "综合"))

    # MCP search_feeds 返回结构：{"feeds": [...]}
    items: list[dict] = (
        result.get("feeds") or
        result.get("items") or
        result.get("data", {}).get("items") or
        []
    )
    if not isinstance(items, list):
        items = []

    # 注入 _keyword 供后续分析使用
    for item in items:
        item["_keyword"] = keyword

    return items[:limit]


def _save_notes_cache(notes: list[dict]) -> None:
    cache_path = OUTPUTS_DIR / "notes_cache.json"
    try:
        cache_path.write_text(json.dumps(notes, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass
    # 同步到 CMS crawl_notes
    try:
        from datetime import datetime
        from xhs_cms.db import get_session
        from xhs_cms.models import CrawlNote
        with get_session() as s:
            for n in notes:
                note_id = n.get("note_id") or ""
                if not note_id:
                    continue
                from sqlmodel import select
                existing = s.exec(select(CrawlNote).where(CrawlNote.note_id == note_id)).first()
                if existing:
                    existing.title = n.get("title", "")
                    existing.viral_score = float(n.get("viral_score", 0))
                    existing.likes = int(n.get("likes", 0))
                    existing.collects = int(n.get("collects", 0))
                    existing.comments = int(n.get("comments", 0))
                    existing.keyword = n.get("keyword", "")
                    existing.note_type = n.get("note_type", "图文")
                    existing.author = n.get("author", "")
                    existing.note_url = n.get("note_url", "")
                    existing.cover_url = n.get("cover_url", "")
                    existing.crawled_at = datetime.now()
                    s.add(existing)
                else:
                    s.add(CrawlNote(
                        note_id=note_id,
                        title=n.get("title", ""),
                        viral_score=float(n.get("viral_score", 0)),
                        likes=int(n.get("likes", 0)),
                        collects=int(n.get("collects", 0)),
                        comments=int(n.get("comments", 0)),
                        keyword=n.get("keyword", ""),
                        note_type=n.get("note_type", "图文"),
                        author=n.get("author", ""),
                        note_url=n.get("note_url", ""),
                        cover_url=n.get("cover_url", ""),
                        raw_json=json.dumps(n, ensure_ascii=False),
                    ))
            s.commit()
    except Exception as e:
        logger.warning("同步 crawl_notes 失败: %s", e)


def _load_notes_cache() -> list[dict]:
    cache_path = OUTPUTS_DIR / "notes_cache.json"
    if cache_path.exists():
        try:
            return json.loads(cache_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    # fallback：从 CSV 加载
    from xhs_crawler.analyzer import load_scores_from_csv
    scores = load_scores_from_csv(OUTPUTS_DIR)
    return [s.to_dict() for s in scores]


# ═══════════════════════════════════════════════════════════════════════════════
#  Step 2 — 笔记详情 & 分析
# ═══════════════════════════════════════════════════════════════════════════════

@app.get("/api/notes/{note_id}/detail")
async def note_detail(note_id: str, xsec_token: str = ""):
    from xhs_crawler.mcp_client import XhsMcp
    if not xsec_token:
        # 尝试从缓存中找
        notes = _load_notes_cache()
        cached = next((n for n in notes if n.get("note_id") == note_id), None)
        if cached:
            return {"detail": cached, "source": "cache"}
        raise HTTPException(400, "需要 xsec_token 才能获取笔记详情")
    mcp = XhsMcp()
    detail = await mcp.get_feed_detail(note_id, xsec_token)
    return {"detail": detail, "source": "mcp"}


@app.get("/api/notes/{note_id}/deconstruct")
async def deconstruct_note(note_id: str):
    from xhs_crawler.deconstructor import deconstruct
    notes = _load_notes_cache()
    note = next((n for n in notes if n.get("note_id") == note_id), None)
    if not note:
        raise HTTPException(404, f"未找到笔记: {note_id}")

    result = deconstruct(
        note_id=note_id,
        title=note.get("title") or note.get("笔记标题") or "",
        content=note.get("content") or note.get("笔记标题") or "",
        tags=_parse_tags(note.get("tags") or note.get("tag_list") or []),
        likes=int(note.get("likes") or note.get("点赞数") or 0),
        collects=int(note.get("collects") or note.get("收藏数") or 0),
        comments=int(note.get("comments") or note.get("评论数") or 0),
        viral_score=float(note.get("viral_score") or 0),
    )
    return result.to_dict()


def _parse_tags(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return [str(t) for t in raw]
    if isinstance(raw, str):
        return [t.strip() for t in raw.split(",") if t.strip()]
    return []


# ═══════════════════════════════════════════════════════════════════════════════
#  Step 3 — AI 仿写生成
# ═══════════════════════════════════════════════════════════════════════════════

class GenerateRequest(BaseModel):
    topic: str
    ref_note_ids: list[str] = []
    extra_requirements: str = ""
    style_hint: str = ""
    api_key: str = ""
    model: str = "gpt-4o-mini"
    base_url: str = "https://api.openai.com/v1"


class TestLlmRequest(BaseModel):
    api_key: str
    model: str = "gpt-4o-mini"
    base_url: str = "https://api.openai.com/v1"


@app.post("/api/test-llm")
async def test_llm(req: TestLlmRequest):
    """快速验证 LLM API Key 是否有效（发送最小请求）。"""
    import httpx as _httpx
    if not req.api_key:
        raise HTTPException(400, "API Key 不能为空")
    try:
        _headers = {
            "Authorization": f"Bearer {req.api_key}",
            "Content-Type": "application/json",
        }
        if "openrouter" in req.base_url:
            _headers["HTTP-Referer"] = "https://github.com/xhs-studio"
            _headers["X-Title"] = "XHS-Studio"
        async with _httpx.AsyncClient(timeout=15) as client:
            resp = await client.post(
                f"{req.base_url.rstrip('/')}/chat/completions",
                headers=_headers,
                json={
                    "model": req.model,
                    "messages": [{"role": "user", "content": "Hi"}],
                    "max_tokens": 5,
                },
            )
    except _httpx.ConnectError:
        raise HTTPException(400, f"无法连接到服务：{req.base_url}\n请检查 Base URL 是否正确，或网络是否正常")
    except _httpx.TimeoutException:
        raise HTTPException(400, "连接超时，请检查 Base URL 或网络")

    if resp.status_code == 200:
        return {"ok": True, "message": f"✅ 验证通过！模型 {req.model} 可用"}
    if resp.status_code == 401:
        raise HTTPException(400, "❌ API Key 无效或已过期，请重新获取")
    if resp.status_code == 404:
        raise HTTPException(400, f"❌ 模型 {req.model} 不存在，请检查模型名称")
    if resp.status_code == 429:
        # 429 说明 Key 有效但超频，也算通过
        return {"ok": True, "message": "✅ API Key 有效（当前请求频率较高，请稍后生成）"}
    try:
        err = resp.json().get("error", {}).get("message", resp.text[:200])
    except Exception:
        err = resp.text[:200]
    raise HTTPException(400, f"API 返回 {resp.status_code}：{err}")


@app.post("/api/generate")
async def generate_note(req: GenerateRequest):
    from xhs_crawler.deconstructor import deconstruct
    from xhs_crawler.generator import NoteGenerator

    api_key = req.api_key or os.getenv("OPENAI_API_KEY", "")
    if not api_key:
        raise HTTPException(400, "请提供 API Key（或在环境变量 OPENAI_API_KEY 中设置）")

    # 加载参考爆款笔记
    ref_results = []
    if req.ref_note_ids:
        notes = _load_notes_cache()
        for nid in req.ref_note_ids[:3]:
            note = next((n for n in notes if n.get("note_id") == nid), None)
            if note:
                ref_results.append(deconstruct(
                    note_id=nid,
                    title=note.get("title") or note.get("笔记标题") or "",
                    content=note.get("content") or "",
                    tags=_parse_tags(note.get("tags") or []),
                    likes=int(note.get("likes") or 0),
                    collects=int(note.get("collects") or 0),
                    comments=int(note.get("comments") or 0),
                    viral_score=float(note.get("viral_score") or 0),
                ))

    # 基本参数校验
    if not req.topic.strip():
        raise HTTPException(400, "请填写创作主题")
    if not req.base_url.startswith("http"):
        raise HTTPException(400, f"Base URL 格式不正确: {req.base_url}")

    gen = NoteGenerator(api_key=api_key, model=req.model, base_url=req.base_url)
    try:
        note = await gen.generate(
            topic=req.topic,
            ref_notes=ref_results or None,
            extra_requirements=req.extra_requirements,
            style_hint=req.style_hint,
        )
    except RuntimeError as exc:
        # 把生成器抛出的已知错误转成 400，附带可读提示
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    result = note.to_dict()
    # 持久化到内容生成历史，供管理页使用
    _save_generation(req.topic, result)
    return result


def _save_generation(topic: str, note_dict: dict) -> str | None:
    """保存生成结果到 outputs/generations/ 和 CMS content_drafts，返回保存的文件名。"""
    try:
        from datetime import datetime
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        slug = "".join(c if c.isalnum() or c in "-_" else "_" for c in topic[:30])
        fname = f"{ts}_{slug}.json"
        draft_id = fname.replace(".json", "")
        path = GENERATIONS_DIR / fname
        payload = {
            "id": draft_id,
            "topic": topic,
            "created_at": datetime.now().isoformat(),
            **note_dict,
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        # 同步到 CMS content_drafts
        try:
            from xhs_cms.db import get_session
            from xhs_cms.models import ContentDraft
            tags = note_dict.get("tags") or []
            images = note_dict.get("images") or []
            with get_session() as s:
                from sqlmodel import select
                existing = s.exec(select(ContentDraft).where(ContentDraft.id == draft_id)).first()
                d = ContentDraft(
                    id=draft_id,
                    topic=topic,
                    title=note_dict.get("title", ""),
                    content=note_dict.get("content", ""),
                    tags=json.dumps(tags, ensure_ascii=False),
                    images=json.dumps(images, ensure_ascii=False),
                    ref_note_ids="[]",
                    status="draft",
                )
                if existing:
                    existing.topic = d.topic
                    existing.title = d.title
                    existing.content = d.content
                    existing.tags = d.tags
                    existing.images = d.images
                    existing.updated_at = datetime.now()
                    s.add(existing)
                else:
                    s.add(d)
                s.commit()
        except Exception as e:
            logger.warning("同步 content_drafts 失败: %s", e)
        return fname
    except Exception:
        return None


@app.get("/api/generate/history")
async def list_generations(limit: int = 50):
    """获取内容生成历史列表，优先从 CMS 读取，兼容 JSON 文件。"""
    seen_ids: set[str] = set()
    items: list[dict] = []
    # 优先从 CMS
    try:
        from xhs_cms.db import get_session
        from xhs_cms.models import ContentDraft
        from sqlmodel import col, select
        with get_session() as s:
            rows = s.exec(
                select(ContentDraft).order_by(col(ContentDraft.created_at).desc()).limit(limit)
            ).all()
            for r in rows:
                seen_ids.add(r.id)
                tags = []
                try:
                    tags = json.loads(r.tags) if r.tags else []
                except Exception:
                    pass
                images = []
                try:
                    images = json.loads(r.images) if r.images else []
                except Exception:
                    pass
                items.append({
                    "id": r.id,
                    "topic": r.topic,
                    "title": r.title,
                    "content": r.content,
                    "tags": tags,
                    "images": images,
                    "created_at": r.created_at.isoformat() if r.created_at else "",
                })
    except Exception as e:
        logger.warning("从 CMS 读取 history 失败: %s", e)
    # 补充 JSON 中未入库的
    if len(items) < limit:
        for p in sorted(GENERATIONS_DIR.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
            if len(items) >= limit:
                break
            sid = p.stem
            if sid in seen_ids:
                continue
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                data["id"] = sid
                items.append(data)
                seen_ids.add(sid)
            except Exception:
                continue
    return {"items": items, "total": len(items)}


@app.delete("/api/generate/history/{gen_id}")
async def delete_generation(gen_id: str):
    """删除指定生成记录（CMS + JSON 文件）。"""
    if ".." in gen_id or "/" in gen_id or "\\" in gen_id:
        raise HTTPException(403, "非法 ID")
    safe_id = "".join(c for c in gen_id if c.isalnum() or c in "-_")
    if not safe_id or safe_id != gen_id:
        raise HTTPException(400, "ID 格式不正确")
    found = False
    try:
        from xhs_cms.db import get_session
        from xhs_cms.models import ContentDraft
        from sqlmodel import select
        with get_session() as s:
            d = s.exec(select(ContentDraft).where(ContentDraft.id == safe_id)).first()
            if d:
                s.delete(d)
                s.commit()
                found = True
    except Exception as e:
        logger.warning("从 CMS 删除失败: %s", e)
    path = GENERATIONS_DIR / f"{safe_id}.json"
    if path.exists():
        path.unlink()
        found = True
    if not found:
        raise HTTPException(404, "记录不存在")
    return {"deleted": True}


# ═══════════════════════════════════════════════════════════════════════════════
#  Step 4 — 图片上传
# ═══════════════════════════════════════════════════════════════════════════════

@app.post("/api/images/upload")
async def upload_image(file: UploadFile = File(...)):
    allowed = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
    suffix = Path(file.filename or "img").suffix.lower()
    if suffix not in allowed:
        raise HTTPException(400, f"不支持的图片格式: {suffix}")

    dest = UPLOAD_DIR / f"{_ts_slug()}_{file.filename}"
    content = await file.read()
    dest.write_bytes(content)
    path_str = str(dest)
    try:
        from img_gen.service import register_upload_asset
        register_upload_asset(path_str)
    except Exception as e:
        logger.debug("登记上传素材失败: %s", e)
    return {"path": path_str, "filename": dest.name, "size": len(content)}


@app.get("/api/images/preview")
async def preview_image(path: str):
    p = Path(path)
    if not p.exists() or not p.is_file():
        raise HTTPException(404, "图片不存在")
    # 安全检查：只允许在 outputs/uploads 内
    try:
        p.resolve().relative_to(UPLOAD_DIR.resolve())
    except ValueError:
        raise HTTPException(403, "路径不允许")
    return FileResponse(str(p))


@app.get("/api/images/list")
async def list_images():
    images = [
        {"path": str(p), "filename": p.name}
        for p in sorted(UPLOAD_DIR.glob("*"))
        if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".gif"}
    ]
    return {"images": images}


# ═══════════════════════════════════════════════════════════════════════════════
#  Nano 生图（Gemini 2.5 Flash Image）
# ═══════════════════════════════════════════════════════════════════════════════

@app.post("/api/images/generate-nano")
async def generate_nano_image(
    prompt: str = Form(""),
    api_key: str = Form(""),
    image: UploadFile | None = File(None),
):
    """
    根据提示词调用 Gemini Nano（Nano Banana）生图。
    支持纯文生图，或上传一张图片 + 提示词做图生图/编辑。
    """
    prompt = (prompt or "").strip()
    if not prompt:
        raise HTTPException(400, "请填写提示词")

    key = api_key.strip() or _get_openrouter_img_key()
    if not key:
        raise HTTPException(400, "请提供 OpenRouter API Key（config.json 中 openrouter_api_key，或环境变量 OPENROUTER_API_KEY）")

    out_name = f"{_ts_slug()}_nano.png"
    out_path = str(UPLOAD_DIR / out_name)

    image_path: str | None = None
    if image and image.filename:
        suffix = Path(image.filename).suffix.lower()
        if suffix in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
            tmp_path = UPLOAD_DIR / f"{_ts_slug()}_input{suffix}"
            tmp_path.write_bytes(await image.read())
            image_path = str(tmp_path)

    try:
        from gemini_img_gen import generate_image
        result_path = await asyncio.to_thread(
            generate_image,
            prompt=prompt,
            image_path=image_path,
            output_path=out_path,
            api_key=key,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        logger.exception("Nano 生图失败")
        raise HTTPException(500, f"生图失败: {exc}") from exc
    finally:
        if image_path and Path(image_path).exists():
            try:
                Path(image_path).unlink()
            except Exception:
                pass

    if not result_path:
        raise HTTPException(500, "未在响应中获取到图片")
    try:
        from img_gen.service import _register_asset
        _register_asset(result_path, source="ai_generate", prompt=prompt)
    except Exception as e:
        logger.debug("登记生图素材失败: %s", e)
    return {"path": result_path, "filename": Path(result_path).name}


# ═══════════════════════════════════════════════════════════════════════════════
#  生图模块
# ═══════════════════════════════════════════════════════════════════════════════

@app.post("/api/img-gen/analyze")
async def img_gen_analyze(
    image: UploadFile = File(...),
    api_key: str = Form(""),
):
    """上传图片，调用视觉模型解构分析，返回构图/风格/色彩/生图提示词建议。"""
    allowed = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
    suffix = Path(image.filename or "img").suffix.lower()
    if suffix not in allowed:
        raise HTTPException(400, f"不支持的图片格式: {suffix}")

    tmp_path = UPLOAD_DIR / f"{_ts_slug()}_analyze{suffix}"
    tmp_path.write_bytes(await image.read())
    try:
        from img_gen.analyzer import analyze_image
        key = api_key.strip() or _get_openrouter_img_key()
        result = await asyncio.to_thread(analyze_image, str(tmp_path), key)
        return result
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except Exception as exc:
        logger.exception("图片分析失败")
        raise HTTPException(500, str(exc)) from exc
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except Exception:
                pass


@app.get("/api/img-gen/assets")
async def img_gen_assets(source: str | None = None, limit: int = 100):
    """获取图片素材列表（含上传与 AI 生成），供发布时选用。"""
    try:
        from xhs_cms.db import get_session
        from xhs_cms.models import ImageAsset
        from sqlmodel import col, select

        with get_session() as s:
            stmt = select(ImageAsset).order_by(col(ImageAsset.created_at).desc())
            if source:
                stmt = stmt.where(ImageAsset.source == source)
            rows = s.exec(stmt.limit(limit)).all()
            assets = [
                {
                    "path": r.path,
                    "filename": Path(r.path).name,
                    "source": r.source,
                    "prompt": r.prompt[:80] if r.prompt else "",
                    "created_at": r.created_at.isoformat() if r.created_at else "",
                }
                for r in rows
                if Path(r.path).exists()
            ]
    except Exception as e:
        logger.debug("从 CMS 读取素材失败: %s", e)
        assets = []

    if not assets:
        for p in sorted(UPLOAD_DIR.glob("*"), key=lambda x: x.stat().st_mtime, reverse=True):
            if len(assets) >= limit:
                break
            if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
                assets.append({"path": str(p), "filename": p.name, "source": "upload", "prompt": "", "created_at": ""})
    return {"assets": assets}


# ═══════════════════════════════════════════════════════════════════════════════
#  Step 5 — 发布
# ═══════════════════════════════════════════════════════════════════════════════

class PublishNoteRequest(BaseModel):
    title: str
    content: str
    images: list[str]            # 本地路径或 HTTP URL
    tags: list[str] = []
    is_original: bool = False
    visibility: str = "公开可见"
    schedule_at: str | None = None
    draft_id: str | None = None  # 来自内容管理的草稿 ID，用于写入发布记录


@app.post("/api/publish")
async def publish_note(req: PublishNoteRequest):
    from xhs_crawler.publisher import Publisher, PublishRequest
    pub = Publisher()
    result = await pub.publish(PublishRequest(
        title=req.title,
        content=req.content,
        images=req.images,
        tags=req.tags,
        is_original=req.is_original,
        visibility=req.visibility,
        schedule_at=req.schedule_at,
    ))
    if not result.success:
        if req.draft_id:
            try:
                from datetime import datetime
                from xhs_cms.db import get_session
                from xhs_cms.models import PublishRecord
                from sqlmodel import select
                with get_session() as s:
                    rec = PublishRecord(
                        draft_id=req.draft_id,
                        status="failed",
                        error_message=result.message[:500],
                    )
                    s.add(rec)
                    s.commit()
            except Exception as e:
                logger.warning("写入发布失败记录: %s", e)
        raise HTTPException(500, result.message)
    if req.draft_id:
        try:
            from datetime import datetime
            from xhs_cms.db import get_session
            from xhs_cms.models import PublishRecord
            raw = result.raw_response or {}
            xhs_id = str(raw.get("note_id") or raw.get("id") or "")
            xhs_url = str(raw.get("url") or raw.get("note_url") or "")
            with get_session() as s:
                rec = PublishRecord(
                    draft_id=req.draft_id,
                    status="published",
                    xhs_note_id=xhs_id,
                    xhs_url=xhs_url,
                    published_at=datetime.now(),
                )
                s.add(rec)
                s.commit()
        except Exception as e:
            logger.warning("写入发布记录: %s", e)
    return {"success": True, "message": result.message, "raw": result.raw_response}


# ═══════════════════════════════════════════════════════════════════════════════
#  配置
# ═══════════════════════════════════════════════════════════════════════════════

def _load_config() -> dict:
    """加载 config.json，不含敏感 key 的明文。"""
    cfg_path = BASE_DIR / "config.json"
    if not cfg_path.exists():
        return {}
    data = json.loads(cfg_path.read_text(encoding="utf-8"))
    # 对外只暴露是否已配置，不返回明文
    for k in ("openrouter_api_key", "gemini_api_key"):
        if k in data and data[k]:
            data["openrouter_img_configured"] = True
            break
    for k in ("openrouter_api_key", "gemini_api_key"):
        data.pop(k, None)
    return data


def _get_openrouter_img_key() -> str:
    """从环境变量或 config.json 获取 OpenRouter API Key（用于生图）。"""
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if key:
        return key
    cfg_path = BASE_DIR / "config.json"
    if cfg_path.exists():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            return (data.get("openrouter_api_key") or data.get("gemini_api_key") or "").strip()
        except Exception:
            pass
    return ""


@app.get("/api/config")
async def get_config():
    return _load_config()


@app.post("/api/config")
async def save_config(payload: dict):
    cfg_path = BASE_DIR / "config.json"
    # 合并现有配置，避免覆盖
    if cfg_path.exists():
        try:
            existing = json.loads(cfg_path.read_text(encoding="utf-8"))
            existing.update(payload)
            payload = existing
        except Exception:
            pass
    cfg_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"saved": True}


@app.get("/api/config/gemini-status")
@app.get("/api/config/openrouter-img-status")
async def openrouter_img_status():
    """仅返回 OpenRouter Key 是否已配置（用于前端生图区域展示 √）。"""
    key = _get_openrouter_img_key()
    return {"configured": bool(key)}


# ── 工具函数 ─────────────────────────────────────────────────────────────────

def _ts_slug() -> str:
    from datetime import datetime
    return datetime.now().strftime("%Y%m%d%H%M%S")


# ── 启动入口 ─────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app:app", host="0.0.0.0", port=8080, reload=True)

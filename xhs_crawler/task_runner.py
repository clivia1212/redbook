from __future__ import annotations

import json
import logging
from pathlib import Path

from playwright.async_api import Browser, BrowserContext, Playwright, async_playwright

from .api_client import XhsApiClient
from .comment_crawler import CommentCrawler
from .config import CrawlerConfig
from .csv_writer import NOTE_URL_PREFIX
from .metrics import (
    ACTIVE_WORKERS,
    CRAWL_KEYWORD_TOTAL,
    start_metrics_server,
)
from .note_crawler import NoteCrawler
from .run_state import RunState
from .utils import now_slug

logger = logging.getLogger(__name__)


class TaskRunner:
    """采集任务总调度器。

    流程：
    1. 启动浏览器并注入 Cookie
    2. 打开 XHS 探索页，激活签名 JS
    3. 按关键词顺序调用 NoteCrawler
    4. 如开启评论采集，对每条笔记调用 CommentCrawler
    """

    def __init__(self, config: CrawlerConfig) -> None:
        self.config = config
        self.browser: Browser | None = None
        self.playwright: Playwright | None = None
        self.run_id = now_slug()
        self.output_dir = Path(config.output_dir).expanduser().resolve()
        keywords = config.effective_keywords()
        self.run_state = RunState(config.output_dir, self.run_id, keywords or ["_url_task"])

    async def run(self) -> None:
        keywords = self.config.effective_keywords()
        note_urls = self.config.note_urls or []

        if not keywords and not note_urls:
            raise RuntimeError("note_keywords 和 note_urls 均为空，请至少配置一项")

        if self.config.metrics_enabled:
            start_metrics_server(self.config.metrics_host, self.config.metrics_port)
            logger.info("Prometheus 指标: http://%s:%s", self.config.metrics_host, self.config.metrics_port)

        self.run_state.init_summary()
        logger.info("采集任务开始 run_id=%s 关键词=%s URLs=%s", self.run_id, len(keywords), len(note_urls))

        await self._start_browser()
        try:
            context = await self._make_context()
            try:
                page = await context.new_page()
                api = XhsApiClient(page)
                await api.ensure_page_ready()

                note_crl = NoteCrawler(
                    api=api,
                    output_dir=self.output_dir,
                    note_type=self.config.note_type,
                    sort=self.config.sort,
                    max_notes=self.config.max_notes_per_keyword,
                    delay_ms_min=self.config.delay_ms_min,
                    delay_ms_max=self.config.delay_ms_max,
                )

                comment_crl = CommentCrawler(
                    api=api,
                    output_dir=self.output_dir,
                    comment_keywords=self.config.comment_keywords,
                    ip_location_filter=self.config.ip_location_filter,
                    max_comment_pages=self.config.max_comment_pages,
                    delay_ms_min=self.config.delay_ms_min,
                    delay_ms_max=self.config.delay_ms_max,
                ) if self.config.crawl_comments else None

                # ── 关键词任务 ───────────────────────────────────────────────
                for keyword in keywords:
                    ACTIVE_WORKERS.inc()
                    self.run_state.mark_keyword_start(keyword)
                    try:
                        count = await note_crl.crawl_keyword(keyword)
                        self.run_state.mark_keyword_done(keyword, "done")
                        self.run_state.keyword_stats[keyword].success = count
                        CRAWL_KEYWORD_TOTAL.inc()
                    except Exception:
                        logger.exception("关键词任务失败: %s", keyword)
                        self.run_state.mark_keyword_done(keyword, "failed")
                    finally:
                        ACTIVE_WORKERS.dec()

                # ── URL 笔记任务 + 评论 ──────────────────────────────────────
                collected_note_ids: list[str] = []
                for url in note_urls:
                    ids = await note_crl.crawl_url(url)
                    collected_note_ids.extend(ids)

                # ── 评论任务 ────────────────────────────────────────────────
                if comment_crl:
                    # 从关键词结果 CSV 里读取 note_id（已落盘）
                    for keyword in keywords:
                        note_ids = _read_note_ids_from_keyword_csv(self.output_dir, keyword)
                        collected_note_ids.extend(note_ids)

                    seen: set[str] = set()
                    for note_id in collected_note_ids:
                        if note_id not in seen:
                            seen.add(note_id)
                            try:
                                await comment_crl.crawl(note_id)
                            except Exception:
                                logger.exception("评论采集失败 note_id=%s", note_id)

                await page.close()
            finally:
                await context.close()

            self.run_state.mark_run_done("failed" if self.run_state.has_failures() else "done")
            logger.info("采集任务结束 run_id=%s", self.run_id)
        finally:
            await self._stop_browser()

    async def _start_browser(self) -> None:
        self.playwright = await async_playwright().start()
        kwargs: dict = {
            "headless": self.config.headless,
            "timeout": self.config.browser_launch_timeout_ms,
        }
        if self.config.browser_executable_path:
            kwargs["executable_path"] = self.config.browser_executable_path
        elif self.config.browser_channel:
            kwargs["channel"] = self.config.browser_channel
        try:
            self.browser = await self.playwright.chromium.launch(**kwargs)
        except Exception as exc:
            logger.warning("首选浏览器启动失败，回退到 channel=chrome。error=%s", exc)
            self.browser = await self.playwright.chromium.launch(
                headless=self.config.headless,
                timeout=self.config.browser_launch_timeout_ms,
                channel="chrome",
            )
        logger.info("浏览器启动完成")

    async def _stop_browser(self) -> None:
        if self.browser:
            await self.browser.close()
            self.browser = None
        if self.playwright:
            await self.playwright.stop()
            self.playwright = None
        logger.info("浏览器已关闭")

    async def _make_context(self) -> BrowserContext:
        assert self.browser, "浏览器未启动"
        ctx = await self.browser.new_context()
        cookies = _load_cookies(self.config)
        if cookies:
            await ctx.add_cookies(cookies)
            logger.info("已注入 %s 条 Cookie", len(cookies))
        else:
            logger.warning("未找到有效 Cookie，采集可能受限")
        return ctx


# ── Cookie 加载（支持 JSON 数组 / 纯文本 key=value 两种格式）─────────────────

def _load_cookies(config: CrawlerConfig) -> list[dict]:
    # 优先尝试 cookies.json（Playwright 格式）
    for path_str in [config.cookies_file]:
        path = Path(path_str).expanduser().resolve()
        if path.exists() and path.stat().st_size > 10:
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and "cookies" in raw:
                    raw = raw["cookies"]
                if isinstance(raw, list):
                    logger.info("从 %s 加载 Cookie（JSON 格式）", path)
                    return raw
            except Exception:
                pass

    # 尝试 cookie.txt（纯文本格式）
    txt_path = Path(config.cookie_txt_file).expanduser().resolve()
    if txt_path.exists():
        text = txt_path.read_text(encoding="utf-8").strip()
        # 过滤注释行，拼出 cookie 字符串
        cookie_str = " ".join(
            line.strip() for line in text.splitlines()
            if line.strip() and not line.strip().startswith("#")
        )
        if cookie_str:
            cookies = _parse_cookie_string(cookie_str)
            if cookies:
                logger.info("从 %s 加载 Cookie（文本格式，%s 条）", txt_path, len(cookies))
                return cookies

    return []


def _parse_cookie_string(cookie_str: str) -> list[dict]:
    cookies = []
    for part in cookie_str.split(";"):
        part = part.strip()
        if "=" not in part:
            continue
        name, _, value = part.partition("=")
        name = name.strip()
        value = value.strip()
        if name:
            cookies.append({
                "name": name,
                "value": value,
                "domain": ".xiaohongshu.com",
                "path": "/",
            })
    return cookies


def _read_note_ids_from_keyword_csv(output_dir: Path, keyword: str) -> list[str]:
    """从已保存的笔记 CSV 中读取 note_id 列，供评论采集使用。"""
    import csv
    from .utils import sanitize_filename
    safe = sanitize_filename(keyword)
    notes_dir = output_dir / "notes"
    if not notes_dir.exists():
        return []
    note_ids = []
    for csv_file in sorted(notes_dir.glob(f"{safe}_*.csv")):
        try:
            with open(csv_file, encoding="utf-8-sig") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    nid = row.get("笔记id", "").strip()
                    if nid:
                        note_ids.append(nid)
        except Exception:
            logger.warning("读取 CSV 失败: %s", csv_file)
    return note_ids

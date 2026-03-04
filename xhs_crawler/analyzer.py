"""
爆款分析器：对采集到的笔记按互动数据打分并排序，找出潜在爆款。

评分公式（0-100分）：
  raw = 点赞×0.40 + 收藏×0.40 + 评论×0.15 + 分享×0.05
  score = min(100, log10(raw+1) / log10(50000) × 100)

权重依据：
  - 小红书算法最重视"收藏"（表明内容有收藏价值）和"点赞"
  - 评论反映互动活跃度但权重稍低
  - 分享权重最低（小红书分享数据不一定准确）
"""
from __future__ import annotations

import csv
import json
import math
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

# ── 常量 ─────────────────────────────────────────────────────────────────────
W_LIKE    = 0.40
W_COLLECT = 0.40
W_COMMENT = 0.15
W_SHARE   = 0.05
SCORE_BASE = 50_000   # raw 达到此值时得满分


@dataclass
class NoteScore:
    note_id: str
    title: str
    note_type: str       # 图文 / 视频
    author: str
    note_url: str
    keyword: str
    likes: int
    collects: int
    comments: int
    shares: int
    raw_score: float
    viral_score: float    # 0-100
    tags: list[str] = field(default_factory=list)
    crawled_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["tags"] = ",".join(self.tags)
        # 保留动态附加字段（cover_url / xsec_token / author_id）
        for k in ("cover_url", "xsec_token", "author_id"):
            if hasattr(self, k):
                d[k] = getattr(self, k)
        return d


def _to_int(val: Any) -> int:
    if val is None:
        return 0
    try:
        return int(str(val).replace(",", "").replace("万", "0000").strip())
    except (ValueError, AttributeError):
        return 0


def score_note(
    note_id: str,
    title: str,
    note_type: str,
    author: str,
    note_url: str,
    keyword: str,
    likes: Any,
    collects: Any,
    comments: Any,
    shares: Any = 0,
    tags: list[str] | None = None,
    crawled_at: str = "",
) -> NoteScore:
    l, col, com, sh = _to_int(likes), _to_int(collects), _to_int(comments), _to_int(shares)
    raw = l * W_LIKE + col * W_COLLECT + com * W_COMMENT + sh * W_SHARE
    viral = min(100.0, math.log10(raw + 1) / math.log10(SCORE_BASE + 1) * 100)
    return NoteScore(
        note_id=note_id,
        title=title,
        note_type=note_type,
        author=author,
        note_url=note_url,
        keyword=keyword,
        likes=l, collects=col, comments=com, shares=sh,
        raw_score=round(raw, 1),
        viral_score=round(viral, 1),
        tags=tags or [],
        crawled_at=crawled_at,
    )


# ── 从 CSV 批量加载 ───────────────────────────────────────────────────────────

def load_scores_from_csv(csv_dir: Path) -> list[NoteScore]:
    """从 outputs/notes/ 目录下所有 CSV 文件中读取笔记并打分。"""
    notes_dir = csv_dir / "notes"
    if not notes_dir.exists():
        return []

    scores: list[NoteScore] = []
    seen: set[str] = set()

    for csv_file in sorted(notes_dir.glob("*.csv")):
        try:
            with open(csv_file, encoding="utf-8-sig") as f:
                for row in csv.DictReader(f):
                    nid = (row.get("笔记id") or "").strip()
                    if not nid or nid in seen:
                        continue
                    seen.add(nid)
                    title = row.get("笔记标题") or ""
                    scores.append(score_note(
                        note_id=nid,
                        title=title,
                        note_type=row.get("笔记类型") or "图文",
                        author=row.get("用户昵称") or "",
                        note_url=row.get("笔记链接") or f"https://www.xiaohongshu.com/explore/{nid}",
                        keyword=row.get("关键词") or csv_file.stem,
                        likes=row.get("点赞数") or 0,
                        collects=row.get("收藏数") or 0,
                        comments=row.get("评论数") or 0,
                        shares=row.get("分享数") or 0,
                        tags=_extract_tags(title),
                    ))
        except Exception:
            pass

    scores.sort(key=lambda s: s.viral_score, reverse=True)
    return scores


def load_scores_from_mcp_results(results: list[dict]) -> list[NoteScore]:
    """从 MCP search_feeds 返回的结果中打分。

    MCP 返回格式（noteCard 结构）：
      {id, xsecToken, modelType, noteCard:{type, displayTitle, user:{userId,nickname},
       interactInfo:{likedCount,collectedCount,commentCount,sharedCount},
       cover:{urlPre,urlDefault}}}
    """
    scores: list[NoteScore] = []
    for item in results:
        nid = item.get("id") or item.get("note_id") or ""
        if not nid:
            continue

        # noteCard 嵌套结构（MCP 官方格式）
        nc = item.get("noteCard") or item.get("note_card") or item
        interact = nc.get("interactInfo") or nc.get("interact_info") or {}
        user = nc.get("user") or {}

        title = (
            nc.get("displayTitle") or nc.get("title") or
            item.get("displayTitle") or item.get("title") or ""
        )
        note_type_raw = nc.get("type") or item.get("type") or "normal"
        note_type = "视频" if note_type_raw == "video" else "图文"
        author = user.get("nickname") or user.get("nickName") or ""
        author_id = user.get("userId") or user.get("user_id") or ""

        # 封面图（优先 urlDefault → urlPre）
        cover = nc.get("cover") or {}
        cover_url = cover.get("urlDefault") or cover.get("urlPre") or ""

        xsec_token = item.get("xsecToken") or item.get("xsec_token") or ""

        scores.append(score_note(
            note_id=nid,
            title=title,
            note_type=note_type,
            author=author,
            note_url=f"https://www.xiaohongshu.com/explore/{nid}?xsec_token={xsec_token}&xsec_source=pc_search",
            keyword=item.get("_keyword") or "",
            likes=interact.get("likedCount") or interact.get("liked_count") or 0,
            collects=interact.get("collectedCount") or interact.get("collected_count") or 0,
            comments=interact.get("commentCount") or interact.get("comment_count") or 0,
            shares=interact.get("sharedCount") or interact.get("shared_count") or 0,
            tags=item.get("tagList") or [],
        ))
        # 把额外字段附加到最后一条 score 上
        last = scores[-1]
        last.__dict__.update({
            "cover_url": cover_url,
            "xsec_token": xsec_token,
            "author_id": author_id,
        })

    scores.sort(key=lambda s: s.viral_score, reverse=True)
    return scores


def _extract_tags(text: str) -> list[str]:
    """从文本中提取 #标签。"""
    return re.findall(r"#(\w+)", text)


def save_analysis_csv(scores: list[NoteScore], output_dir: Path) -> Path:
    path = output_dir / "analysis" / f"ranked_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not scores:
        return path
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(scores[0].to_dict().keys()))
        writer.writeheader()
        for s in scores:
            writer.writerow(s.to_dict())
    return path

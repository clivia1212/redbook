from __future__ import annotations

import csv
import logging
import os
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

# ── 笔记 CSV 字段（10列）────────────────────────────────────────────────────
NOTE_FIELDS = [
    "关键词",
    "页码",
    "笔记id",
    "笔记链接",
    "笔记标题",
    "笔记类型",
    "点赞数",
    "用户id",
    "用户主页链接",
    "用户昵称",
]

# ── 评论 CSV 字段（10列）────────────────────────────────────────────────────
COMMENT_FIELDS = [
    "笔记链接",
    "页码",
    "评论者昵称",
    "评论者id",
    "评论者主页链接",
    "评论时间",
    "评论IP属地",
    "评论点赞数",
    "评论级别",
    "评论内容",
]

NOTE_URL_PREFIX    = "https://www.xiaohongshu.com/explore"
PROFILE_URL_PREFIX = "https://www.xiaohongshu.com/user/profile"


class CsvWriter:
    """增量 CSV 写入器：每次 write() 立即落盘，防止中途中断丢数据。"""

    def __init__(self, path: Path, fields: list[str]) -> None:
        self.path = path
        self.fields = fields
        self._exists = path.exists()
        path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, rows: list[dict]) -> None:
        if not rows:
            return
        mode = "a" if self._exists else "w"
        with open(self.path, mode, newline="", encoding="utf-8-sig") as fp:
            writer = csv.DictWriter(fp, fieldnames=self.fields, extrasaction="ignore")
            if not self._exists:
                writer.writeheader()
                self._exists = True
            writer.writerows(rows)
        logger.debug("CSV 写入 %s 行 → %s", len(rows), self.path)


# ── 工厂函数 ─────────────────────────────────────────────────────────────────

def note_csv_writer(output_dir: Path, keyword: str) -> CsvWriter:
    from .utils import sanitize_filename
    safe = sanitize_filename(keyword)
    ts = datetime.now().strftime("%Y%m%d")
    path = output_dir / "notes" / f"{safe}_{ts}.csv"
    return CsvWriter(path, NOTE_FIELDS)


def comment_csv_writer(output_dir: Path, note_id: str) -> CsvWriter:
    from .utils import sanitize_filename
    safe = sanitize_filename(note_id)
    ts = datetime.now().strftime("%Y%m%d")
    path = output_dir / "comments" / f"{safe}_{ts}.csv"
    return CsvWriter(path, COMMENT_FIELDS)


# ── 数据提取辅助 ──────────────────────────────────────────────────────────────

def parse_note_row(item: dict, keyword: str, page_num: int) -> dict | None:
    note_card = item.get("note_card") or item
    note_id = note_card.get("note_id") or item.get("id", "")
    if not note_id:
        return None

    raw_type = note_card.get("type", "normal")
    note_type = "视频" if raw_type == "video" else "图文"
    interact = note_card.get("interact_info") or {}
    user = note_card.get("user") or {}
    user_id = user.get("user_id", "")

    return {
        "关键词":     keyword,
        "页码":       page_num,
        "笔记id":     note_id,
        "笔记链接":   f"{NOTE_URL_PREFIX}/{note_id}",
        "笔记标题":   note_card.get("title") or note_card.get("desc", "")[:50],
        "笔记类型":   note_type,
        "点赞数":     interact.get("liked_count", "0"),
        "用户id":     user_id,
        "用户主页链接": f"{PROFILE_URL_PREFIX}/{user_id}" if user_id else "",
        "用户昵称":   user.get("nickname", ""),
    }


def parse_comment_row(
    comment: dict,
    note_url: str,
    page_num: int,
    level: str = "一级",
) -> dict:
    user_info = comment.get("user_info") or {}
    user_id = user_info.get("user_id", "")
    ts_ms = comment.get("create_time", 0)
    try:
        ts_str = datetime.fromtimestamp(int(ts_ms) / 1000).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        ts_str = str(ts_ms)

    return {
        "笔记链接":     note_url,
        "页码":         page_num,
        "评论者昵称":   user_info.get("nickname", ""),
        "评论者id":     user_id,
        "评论者主页链接": f"{PROFILE_URL_PREFIX}/{user_id}" if user_id else "",
        "评论时间":     ts_str,
        "评论IP属地":   comment.get("ip_location", ""),
        "评论点赞数":   comment.get("like_count", "0"),
        "评论级别":     level,
        "评论内容":     comment.get("content", ""),
    }

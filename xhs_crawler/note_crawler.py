from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from urllib.parse import urlparse

from .api_client import XhsApiClient
from .csv_writer import NOTE_URL_PREFIX, note_csv_writer, parse_note_row
from .metrics import CRAWL_NOTE_FAILED_TOTAL, CRAWL_NOTE_TOTAL
from .utils import rand_swing_ms

logger = logging.getLogger(__name__)

MAX_NOTES_HARD_LIMIT = 220   # 与小红书网页端搜索数量上限一致
PAGE_SIZE = 20


class NoteCrawler:
    """关键词/URL 笔记采集器（API 直接调用版）。

    - 每爬一页立即写 CSV，防止中断丢数据
    - 支持按笔记类型（all/video/image）和排序（general/latest/hottest）筛选
    - 最多采集 220 条（与网页端一致）
    """

    def __init__(
        self,
        api: XhsApiClient,
        output_dir: Path,
        note_type: str = "all",
        sort: str = "general",
        max_notes: int = MAX_NOTES_HARD_LIMIT,
        delay_ms_min: int = 1000,
        delay_ms_max: int = 2000,
    ) -> None:
        self.api = api
        self.output_dir = output_dir
        self.note_type = note_type
        self.sort = sort
        self.max_notes = min(max_notes, MAX_NOTES_HARD_LIMIT)
        self.delay_ms_min = delay_ms_min
        self.delay_ms_max = delay_ms_max

    async def crawl_keyword(self, keyword: str) -> int:
        """按关键词采集笔记，返回实际采集条数。"""
        writer = note_csv_writer(self.output_dir, keyword)
        total_collected = 0
        page_num = 1
        max_page = (self.max_notes + PAGE_SIZE - 1) // PAGE_SIZE

        logger.info("▶ 开始采集关键词「%s」type=%s sort=%s max=%s", keyword, self.note_type, self.sort, self.max_notes)

        while total_collected < self.max_notes and page_num <= max_page:
            try:
                resp = await self.api.search_notes(keyword, page_num, self.note_type, self.sort)
            except Exception:
                logger.exception("search_notes 失败 keyword=%s page=%s", keyword, page_num)
                CRAWL_NOTE_FAILED_TOTAL.labels(keyword=keyword).inc()
                break

            data = resp.get("data") or {}
            items = data.get("items") or []
            if not items:
                logger.info("关键词「%s」第 %s 页无数据，停止", keyword, page_num)
                break

            rows = []
            for item in items:
                if total_collected >= self.max_notes:
                    break
                row = parse_note_row(item, keyword, page_num)
                if row:
                    rows.append(row)
                    total_collected += 1

            if rows:
                writer.write(rows)
                CRAWL_NOTE_TOTAL.labels(keyword=keyword).inc(len(rows))
                logger.info("关键词「%s」第 %s 页采集 %s 条，累计 %s 条", keyword, page_num, len(rows), total_collected)

            has_more = data.get("has_more", False)
            if not has_more:
                break

            page_num += 1
            await asyncio.sleep(rand_swing_ms(self.delay_ms_min, self.delay_ms_max) / 1000)

        logger.info("✔ 关键词「%s」采集完成，共 %s 条 → %s", keyword, total_collected, writer.path)
        return total_collected

    async def crawl_url(self, note_url: str) -> list[str]:
        """从笔记 URL 提取 note_id，返回 [note_id] 供评论采集使用。"""
        note_id = _extract_note_id(note_url)
        if not note_id:
            logger.warning("无法从 URL 提取 note_id: %s", note_url)
            return []

        writer = note_csv_writer(self.output_dir, "url任务")
        row = {
            "关键词":     "url任务",
            "页码":       1,
            "笔记id":     note_id,
            "笔记链接":   f"{NOTE_URL_PREFIX}/{note_id}",
            "笔记标题":   "",
            "笔记类型":   "",
            "点赞数":     "",
            "用户id":     "",
            "用户主页链接": "",
            "用户昵称":   "",
        }
        writer.write([row])
        logger.info("URL 笔记已记录: %s", note_id)
        return [note_id]


def _extract_note_id(url: str) -> str | None:
    try:
        path = urlparse(url).path
        parts = [p for p in path.split("/") if p]
        for part in reversed(parts):
            if len(part) >= 16:
                return part
    except Exception:
        pass
    return None

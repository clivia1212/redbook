from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from .api_client import XhsApiClient
from .csv_writer import NOTE_URL_PREFIX
from .csv_writer import comment_csv_writer, parse_comment_row
from .utils import rand_swing_ms

logger = logging.getLogger(__name__)


class CommentCrawler:
    """笔记评论采集器。

    特性：
    - 每页采集完立即写 CSV（防止中断丢数据）
    - 支持评论关键词过滤（命中才保留）
    - 支持 IP 属地过滤（命中才保留）
    - 一、二级评论均采集
    - 采集与过滤同步进行，不等全量拉取完再筛选
    """

    def __init__(
        self,
        api: XhsApiClient,
        output_dir: Path,
        comment_keywords: list[str] | None = None,
        ip_location_filter: list[str] | None = None,
        max_comment_pages: int = 20,
        delay_ms_min: int = 1000,
        delay_ms_max: int = 2000,
    ) -> None:
        self.api = api
        self.output_dir = output_dir
        self.comment_keywords = [kw.strip() for kw in (comment_keywords or []) if kw.strip()]
        self.ip_location_filter = [ip.strip() for ip in (ip_location_filter or []) if ip.strip()]
        self.max_comment_pages = max_comment_pages
        self.delay_ms_min = delay_ms_min
        self.delay_ms_max = delay_ms_max

    async def crawl(self, note_id: str) -> int:
        """采集指定笔记的评论，返回实际保留条数（过滤后）。"""
        note_url = f"{NOTE_URL_PREFIX}/{note_id}"
        writer = comment_csv_writer(self.output_dir, note_id)
        total_saved = 0
        page_num = 1
        cursor = ""

        logger.info("▶ 开始采集评论 note_id=%s 关键词过滤=%s IP过滤=%s", note_id, self.comment_keywords, self.ip_location_filter)

        for _ in range(self.max_comment_pages):
            try:
                resp = await self.api.get_note_comments(note_id, cursor)
            except Exception:
                logger.exception("get_note_comments 失败 note_id=%s cursor=%s", note_id, cursor)
                break

            data = resp.get("data") or {}
            comments = data.get("comments") or []
            if not comments:
                break

            rows: list[dict] = []
            for comment in comments:
                # 一级评论
                row = parse_comment_row(comment, note_url, page_num, level="一级")
                if self._should_keep(row):
                    rows.append(row)

                # 二级评论（回复）
                for sub in comment.get("sub_comments") or []:
                    sub_row = parse_comment_row(sub, note_url, page_num, level="二级")
                    if self._should_keep(sub_row):
                        rows.append(sub_row)

            if rows:
                writer.write(rows)
                total_saved += len(rows)
                logger.info("评论 note_id=%s 第 %s 页保留 %s 条（过滤后），累计 %s 条", note_id, page_num, len(rows), total_saved)

            has_more = data.get("has_more", False)
            cursor = data.get("cursor", "")
            if not has_more or not cursor:
                break

            page_num += 1
            await asyncio.sleep(rand_swing_ms(self.delay_ms_min, self.delay_ms_max) / 1000)

        logger.info("✔ 评论采集完成 note_id=%s 保留 %s 条 → %s", note_id, total_saved, writer.path)
        return total_saved

    def _should_keep(self, row: dict) -> bool:
        """评论过滤逻辑：关键词 OR IP 属地均满足才保留（不设置过滤则全部保留）。"""
        content = row.get("评论内容", "")
        ip = row.get("评论IP属地", "")

        if self.comment_keywords:
            if not any(kw in content for kw in self.comment_keywords):
                return False

        if self.ip_location_filter:
            if not any(loc in ip for loc in self.ip_location_filter):
                return False

        return True

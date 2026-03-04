from __future__ import annotations

import json
import logging
from typing import Any

from playwright.async_api import Page

logger = logging.getLogger(__name__)

# ── 类型/排序枚举 ────────────────────────────────────────────────────────────
NOTE_TYPE_MAP: dict[str, int] = {
    "all":   0,   # 综合
    "video": 1,   # 视频
    "image": 2,   # 图文
}

SORT_MAP: dict[str, str] = {
    "general":  "general",             # 综合
    "latest":   "time_descending",     # 最新
    "hottest":  "popularity_descending",  # 最热
}

SEARCH_API   = "https://edith.xiaohongshu.com/api/sns/web/v1/search/notes"
COMMENT_API  = "https://edith.xiaohongshu.com/api/sns/web/v2/comment/page"
EXPLORE_URL  = "https://www.xiaohongshu.com/explore"

_FETCH_JS = """
async ([url, method, payload]) => {
    const opts = { method, headers: { 'Content-Type': 'application/json' } };
    if (payload !== null) opts.body = JSON.stringify(payload);
    try {
        const r = await fetch(url, opts);
        return await r.json();
    } catch (e) {
        return { __error: String(e) };
    }
}
"""


class XhsApiClient:
    """通过 Playwright 页面上下文发起 XHS Web API 请求。

    所有请求在已加载 xiaohongshu.com 的页面上下文中执行，
    浏览器端 JS 会自动注入签名头（x-s / x-t）与 Cookie，
    无需在 Python 层手动实现签名算法。
    """

    def __init__(self, page: Page) -> None:
        self.page = page

    async def _call(self, url: str, method: str = "GET", payload: dict | None = None) -> dict[str, Any]:
        result = await self.page.evaluate(_FETCH_JS, [url, method, payload])
        if not isinstance(result, dict):
            raise RuntimeError(f"API 返回非预期类型: {type(result)} — {result}")
        if result.get("__error"):
            raise RuntimeError(f"fetch 失败: {result['__error']}")
        code = result.get("code", result.get("status", 0))
        if code not in (0, 200, None):
            logger.warning("API 非成功响应 code=%s url=%s", code, url)
        return result

    async def search_notes(
        self,
        keyword: str,
        page_num: int = 1,
        note_type: str = "all",
        sort: str = "general",
    ) -> dict[str, Any]:
        payload = {
            "keyword":      keyword,
            "page":         page_num,
            "page_size":    20,
            "search_id":    _fake_search_id(keyword, page_num),
            "sort":         SORT_MAP.get(sort, "general"),
            "note_type":    NOTE_TYPE_MAP.get(note_type, 0),
            "ext_flags":    [],
            "image_formats": ["jpg", "webp", "avif"],
        }
        logger.debug("search_notes keyword=%s page=%s type=%s sort=%s", keyword, page_num, note_type, sort)
        return await self._call(SEARCH_API, "POST", payload)

    async def get_note_comments(self, note_id: str, cursor: str = "") -> dict[str, Any]:
        url = (
            f"{COMMENT_API}?note_id={note_id}"
            f"&cursor={cursor}&top_comment_id=&image_formats=jpg,webp,avif"
        )
        logger.debug("get_comments note_id=%s cursor=%s", note_id, cursor)
        return await self._call(url, "GET")

    async def ensure_page_ready(self) -> None:
        """确保页面已加载 xiaohongshu.com 以激活签名 JS。"""
        if not self.page.url.startswith("https://www.xiaohongshu.com"):
            await self.page.goto(EXPLORE_URL, wait_until="domcontentloaded", timeout=30000)
            logger.info("页面已就绪: %s", self.page.url)


def _fake_search_id(keyword: str, page: int) -> str:
    """生成稳定的 search_id，与浏览器行为一致即可。"""
    import hashlib
    raw = f"{keyword}-{page}"
    return hashlib.md5(raw.encode()).hexdigest()[:20]

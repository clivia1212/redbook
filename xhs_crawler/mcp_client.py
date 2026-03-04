"""
xiaohongshu-mcp HTTP 客户端（MCP over HTTP，官方 SDK 2.0 协议）。

协议流程：
  1. POST /mcp  method=initialize         → 响应头携带 Mcp-Session-Id
  2. POST /mcp  method=notifications/initialized  + Mcp-Session-Id  → 空响应体
  3. POST /mcp  method=tools/call         + Mcp-Session-Id  → 工具结果

MCP 服务器默认监听 :18060；可在 config.json 中通过 mcp_base_url 覆盖。
"""
from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger(__name__)

_DEFAULT_MCP_URL = "http://localhost:18060/mcp"
_COMMON_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/event-stream",
}


class McpSession:
    """一次性 MCP 会话：初始化 → 发送通知 → 调用工具 → 结束。"""

    def __init__(self, base_url: str = _DEFAULT_MCP_URL, timeout: int = 60) -> None:
        self.base_url = base_url
        self.timeout = timeout
        self._session_id: str | None = None
        self._req_id = 0

    def _next_id(self) -> int:
        self._req_id += 1
        return self._req_id

    def _headers(self) -> dict[str, str]:
        h = dict(_COMMON_HEADERS)
        if self._session_id:
            h["Mcp-Session-Id"] = self._session_id
        return h

    async def _post(self, payload: dict, ignore_empty: bool = False) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(self.base_url, json=payload, headers=self._headers())
            # 从响应头捕获 session id
            sid = resp.headers.get("mcp-session-id") or resp.headers.get("Mcp-Session-Id")
            if sid:
                self._session_id = sid
            if resp.status_code not in (200, 201, 202, 204):
                raise RuntimeError(f"MCP HTTP {resp.status_code}: {resp.text[:300]}")
            body = resp.text.strip()
            if not body:
                return {}
            return resp.json()

    async def initialize(self) -> None:
        """发送 initialize + initialized，建立会话。"""
        await self._post({
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "clientInfo": {"name": "xhs-studio", "version": "2.0"},
                "capabilities": {},
            },
        })
        # initialized notification（服务端返回空 body，正常）
        await self._post({
            "jsonrpc": "2.0",
            "method": "notifications/initialized",
            "params": {},
        }, ignore_empty=True)
        logger.debug("MCP session initialized: %s", self._session_id)

    async def call_tool(self, tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """调用工具，返回解析后的结果。"""
        if not self._session_id:
            await self.initialize()

        result = await self._post({
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": arguments},
        })

        if "error" in result:
            err = result["error"]
            # 会话过期则重建
            if "session" in str(err).lower() or "initialization" in str(err).lower():
                logger.warning("MCP 会话失效，重建后重试: %s", err)
                self._session_id = None
                await self.initialize()
                return await self.call_tool(tool_name, arguments)
            raise RuntimeError(f"MCP 工具错误 [{tool_name}]: {err}")

        return _unwrap_result(result.get("result", result))


def _unwrap_result(result: dict) -> dict:
    """把 MCP content 拆包：
    - text: 合并为 _text，并尝试 JSON 反序列化
    - image: 提取 base64（兼容登录二维码）
    """
    content = result.get("content") or []
    if not content:
        return result
    text_parts = [c.get("text", "") for c in content if c.get("type") == "text"]
    full_text = "\n".join(text_parts)

    # 兼容 image content（如 get_login_qrcode）
    image_item = next((c for c in content if c.get("type") == "image" and c.get("data")), None)
    image_payload: dict[str, Any] = {}
    if image_item:
        mime = image_item.get("mimeType") or "image/png"
        b64 = image_item.get("data", "")
        image_payload = {
            "base64": b64,
            "mime_type": mime,
            "qrcode": f"data:{mime};base64,{b64}" if b64 else "",
        }

    try:
        inner = json.loads(full_text)
        if isinstance(inner, dict):
            return {**inner, **image_payload}
        return {"data": inner, "_raw": full_text, **image_payload}
    except json.JSONDecodeError:
        return {"_text": full_text, **image_payload}


# ── 高级封装：每次调用自动建立新会话 ─────────────────────────────────────────

class XhsMcp:
    """xiaohongshu-mcp 工具封装，自动管理 HTTP 会话。"""

    def __init__(
        self,
        mcp_url: str = _DEFAULT_MCP_URL,
        binary_path: str | None = None,  # 保留参数兼容性，HTTP 模式不再使用
        timeout: int = 60,
    ) -> None:
        self.mcp_url = mcp_url
        self.timeout = timeout

    def _session(self) -> McpSession:
        return McpSession(self.mcp_url, self.timeout)

    async def _call(self, tool: str, args: dict) -> dict:
        s = self._session()
        await s.initialize()
        return await s.call_tool(tool, args)

    async def check_login(self) -> bool:
        status = await self.get_login_status()
        return status.get("logged_in", False) is True

    async def get_login_status(self) -> dict[str, Any]:
        try:
            result = await self._call("check_login_status", {})
            text = result.get("_text") or str(result)
            logged_in = "已登录" in text or result.get("isLoggedIn") is True
            username = ""
            m = re.search(r"用户名[:：]\s*(.+)", text)
            if m:
                username = m.group(1).strip()
            return {"logged_in": logged_in, "username": username, "raw": result}
        except Exception as e:
            logger.warning("check_login 失败: %s", e)
            return {"logged_in": False, "username": "", "raw": {}}

    async def get_login_qrcode(self) -> dict:
        return await self._call("get_login_qrcode", {})

    async def logout(self) -> dict:
        """退出登录：调用 MCP delete_cookies，清空登录态。"""
        return await self._call("delete_cookies", {})

    async def search_feeds(self, keyword: str, sort_by: str = "综合") -> dict:
        return await self._call("search_feeds", {
            "keyword": keyword,
            "filters": {"sort_by": sort_by},
        })

    async def get_feed_detail(self, feed_id: str, xsec_token: str) -> dict:
        return await self._call("get_feed_detail", {
            "feed_id": feed_id,
            "xsec_token": xsec_token,
        })

    async def publish_note(
        self,
        title: str,
        content: str,
        images: list[str],
        tags: list[str] | None = None,
        is_original: bool = False,
        visibility: str = "公开可见",
        schedule_at: str | None = None,
    ) -> dict:
        args: dict[str, Any] = {
            "title": title[:20],
            "content": content,
            "images": images,
        }
        if tags:
            args["tags"] = tags
        if is_original:
            args["is_original"] = True
        if visibility != "公开可见":
            args["visibility"] = visibility
        if schedule_at:
            args["schedule_at"] = schedule_at
        return await self._call("publish_content", args)

    async def post_comment(self, feed_id: str, content: str) -> dict:
        return await self._call("post_comment_to_feed", {
            "feed_id": feed_id,
            "content": content,
        })


# 旧版兼容别名
McpClient = McpSession

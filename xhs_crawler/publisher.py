"""
发布工作流：将生成的笔记通过 xiaohongshu-mcp 发布到小红书。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .mcp_client import XhsMcp

logger = logging.getLogger(__name__)


@dataclass
class PublishRequest:
    title: str
    content: str
    images: list[str]           # 本地路径或 HTTP URL
    tags: list[str]
    is_original: bool = False
    visibility: str = "公开可见"  # 公开可见 / 仅自己可见 / 仅互关好友可见
    schedule_at: str | None = None  # ISO8601，如 "2024-01-20T10:30:00+08:00"


@dataclass
class PublishResult:
    success: bool
    message: str
    raw_response: dict[str, Any]


class Publisher:
    def __init__(self, binary_path: str | None = None, mcp_url: str | None = None) -> None:
        url = mcp_url or "http://localhost:18060/mcp"
        self.mcp = XhsMcp(mcp_url=url)

    async def publish(self, req: PublishRequest) -> PublishResult:
        """发布笔记，返回结果。"""
        if not req.images:
            return PublishResult(
                success=False,
                message="发布失败：至少需要 1 张图片",
                raw_response={},
            )

        # 验证本地图片是否存在
        valid_images = []
        for img in req.images:
            if img.startswith(("http://", "https://")):
                valid_images.append(img)
            elif Path(img).exists():
                valid_images.append(str(Path(img).resolve()))
            else:
                logger.warning("图片不存在，跳过: %s", img)

        if not valid_images:
            return PublishResult(
                success=False,
                message="发布失败：没有有效的图片路径",
                raw_response={},
            )

        try:
            raw = await self.mcp.publish_note(
                title=req.title,
                content=req.content,
                images=valid_images,
                tags=req.tags,
                is_original=req.is_original,
                visibility=req.visibility,
                schedule_at=req.schedule_at,
            )
            text = raw.get("_text") or str(raw)
            success = "成功" in text or "published" in text.lower() or "发布" in text
            return PublishResult(
                success=success,
                message=text[:200] if text else "发布完成",
                raw_response=raw,
            )
        except Exception as exc:
            logger.exception("发布失败")
            return PublishResult(
                success=False,
                message=f"发布出错: {exc}",
                raw_response={},
            )

    async def check_login(self) -> bool:
        try:
            return await self.mcp.check_login()
        except Exception:
            return False

    async def get_qrcode(self) -> dict:
        return await self.mcp.get_login_qrcode()

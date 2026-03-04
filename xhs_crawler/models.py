from __future__ import annotations

from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field
from sqlalchemy import Column, UniqueConstraint
from sqlalchemy.types import JSON as SqlJson
from sqlmodel import Field as SqlField
from sqlmodel import SQLModel


class ImageInfo(BaseModel):
    src: str
    local_path: str | None = None
    filename: str | None = None


class OriginalPageBase(SQLModel):
    crawl_keyword: str = SqlField(max_length=255, description="抓取关键词")
    page_id: str | None = SqlField(default=None, max_length=255, description="文章ID")
    crawl_url: str = SqlField(max_length=2048, description="抓取URL")
    url: str = SqlField(max_length=2048, description="文章实际URL")
    title: str = SqlField(max_length=512, description="文章标题")
    author: str = SqlField(max_length=255, description="作者")
    publish_time: datetime | None = SqlField(default=None, description="发布时间")
    content: str = SqlField(description="HTML内容")
    markdown: str = SqlField(description="Markdown内容")
    images: list[ImageInfo] = SqlField(default_factory=list, sa_column=Column(SqlJson), description="图片列表")
    ctime: datetime = SqlField(default_factory=datetime.now, description="抓取时间")
    mtime: datetime | None = SqlField(default=None, description="更新时间")

    def to_dump_dict(self) -> dict:
        data = self.model_dump()
        # JSON 序列化兼容 datetime 与 Pydantic 子模型
        data["ctime"] = self.ctime.isoformat() if self.ctime else None
        data["mtime"] = self.mtime.isoformat() if self.mtime else None
        data["publish_time"] = self.publish_time.isoformat() if self.publish_time else None
        data["images"] = [img.model_dump() if isinstance(img, ImageInfo) else img for img in self.images]
        return data

    def markdown_with_meta(self) -> str:
        lines = [
            f"# {self.title}",
            "",
            f"- 作者: {self.author}",
            f"- 关键词: {self.crawl_keyword}",
            f"- 笔记ID: {self.page_id or 'unknown'}",
            f"- 链接: {self.url}",
            "",
            self.markdown or "",
        ]
        if self.images:
            lines.append("")
            lines.append("## 图片")
            for image in self.images:
                if isinstance(image, ImageInfo):
                    src = image.src
                    local = image.local_path
                else:
                    src = image.get("src", "")
                    local = image.get("local_path")
                if local:
                    rel = Path(local).as_posix()
                    lines.append(f"- {src} -> {rel}")
                else:
                    lines.append(f"- {src}")
        lines.append("")
        return "\n".join(lines)


class OriginalPage(OriginalPageBase, table=True):
    __tablename__ = "original_page"
    __table_args__ = (UniqueConstraint("crawl_keyword", "page_id", name="uq_original_page_keyword_page_id"),)

    id: int | None = SqlField(default=None, primary_key=True)


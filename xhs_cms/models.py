"""CMS 数据模型。"""
from datetime import datetime
from typing import Optional

from sqlmodel import Field, SQLModel


class CrawlNote(SQLModel, table=True):
    """采集的爆款笔记。"""
    __tablename__ = "crawl_notes"

    id: Optional[int] = Field(default=None, primary_key=True)
    note_id: str = Field(index=True)
    title: str = ""
    content: str = ""
    cover_url: str = ""
    viral_score: float = 0.0
    likes: int = 0
    collects: int = 0
    comments: int = 0
    keyword: str = ""
    note_type: str = "图文"
    author: str = ""
    note_url: str = ""
    crawled_at: Optional[datetime] = Field(default_factory=datetime.now)
    raw_json: str = ""


class ContentDraft(SQLModel, table=True):
    """内容草稿（AI 生成或编辑）。"""
    __tablename__ = "content_drafts"

    id: str = Field(primary_key=True)
    topic: str = ""
    title: str = ""
    content: str = ""
    tags: str = ""  # JSON 数组字符串
    ref_note_ids: str = ""  # JSON 数组
    images: str = ""  # JSON 数组
    status: str = "draft"  # draft | ready
    created_at: Optional[datetime] = Field(default_factory=datetime.now)
    updated_at: Optional[datetime] = Field(default_factory=datetime.now)


class ImageAsset(SQLModel, table=True):
    """图片素材（上传 / AI 生成）。"""
    __tablename__ = "image_assets"

    id: Optional[int] = Field(default=None, primary_key=True)
    path: str = Field(index=True)
    source: str = "upload"  # upload | ai_generate
    prompt: str = ""  # 生图时的提示词（仅 ai_generate）
    related_id: str = ""
    created_at: Optional[datetime] = Field(default_factory=datetime.now)


class PublishRecord(SQLModel, table=True):
    """发布记录。"""
    __tablename__ = "publish_records"

    id: Optional[int] = Field(default=None, primary_key=True)
    draft_id: str = Field(index=True)
    status: str = ""  # scheduled | publishing | published | failed
    xhs_note_id: str = ""
    xhs_url: str = ""
    error_message: str = ""
    scheduled_at: Optional[datetime] = None
    published_at: Optional[datetime] = None
    created_at: Optional[datetime] = Field(default_factory=datetime.now)

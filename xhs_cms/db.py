"""CMS 数据库初始化与会话。"""
from pathlib import Path

from sqlmodel import Session, SQLModel, create_engine

from xhs_cms.models import ContentDraft, CrawlNote, ImageAsset, PublishRecord

DB_PATH = Path(__file__).resolve().parent.parent / "cms.db"
ENGINE = create_engine(f"sqlite:///{DB_PATH}", echo=False)


def init_db() -> None:
    """创建表结构。"""
    SQLModel.metadata.create_all(ENGINE)


def get_session() -> Session:
    return Session(ENGINE)

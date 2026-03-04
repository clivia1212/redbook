from __future__ import annotations

import json
from pathlib import Path

import aiofiles
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel import select

from .models import OriginalPage


class Storage:
    def __init__(self, database_url: str) -> None:
        self.engine = create_engine(database_url, echo=False)
        SQLModel.metadata.create_all(self.engine)

    def exists_note(self, crawl_keyword: str, page_id: str | None) -> bool:
        if not page_id:
            return False
        with Session(self.engine) as session:
            stmt = select(OriginalPage.id).where(
                OriginalPage.crawl_keyword == crawl_keyword,
                OriginalPage.page_id == page_id,
            )
            return session.exec(stmt).first() is not None

    def save_db(self, page: OriginalPage) -> bool:
        payload = page.model_dump()
        payload["images"] = [
            item.model_dump() if hasattr(item, "model_dump") else item for item in payload.get("images", [])
        ]
        row = OriginalPage(**payload)
        with Session(self.engine) as session:
            try:
                session.add(row)
                session.commit()
                return True
            except IntegrityError:
                session.rollback()
                return False

    async def save_json(self, path: Path, payload: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        async with aiofiles.open(path, "w", encoding="utf-8") as fp:
            await fp.write(json.dumps(payload, ensure_ascii=False, indent=2))

    async def save_markdown(self, path: Path, content: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        async with aiofiles.open(path, "w", encoding="utf-8") as fp:
            await fp.write(content)


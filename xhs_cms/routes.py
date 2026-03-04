"""CMS API 路由。"""
import json
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Body, HTTPException, Query
from sqlmodel import col, select

from xhs_cms.db import get_session
from xhs_cms.models import ContentDraft, CrawlNote, PublishRecord

router = APIRouter(prefix="/api/cms", tags=["cms"])


# ── 采集笔记 ────────────────────────────────────────────────────────────────

@router.get("/notes")
def list_notes(
    keyword: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    with get_session() as s:
        stmt = select(CrawlNote).order_by(
            col(CrawlNote.viral_score).desc(),
            col(CrawlNote.crawled_at).desc(),
        )
        if keyword:
            kw = f"%{keyword}%"
            stmt = stmt.where(
                (CrawlNote.keyword.like(kw)) | (CrawlNote.title.like(kw))
            )
        all_rows = s.exec(stmt).all()
        total = len(all_rows)
        rows = all_rows[offset : offset + limit]
        return {
            "notes": [
                {
                    "id": r.id,
                    "note_id": r.note_id,
                    "title": r.title,
                    "viral_score": r.viral_score,
                    "likes": r.likes,
                    "collects": r.collects,
                    "comments": r.comments,
                    "keyword": r.keyword,
                    "note_type": r.note_type,
                    "author": r.author,
                    "note_url": r.note_url,
                    "cover_url": r.cover_url,
                    "crawled_at": r.crawled_at.isoformat() if r.crawled_at else "",
                }
                for r in rows
            ],
            "total": total,
        }


@router.get("/notes/{note_id}")
def get_note(note_id: str):
    with get_session() as s:
        r = s.exec(select(CrawlNote).where(CrawlNote.note_id == note_id)).first()
        if not r:
            raise HTTPException(404, "笔记不存在")
        return {
            "id": r.id,
            "note_id": r.note_id,
            "title": r.title,
            "content": r.content,
            "cover_url": r.cover_url,
            "viral_score": r.viral_score,
            "likes": r.likes,
            "collects": r.collects,
            "comments": r.comments,
            "keyword": r.keyword,
            "note_type": r.note_type,
            "author": r.author,
            "note_url": r.note_url,
            "crawled_at": r.crawled_at.isoformat() if r.crawled_at else "",
        }


# ── 内容草稿 ────────────────────────────────────────────────────────────────

def _draft_to_dict(d: ContentDraft) -> dict:
    tags = []
    try:
        tags = json.loads(d.tags) if d.tags else []
    except Exception:
        pass
    images = []
    try:
        images = json.loads(d.images) if d.images else []
    except Exception:
        pass
    ref_note_ids = []
    try:
        ref_note_ids = json.loads(d.ref_note_ids) if d.ref_note_ids else []
    except Exception:
        pass
    return {
        "id": d.id,
        "topic": d.topic,
        "title": d.title,
        "content": d.content,
        "tags": tags,
        "images": images,
        "ref_note_ids": ref_note_ids,
        "status": d.status,
        "created_at": d.created_at.isoformat() if d.created_at else "",
        "updated_at": d.updated_at.isoformat() if d.updated_at else "",
    }


@router.get("/drafts")
def list_drafts(
    status: Optional[str] = Query(None),
    keyword: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    with get_session() as s:
        stmt = select(ContentDraft).order_by(col(ContentDraft.created_at).desc())
        if status:
            stmt = stmt.where(ContentDraft.status == status)
        if keyword:
            kw = f"%{keyword}%"
            stmt = stmt.where(
                (ContentDraft.topic.like(kw))
                | (ContentDraft.title.like(kw))
                | (ContentDraft.content.like(kw))
            )
        all_rows = s.exec(stmt).all()
        total = len(all_rows)
        rows = all_rows[offset : offset + limit]
        return {"items": [_draft_to_dict(r) for r in rows], "total": total}


@router.get("/drafts/{draft_id}")
def get_draft(draft_id: str):
    with get_session() as s:
        d = s.exec(select(ContentDraft).where(ContentDraft.id == draft_id)).first()
        if not d:
            raise HTTPException(404, "草稿不存在")
        return _draft_to_dict(d)


@router.post("/drafts")
def create_draft(draft: dict):
    did = draft.get("id", "").strip()
    if not did:
        raise HTTPException(400, "缺少 id")
    topic = str(draft.get("topic", ""))
    title = str(draft.get("title", ""))
    content = str(draft.get("content", ""))
    tags = draft.get("tags") or []
    images = draft.get("images") or []
    ref_note_ids = draft.get("ref_note_ids") or []
    status = str(draft.get("status", "draft"))

    with get_session() as s:
        existing = s.exec(select(ContentDraft).where(ContentDraft.id == did)).first()
        if existing:
            existing.topic = topic
            existing.title = title
            existing.content = content
            existing.tags = json.dumps(tags, ensure_ascii=False)
            existing.images = json.dumps(images, ensure_ascii=False)
            existing.ref_note_ids = json.dumps(ref_note_ids, ensure_ascii=False)
            existing.status = status
            existing.updated_at = datetime.now()
            s.add(existing)
            s.commit()
            s.refresh(existing)
            return _draft_to_dict(existing)
        d = ContentDraft(
            id=did,
            topic=topic,
            title=title,
            content=content,
            tags=json.dumps(tags, ensure_ascii=False),
            images=json.dumps(images, ensure_ascii=False),
            ref_note_ids=json.dumps(ref_note_ids, ensure_ascii=False),
            status=status,
        )
        s.add(d)
        s.commit()
        s.refresh(d)
        return _draft_to_dict(d)


@router.put("/drafts/{draft_id}")
def update_draft(draft_id: str, payload: dict):
    with get_session() as s:
        d = s.exec(select(ContentDraft).where(ContentDraft.id == draft_id)).first()
        if not d:
            raise HTTPException(404, "草稿不存在")
        if "topic" in payload:
            d.topic = str(payload["topic"])
        if "title" in payload:
            d.title = str(payload["title"])
        if "content" in payload:
            d.content = str(payload["content"])
        if "tags" in payload:
            d.tags = json.dumps(payload["tags"] if isinstance(payload["tags"], list) else [], ensure_ascii=False)
        if "images" in payload:
            d.images = json.dumps(payload["images"] if isinstance(payload["images"], list) else [], ensure_ascii=False)
        if "status" in payload:
            d.status = str(payload["status"])
        d.updated_at = datetime.now()
        s.add(d)
        s.commit()
        s.refresh(d)
        return _draft_to_dict(d)


@router.delete("/drafts/{draft_id}")
def delete_draft(draft_id: str):
    with get_session() as s:
        d = s.exec(select(ContentDraft).where(ContentDraft.id == draft_id)).first()
        if not d:
            raise HTTPException(404, "草稿不存在")
        s.delete(d)
        s.commit()
    return {"deleted": True}


# ── 发布记录 ────────────────────────────────────────────────────────────────

@router.get("/publish-records")
def list_publish_records(
    status: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    with get_session() as s:
        stmt = select(PublishRecord).order_by(col(PublishRecord.created_at).desc())
        if status:
            stmt = stmt.where(PublishRecord.status == status)
        all_rows = s.exec(stmt).all()
        total = len(all_rows)
        rows = all_rows[offset : offset + limit]
        return {
            "items": [
                {
                    "id": r.id,
                    "draft_id": r.draft_id,
                    "status": r.status,
                    "xhs_note_id": r.xhs_note_id,
                    "xhs_url": r.xhs_url,
                    "error_message": r.error_message,
                    "published_at": r.published_at.isoformat() if r.published_at else "",
                    "created_at": r.created_at.isoformat() if r.created_at else "",
                }
                for r in rows
            ],
            "total": total,
        }


# ── 发布草稿 ──────────────────────────────────────────────────────────────────

@router.post("/drafts/{draft_id}/publish")
async def publish_draft(draft_id: str, req: dict = Body(default_factory=dict)):
    """发布指定草稿到小红书。req 可含 is_original, visibility, schedule_at。"""
    with get_session() as s:
        d = s.exec(select(ContentDraft).where(ContentDraft.id == draft_id)).first()
        if not d:
            raise HTTPException(404, "草稿不存在")
        tags = json.loads(d.tags) if d.tags else []
        images = json.loads(d.images) if d.images else []
        req = req or {}
        if not images:
            raise HTTPException(400, "草稿无图片，请先在发布页添加图片")
        from xhs_crawler.publisher import Publisher, PublishRequest
        pub = Publisher()
        result = await pub.publish(PublishRequest(
            title=d.title,
            content=d.content,
            images=images,
            tags=tags,
            is_original=req.get("is_original", False),
            visibility=req.get("visibility", "公开可见"),
            schedule_at=req.get("schedule_at"),
        ))
        from datetime import datetime
        from xhs_cms.models import PublishRecord
        rec = PublishRecord(
            draft_id=draft_id,
            status="published" if result.success else "failed",
            error_message="" if result.success else result.message,
            published_at=datetime.now() if result.success else None,
        )
        if result.success:
            raw = result.raw_response or {}
            if isinstance(raw, dict):
                rec.xhs_note_id = str(raw.get("note_id") or raw.get("id") or "")
                rec.xhs_url = str(raw.get("url") or raw.get("note_url") or "")
        s.add(rec)
        s.commit()
        if not result.success:
            raise HTTPException(500, result.message)
        return {"success": True, "message": result.message, "record_id": rec.id}

#!/usr/bin/env python3
"""将 notes_cache.json 和 outputs/generations/*.json 迁移到 CMS 数据库。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

# 项目根目录
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from xhs_cms.db import get_session, init_db
from xhs_cms.models import ContentDraft, CrawlNote


def migrate_notes_cache():
    cache_path = ROOT / "outputs" / "notes_cache.json"
    if not cache_path.exists():
        print("  notes_cache.json 不存在，跳过")
        return 0
    data = json.loads(cache_path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        print("  notes_cache.json 格式错误")
        return 0
    from datetime import datetime
    count = 0
    with get_session() as s:
        from sqlmodel import select
        for n in data:
            note_id = n.get("note_id") or ""
            if not note_id:
                continue
            existing = s.exec(select(CrawlNote).where(CrawlNote.note_id == note_id)).first()
            if existing:
                continue
            s.add(CrawlNote(
                note_id=note_id,
                title=n.get("title", ""),
                viral_score=float(n.get("viral_score", 0)),
                likes=int(n.get("likes", 0)),
                collects=int(n.get("collects", 0)),
                comments=int(n.get("comments", 0)),
                keyword=n.get("keyword", ""),
                note_type=n.get("note_type", "图文"),
                author=n.get("author", ""),
                note_url=n.get("note_url", ""),
                cover_url=n.get("cover_url", ""),
                raw_json=json.dumps(n, ensure_ascii=False),
            ))
            count += 1
        s.commit()
    print(f"  迁移采集笔记: {count} 条")
    return count


def migrate_generations():
    gen_dir = ROOT / "outputs" / "generations"
    if not gen_dir.exists():
        print("  generations 目录不存在，跳过")
        return 0
    count = 0
    with get_session() as s:
        from sqlmodel import select
        for p in sorted(gen_dir.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            draft_id = p.stem
            existing = s.exec(select(ContentDraft).where(ContentDraft.id == draft_id)).first()
            if existing:
                continue
            tags = data.get("tags") or []
            images = data.get("images") or []
            s.add(ContentDraft(
                id=draft_id,
                topic=data.get("topic", ""),
                title=data.get("title", ""),
                content=data.get("content", ""),
                tags=json.dumps(tags, ensure_ascii=False),
                images=json.dumps(images, ensure_ascii=False),
                ref_note_ids="[]",
                status="draft",
            ))
            count += 1
        s.commit()
    print(f"  迁移内容草稿: {count} 条")
    return count


def main():
    print("初始化 CMS 数据库…")
    init_db()
    print("迁移 notes_cache.json → crawl_notes")
    migrate_notes_cache()
    print("迁移 generations/*.json → content_drafts")
    migrate_generations()
    print("迁移完成。")


if __name__ == "__main__":
    main()

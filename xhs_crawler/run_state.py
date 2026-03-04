from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from threading import Lock

from .utils import sanitize_filename


@dataclass
class KeywordRunStats:
    keyword: str
    success: int = 0
    failed: int = 0
    skipped: int = 0
    started_at: str | None = None
    finished_at: str | None = None
    status: str = "pending"

    def to_dict(self) -> dict:
        return {
            "keyword": self.keyword,
            "success": self.success,
            "failed": self.failed,
            "skipped": self.skipped,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "status": self.status,
        }


class RunState:
    """采集运行状态管理（run_id + checkpoint + summary）。"""

    def __init__(self, output_dir: str, run_id: str, keywords: list[str]) -> None:
        self.output_root = Path(output_dir).expanduser().resolve()
        self.run_id = run_id
        self.runs_dir = self.output_root / "runs"
        self.checkpoints_dir = self.output_root / "_checkpoints"
        self.summary_path = self.runs_dir / f"{run_id}.json"
        self.keyword_stats: dict[str, KeywordRunStats] = {
            keyword: KeywordRunStats(keyword=keyword) for keyword in keywords
        }
        self._lock = Lock()

    def init_summary(self) -> None:
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self.checkpoints_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "run_id": self.run_id,
            "status": "running",
            "started_at": datetime.now().isoformat(),
            "finished_at": None,
            "keywords": [item.to_dict() for item in self.keyword_stats.values()],
        }
        self.summary_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def mark_keyword_start(self, keyword: str) -> None:
        with self._lock:
            item = self.keyword_stats[keyword]
            item.started_at = datetime.now().isoformat()
            item.status = "running"
            self._flush_summary(status="running")

    def mark_keyword_done(self, keyword: str, status: str = "done") -> None:
        with self._lock:
            item = self.keyword_stats[keyword]
            item.finished_at = datetime.now().isoformat()
            item.status = status
            self._flush_summary(status="running")

    def mark_run_done(self, status: str = "done") -> None:
        with self._lock:
            self._flush_summary(status=status, finished_at=datetime.now().isoformat())

    def has_failures(self) -> bool:
        with self._lock:
            return any(item.status == "failed" or item.failed > 0 for item in self.keyword_stats.values())

    def inc_success(self, keyword: str) -> None:
        with self._lock:
            self.keyword_stats[keyword].success += 1

    def inc_failed(self, keyword: str) -> None:
        with self._lock:
            self.keyword_stats[keyword].failed += 1

    def inc_skipped(self, keyword: str) -> None:
        with self._lock:
            self.keyword_stats[keyword].skipped += 1

    def checkpoint_path(self, keyword: str) -> Path:
        safe = sanitize_filename(keyword)
        return self.checkpoints_dir / f"{safe}.json"

    def load_checkpoint_ids(self, keyword: str) -> set[str]:
        path = self.checkpoint_path(keyword)
        if not path.exists():
            return set()
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            note_ids = payload.get("note_ids", [])
            if isinstance(note_ids, list):
                return {str(item) for item in note_ids}
        except Exception:
            return set()
        return set()

    def append_checkpoint_id(self, keyword: str, note_id: str) -> None:
        with self._lock:
            path = self.checkpoint_path(keyword)
            current_ids = self.load_checkpoint_ids(keyword)
            current_ids.add(note_id)
            payload = {
                "keyword": keyword,
                "updated_at": datetime.now().isoformat(),
                "note_ids": sorted(current_ids),
            }
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    def _flush_summary(self, status: str, finished_at: str | None = None) -> None:
        existing = {}
        if self.summary_path.exists():
            try:
                existing = json.loads(self.summary_path.read_text(encoding="utf-8"))
            except Exception:
                existing = {}
        payload = {
            "run_id": self.run_id,
            "status": status,
            "started_at": existing.get("started_at") or datetime.now().isoformat(),
            "finished_at": finished_at if finished_at is not None else existing.get("finished_at"),
            "keywords": [item.to_dict() for item in self.keyword_stats.values()],
        }
        self.summary_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


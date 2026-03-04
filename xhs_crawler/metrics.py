from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram, start_http_server

CRAWL_KEYWORD_TOTAL = Counter("xhs_crawl_keyword_total", "Total crawled keywords")
CRAWL_NOTE_TOTAL = Counter("xhs_crawl_note_total", "Total crawled notes", ["keyword"])
CRAWL_NOTE_FAILED_TOTAL = Counter("xhs_crawl_note_failed_total", "Total failed note extractions", ["keyword"])
CRAWL_RETRY_TOTAL = Counter("xhs_crawl_retry_total", "Total retries", ["stage"])
ACTIVE_WORKERS = Gauge("xhs_active_workers", "Current active keyword workers")
KEYWORD_DURATION_SECONDS = Histogram("xhs_keyword_duration_seconds", "Duration of keyword crawl", ["keyword"])


def start_metrics_server(host: str, port: int) -> None:
    start_http_server(port=port, addr=host)


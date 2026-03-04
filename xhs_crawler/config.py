from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError


class CrawlerConfig(BaseModel):
    # ── 浏览器 ───────────────────────────────────────────────────────────────
    headless: bool = True
    base_url: str = "https://www.xiaohongshu.com/explore"
    browser_channel: str | None = "chrome"
    browser_executable_path: str | None = None
    browser_launch_timeout_ms: int = 45000

    # ── Cookie（二选一：JSON 文件 或 cookie.txt 纯文本）─────────────────────
    cookies_file: str = "./cookies.json"
    cookie_txt_file: str = "./cookie.txt"

    # ── 输出 ─────────────────────────────────────────────────────────────────
    output_dir: str = "./outputs"
    database_url: str = "sqlite:///./xhs.db"

    # ── 笔记采集参数 ─────────────────────────────────────────────────────────
    note_keywords: list[str] = Field(default_factory=list)
    note_urls: list[str] = Field(default_factory=list)
    note_type: str = "all"            # all / video / image（综合/视频/图文）
    sort: str = "general"             # general / latest / hottest（综合/最新/最热）
    max_notes_per_keyword: int = 220  # 最多 220 条（与网页端一致）

    # ── 评论采集参数 ─────────────────────────────────────────────────────────
    crawl_comments: bool = False
    comment_keywords: list[str] = Field(default_factory=list)   # 评论关键词过滤
    ip_location_filter: list[str] = Field(default_factory=list) # IP 属地过滤
    max_comment_pages: int = 20

    # ── 请求控制 ─────────────────────────────────────────────────────────────
    delay_ms_min: int = 1000          # 每页间隔最小 ms（约 1~2s）
    delay_ms_max: int = 2000
    request_timeout: int = 30
    max_retries: int = 3
    retry_base_delay_ms: int = 600

    # ── 监控 ─────────────────────────────────────────────────────────────────
    metrics_enabled: bool = True
    metrics_host: str = "0.0.0.0"
    metrics_port: int = 9109
    log_as_json: bool = False

    # ── 兼容旧字段（保留，供历史 config.json 使用）──────────────────────────
    keywords: list[str] = Field(default_factory=list)
    resume_enabled: bool = True
    keyword_concurrency: int = 1
    circuit_breaker_threshold: int = 8
    download_images: bool = False
    save_as_json: bool = False
    save_as_markdown: bool = False
    extra_http_headers: dict[str, str] = Field(default_factory=dict)
    scroll_pause_ms: int = 900
    min_action_delay_ms: int = 200
    max_action_delay_ms: int = 900
    max_scroll_times: int = 8

    def effective_keywords(self) -> list[str]:
        """合并 note_keywords 与旧字段 keywords（兼容）。"""
        seen: dict[str, None] = {}
        for kw in self.note_keywords + self.keywords:
            if kw:
                seen[kw] = None
        return list(seen)

    @classmethod
    def from_file(cls, path: str | Path) -> "CrawlerConfig":
        raw_path = Path(path).expanduser().resolve()
        payload: dict[str, Any] = json.loads(raw_path.read_text(encoding="utf-8"))
        return cls.model_validate(payload)


def load_config(path: str | Path) -> CrawlerConfig:
    try:
        return CrawlerConfig.from_file(path)
    except FileNotFoundError as exc:
        raise RuntimeError(f"配置文件不存在: {path}") from exc
    except ValidationError as exc:
        raise RuntimeError(f"配置文件字段错误: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"配置文件 JSON 格式错误: {exc}") from exc

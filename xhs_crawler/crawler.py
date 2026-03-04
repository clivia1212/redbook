from __future__ import annotations

import asyncio
import json
import logging
import warnings
from pathlib import Path
from time import perf_counter
from urllib.parse import parse_qs, urlparse

from dateutil import parser as date_parser
from playwright.async_api import Browser, BrowserContext, Locator, Page, Playwright, async_playwright

from .config import CrawlerConfig
from .downloader import download_images
from .metrics import (
    ACTIVE_WORKERS,
    CRAWL_KEYWORD_TOTAL,
    CRAWL_NOTE_FAILED_TOTAL,
    CRAWL_NOTE_TOTAL,
    CRAWL_RETRY_TOTAL,
    KEYWORD_DURATION_SECONDS,
    start_metrics_server,
)
from .models import ImageInfo, OriginalPage
from .run_state import RunState
from .storage import Storage
from .utils import now_slug, rand_swing_ms, retry_async, sanitize_filename

logger = logging.getLogger(__name__)


class CrawlAccountPool:
    """多账号轮换池（基于 cookie 文件列表）。"""

    def __init__(self, config: CrawlerConfig) -> None:
        files = list(config.cookie_files)
        if not files:
            files = [config.cookies_file]
        self.cookie_files = [str(Path(path).expanduser().resolve()) for path in files]
        self._index = 0
        self._lock = asyncio.Lock()

    async def next_cookie_file(self) -> str:
        async with self._lock:
            file_path = self.cookie_files[self._index % len(self.cookie_files)]
            self._index += 1
            return file_path


class XiaohongshuCrawler:
    """小红书笔记采集主控制器。"""

    def __init__(self, config: CrawlerConfig):
        self.config = config
        self.browser: Browser | None = None
        self.playwright: Playwright | None = None
        self.storage = Storage(config.database_url)
        self.account_pool = CrawlAccountPool(config)
        self.run_id = now_slug()
        self.run_state = RunState(config.output_dir, self.run_id, config.keywords)

    async def start_browser(self) -> None:
        self.playwright = await async_playwright().start()
        launch_kwargs: dict = {
            "headless": self.config.headless,
            "timeout": self.config.browser_launch_timeout_ms,
        }
        if self.config.browser_executable_path:
            launch_kwargs["executable_path"] = self.config.browser_executable_path
        elif self.config.browser_channel:
            launch_kwargs["channel"] = self.config.browser_channel

        try:
            self.browser = await self.playwright.chromium.launch(**launch_kwargs)
        except Exception as exc:
            # 某些环境下 Playwright 的 bundled browser 路径可能失效，兜底尝试系统 Chrome。
            logger.warning("默认浏览器启动失败，尝试回退到系统 Chrome。error=%s", exc)
            fallback = {
                "headless": self.config.headless,
                "timeout": self.config.browser_launch_timeout_ms,
                "channel": "chrome",
            }
            self.browser = await self.playwright.chromium.launch(**fallback)
        logger.info("浏览器启动完成")
        if self.config.metrics_enabled:
            start_metrics_server(self.config.metrics_host, self.config.metrics_port)
            logger.info("Prometheus 指标服务启动: http://%s:%s", self.config.metrics_host, self.config.metrics_port)

    async def close_browser(self) -> None:
        if self.browser:
            await self.browser.close()
            self.browser = None
        if self.playwright:
            await self.playwright.stop()
            self.playwright = None
        logger.info("浏览器已关闭")

    async def run(self) -> None:
        if not self.config.keywords:
            raise RuntimeError("keywords 不能为空")
        self.run_state.init_summary()
        logger.info("采集任务开始 run_id=%s keywords=%s", self.run_id, len(self.config.keywords))
        await self.start_browser()
        try:
            sem = asyncio.Semaphore(max(1, self.config.keyword_concurrency))
            tasks = [asyncio.create_task(self._run_keyword_task(keyword, sem)) for keyword in self.config.keywords]
            await asyncio.gather(*tasks)
            self.run_state.mark_run_done(status="failed" if self.run_state.has_failures() else "done")
        finally:
            await self.close_browser()

    async def _run_keyword_task(self, keyword: str, sem: asyncio.Semaphore) -> None:
        async with sem:
            ACTIVE_WORKERS.inc()
            start = perf_counter()
            cookie_file = await self.account_pool.next_cookie_file()
            context: BrowserContext | None = None
            self.run_state.mark_keyword_start(keyword)
            try:
                context = await self._new_context_with_cookies(cookie_file)
                runner = XiaohongshuCrawlKeyword(
                    config=self.config,
                    context=context,
                    storage=self.storage,
                    keyword=keyword,
                    run_state=self.run_state,
                )
                await retry_async(
                    fn=runner.run,
                    max_retries=self.config.max_retries,
                    base_delay_ms=self.config.retry_base_delay_ms,
                    on_retry=lambda i, e: self._on_retry("keyword_run", keyword, i, e),
                )
                CRAWL_KEYWORD_TOTAL.inc()
                self.run_state.mark_keyword_done(keyword, status="done")
            except Exception:
                logger.exception("关键词任务失败: %s", keyword)
                self.run_state.inc_failed(keyword)
                self.run_state.mark_keyword_done(keyword, status="failed")
            finally:
                if context:
                    await context.close()
                ACTIVE_WORKERS.dec()
                KEYWORD_DURATION_SECONDS.labels(keyword=keyword).observe(perf_counter() - start)

    def _on_retry(self, stage: str, keyword: str, attempt: int, error: Exception) -> None:
        CRAWL_RETRY_TOTAL.labels(stage=stage).inc()
        logger.warning("重试中 stage=%s keyword=%s attempt=%s error=%s", stage, keyword, attempt, error)

    async def _new_context_with_cookies(self, cookie_file: str) -> BrowserContext:
        if not self.browser:
            raise RuntimeError("浏览器尚未启动")
        context = await self.browser.new_context(extra_http_headers=self.config.extra_http_headers)

        cookies = json.loads(Path(cookie_file).read_text(encoding="utf-8"))
        if isinstance(cookies, dict) and "cookies" in cookies:
            cookies = cookies["cookies"]
        if not isinstance(cookies, list):
            raise RuntimeError(f"cookie 文件格式错误: {cookie_file}")
        await context.add_cookies(cookies)
        return context


class XiaohongshuCrawlKeyword:
    """单关键词采集流程。"""

    def __init__(
        self,
        config: CrawlerConfig,
        context: BrowserContext,
        storage: Storage,
        keyword: str,
        run_state: RunState,
    ):
        self.config = config
        self.context = context
        self.storage = storage
        self.keyword = keyword
        self.run_state = run_state
        self.md_gen = None
        self.md_gen_initialized = False
        self.base_output = Path(config.output_dir).expanduser().resolve() / sanitize_filename(keyword)
        self.errors_dir = self.base_output / "errors"
        self.resume_ids: set[str] = set()

    async def run(self) -> None:
        self.base_output.mkdir(parents=True, exist_ok=True)
        if self.config.resume_enabled:
            self.resume_ids = self.run_state.load_checkpoint_ids(self.keyword)
            if self.resume_ids:
                logger.info("断点续采已加载 keyword=%s ids=%s", self.keyword, len(self.resume_ids))
        page = await self.context.new_page()
        logger.info("开始采集关键词: %s", self.keyword)
        try:
            await page.goto(self.config.base_url, wait_until="domcontentloaded")
            await self.check_login(page)

            ok = await self.search_notes(page, self.keyword)
            if not ok:
                logger.warning("关键词搜索失败: %s", self.keyword)
                return

            await self._crawl_result_cards(page)
        finally:
            await page.close()

    async def check_login(self, page: Page) -> None:
        login_container = page.locator(".login-container")
        login_btn = login_container.get_by_role("button", name="登录")
        if await login_btn.is_visible():
            raise RuntimeError("登录状态失效，请更新 cookies.json 或 cookie_files")

    async def search_notes(self, page: Page, keyword: str) -> bool:
        try:
            search_input = await self._first_visible_locator(
                page,
                [
                    ".input-box #search-input",
                    "input[placeholder*='搜索']",
                    "input.search-input",
                ],
                timeout_ms=12000,
            )
            if not search_input:
                logger.error("未找到搜索输入框 keyword=%s", keyword)
                return False
            await search_input.wait_for(state="visible", timeout=12000)
            await search_input.click()
            await search_input.fill(keyword)
            await page.wait_for_timeout(rand_swing_ms(self.config.min_action_delay_ms, self.config.max_action_delay_ms))

            search_btn = await self._first_visible_locator(
                page,
                [
                    ".input-box .search-icon",
                    "button:has-text('搜索')",
                    ".search-icon",
                ],
                timeout_ms=5000,
            )
            if search_btn:
                await search_btn.click()
            else:
                await page.keyboard.press("Enter")
            await page.wait_for_timeout(rand_swing_ms(1600, 2600))

            image_btn = await self._first_visible_locator(
                page,
                [
                    "#image",
                    "div.filter:has-text('图文')",
                    "button:has-text('图文')",
                    "span:has-text('图文')",
                ],
                timeout_ms=5000,
            )
            if image_btn:
                await image_btn.click()
                await page.wait_for_timeout(rand_swing_ms(600, 1400))
            return True
        except Exception:
            logger.exception("搜索流程异常 keyword=%s", keyword)
            return False

    async def _crawl_result_cards(self, page: Page) -> None:
        seen_ids: set[str] = set()
        collected = 0
        consecutive_failures = 0

        for _ in range(self.config.max_scroll_times):
            cards = await self._resolve_cards(page)
            total = await cards.count()
            if total == 0:
                await page.wait_for_timeout(rand_swing_ms(800, 1600))

            for idx in range(total):
                if collected >= self.config.max_notes_per_keyword:
                    return
                card = cards.nth(idx)
                try:
                    note = await retry_async(
                        fn=lambda: self.extract_note_detail(page, card, idx),
                        max_retries=self.config.max_retries,
                        base_delay_ms=self.config.retry_base_delay_ms,
                        on_retry=lambda i, e: self._on_note_retry(i, e),
                    )
                    if not note or not note.page_id or note.page_id in seen_ids:
                        continue
                    seen_ids.add(note.page_id)

                    await self._save_note(note)
                    collected += 1
                    consecutive_failures = 0
                    CRAWL_NOTE_TOTAL.labels(keyword=self.keyword).inc()
                    logger.info("关键词 %s 已采集 %s/%s: %s", self.keyword, collected, self.config.max_notes_per_keyword, note.title)
                except Exception:
                    consecutive_failures += 1
                    self.run_state.inc_failed(self.keyword)
                    CRAWL_NOTE_FAILED_TOTAL.labels(keyword=self.keyword).inc()
                    logger.exception("处理卡片异常 keyword=%s idx=%s", self.keyword, idx)
                    await self._save_error_page(page, f"card_{idx}")
                    await self._try_close_note_modal(page)
                    if consecutive_failures >= self.config.circuit_breaker_threshold:
                        raise RuntimeError(
                            f"触发熔断 keyword={self.keyword} consecutive_failures={consecutive_failures}"
                        )

            await page.mouse.wheel(0, 2600)
            await page.wait_for_timeout(self.config.scroll_pause_ms + rand_swing_ms(0, 600))

    def _on_note_retry(self, attempt: int, error: Exception) -> None:
        CRAWL_RETRY_TOTAL.labels(stage="note_detail").inc()
        logger.warning("详情提取重试 keyword=%s attempt=%s error=%s", self.keyword, attempt, error)

    async def extract_note_detail(self, page: Page, card: Locator, index: int) -> OriginalPage | None:
        cover = card.locator("a.cover")
        if await cover.count() == 0:
            return None

        await cover.first.evaluate("el => el.click()")
        try:
            note_container = page.locator(".note-container")
            await note_container.wait_for(state="visible", timeout=12000)

            note_id = self._extract_note_id_from_url(page.url)
            title = await self._safe_text(note_container.locator(".note-content .title"))
            author = await self._safe_text(note_container.locator(".author-container .username"))
            content_html = await self._safe_html(note_container.locator(".note-content .desc"))
            publish_time = await self._extract_publish_time(note_container)
            image_urls = await self._extract_image_urls(note_container)

            images = [ImageInfo(src=url) for url in image_urls]
            markdown = self._generate_markdown_from_html(content_html)
            crawl_url = await self._extract_card_url(card)
            return OriginalPage(
                crawl_keyword=self.keyword,
                page_id=note_id or f"unknown_{index}_{now_slug()}",
                crawl_url=crawl_url or page.url,
                url=page.url,
                title=title or "无标题",
                author=author or "未知作者",
                publish_time=publish_time,
                content=content_html or "",
                markdown=markdown,
                images=images,
            )
        finally:
            await self._try_close_note_modal(page)

    async def _save_note(self, note: OriginalPage) -> None:
        if note.page_id and note.page_id in self.resume_ids:
            self.run_state.inc_skipped(self.keyword)
            logger.debug("断点跳过已处理笔记 keyword=%s page_id=%s", note.crawl_keyword, note.page_id)
            return

        if self.storage.exists_note(note.crawl_keyword, note.page_id):
            self.run_state.inc_skipped(self.keyword)
            logger.debug("跳过重复笔记 keyword=%s page_id=%s", note.crawl_keyword, note.page_id)
            return

        note_id = sanitize_filename(note.page_id or f"unknown_{now_slug()}")
        note_dir = self.base_output / note_id
        image_dir = note_dir / "images"
        note_dir.mkdir(parents=True, exist_ok=True)

        if self.config.download_images and note.images:
            await retry_async(
                fn=lambda: download_images(
                    note_id=note_id,
                    images=note.images,
                    target_dir=image_dir,
                    timeout_sec=self.config.request_timeout,
                    headers=self.config.extra_http_headers,
                ),
                max_retries=self.config.max_retries,
                base_delay_ms=self.config.retry_base_delay_ms,
                on_retry=lambda i, e: self._on_download_retry(i, e, note_id),
            )

        inserted = self.storage.save_db(note)
        if not inserted:
            self.run_state.inc_skipped(self.keyword)
            logger.debug("数据库唯一约束拦截重复 keyword=%s page_id=%s", note.crawl_keyword, note.page_id)
            return

        if self.config.save_as_json:
            await self.storage.save_json(note_dir / "note.json", note.to_dump_dict())
        if self.config.save_as_markdown:
            await self.storage.save_markdown(note_dir / "note.md", note.markdown_with_meta())
        self.run_state.inc_success(self.keyword)
        if note.page_id:
            self.run_state.append_checkpoint_id(self.keyword, note.page_id)
            self.resume_ids.add(note.page_id)

    def _on_download_retry(self, attempt: int, error: Exception, note_id: str) -> None:
        CRAWL_RETRY_TOTAL.labels(stage="download_images").inc()
        logger.warning("图片下载重试 note_id=%s attempt=%s error=%s", note_id, attempt, error)

    async def _extract_image_urls(self, note_container: Locator) -> list[str]:
        image_urls: list[str] = []
        swiper_wrapper = note_container.locator(".swiper-wrapper")
        candidates = swiper_wrapper.locator("div[data-swiper-slide-index]:not(.swiper-slide-duplicate) img")
        count = await candidates.count()
        for i in range(count):
            src = await candidates.nth(i).get_attribute("src")
            if src and src not in image_urls:
                image_urls.append(src)
        return image_urls

    async def _extract_publish_time(self, note_container: Locator):
        time_locator = note_container.locator(".bottom-container .date")
        if await time_locator.count() == 0:
            return None
        text = (await time_locator.first.inner_text()).strip()
        if not text:
            return None
        try:
            return date_parser.parse(text)
        except Exception:
            return None

    async def _extract_card_url(self, card: Locator) -> str | None:
        link = card.locator("a.cover")
        if await link.count() == 0:
            return None
        href = await link.first.get_attribute("href")
        if not href:
            return None
        if href.startswith("http"):
            return href
        return f"https://www.xiaohongshu.com{href}"

    def _extract_note_id_from_url(self, url: str) -> str | None:
        parsed = urlparse(url)
        parts = [part for part in parsed.path.split("/") if part]
        if parts and len(parts[-1]) >= 8:
            return parts[-1]
        query = parse_qs(parsed.query)
        if query.get("note_id"):
            return query["note_id"][0]
        return None

    def _generate_markdown_from_html(self, html_content: str) -> str:
        if not html_content.strip():
            return ""
        if not self.md_gen_initialized:
            self.md_gen_initialized = True
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    from crawl4ai.markdown_generation_strategy import DefaultMarkdownGenerator

                self.md_gen = DefaultMarkdownGenerator()
            except Exception:
                self.md_gen = None
        if not self.md_gen:
            return html_content
        res = self.md_gen.generate_markdown(
            input_html=html_content,
            base_url="https://www.xiaohongshu.com",
            options={"ignore_links": True, "ignore_images": True},
        )
        return res.fit_markdown or res.raw_markdown or ""

    async def _save_error_page(self, page: Page, keyword: str) -> None:
        self.errors_dir.mkdir(parents=True, exist_ok=True)
        name = f"{sanitize_filename(keyword)}_{now_slug()}"
        image_path = self.errors_dir / f"{name}.png"
        html_path = self.errors_dir / f"{name}.html"
        try:
            await page.screenshot(path=str(image_path), full_page=True)
            html_path.write_text(await page.content(), encoding="utf-8")
        except Exception:
            logger.exception("保存错误页面失败")

    async def _safe_text(self, locator: Locator) -> str:
        if await locator.count() == 0:
            return ""
        try:
            return (await locator.first.inner_text()).strip()
        except Exception:
            return ""

    async def _safe_html(self, locator: Locator) -> str:
        if await locator.count() == 0:
            return ""
        try:
            return (await locator.first.inner_html()).strip()
        except Exception:
            return ""

    async def _try_close_note_modal(self, page: Page) -> None:
        close_candidates = [page.locator(".close-circle"), page.locator(".close-icon")]
        for candidate in close_candidates:
            try:
                if await candidate.count() > 0:
                    await candidate.first.click(timeout=1500)
                    await page.wait_for_timeout(rand_swing_ms(200, 700))
                    return
            except Exception:
                continue
        try:
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(rand_swing_ms(200, 700))
            return
        except Exception:
            pass
        try:
            await page.mouse.click(20, 20)
            await asyncio.sleep(0.2)
        except Exception:
            pass

    async def _resolve_cards(self, page: Page) -> Locator:
        selectors = [
            "section.note-item",
            "div.note-item",
            "div[class*='note-item']",
            "section:has(a.cover)",
            "article",
        ]
        for selector in selectors:
            locator = page.locator(selector)
            if await locator.count() > 0:
                return locator
        return page.locator("section.note-item")

    async def _first_visible_locator(self, page: Page, selectors: list[str], timeout_ms: int) -> Locator | None:
        end_time = perf_counter() + (timeout_ms / 1000)
        while perf_counter() < end_time:
            for selector in selectors:
                try:
                    locator = page.locator(selector)
                    if await locator.count() > 0 and await locator.first.is_visible():
                        return locator.first
                except Exception:
                    continue
            await page.wait_for_timeout(150)
        return None


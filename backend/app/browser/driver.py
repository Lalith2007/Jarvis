"""
Browser driver abstraction (Sprint 13.6).

`BrowserDriver` is the interface browser capabilities call; `PlaywrightDriver`
is the real implementation (lazy-imported so the backend runs without browser
binaries installed). `browser_manager` holds the active driver and is
driver-injectable for hermetic tests (FakeBrowserDriver).

Sessions map to isolated Playwright browser contexts, giving per-session cookie
persistence and multi-tab isolation.
"""

import json
from abc import ABC, abstractmethod
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from importlib.resources import files
from threading import Lock
from typing import Any


class BrowserDriver(ABC):
    @abstractmethod
    def navigate(self, session_id: str, url: str) -> dict: ...

    @abstractmethod
    def extract(self, session_id: str, selector: str | None = None) -> str: ...

    @abstractmethod
    def click(self, session_id: str, selector: str) -> None: ...

    @abstractmethod
    def fill(self, session_id: str, selector: str, value: str) -> None: ...

    @abstractmethod
    def capture(self, session_id: str, kind: str, path: str) -> str: ...

    @abstractmethod
    def cookies(self, session_id: str) -> list[dict]: ...

    def available(self) -> bool:
        return True

    def close(self, session_id: str) -> None:  # pragma: no cover - optional
        pass

    def shutdown(self) -> None:  # pragma: no cover - optional
        pass


class PlaywrightDriver(BrowserDriver):
    """Real driver. Requires `playwright install` for browser binaries."""

    _TIMEOUT_MS = 10_000
    _MAX_CONTEXTS = 16

    def __init__(self):
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix='jarvis-browser')
        self._gate = Lock()
        self._closed = False
        self._pw = None
        self._browser = None
        self._verified = False
        self._contexts: dict[str, Any] = {}
        self._pages: dict[str, Any] = {}

    def available(self) -> bool:
        return self._verified and not self._closed

    @staticmethod
    def _expected_chromium_version() -> str:
        manifest = files('playwright').joinpath('driver', 'package', 'browsers.json')
        rows = json.loads(manifest.read_text(encoding='utf-8'))['browsers']
        version, = (row['browserVersion'] for row in rows if row['name'] == 'chromium-headless-shell')
        if not isinstance(version, str) or not version:
            raise ValueError('Missing pinned browser version')
        return version

    @staticmethod
    def _start_playwright():
        from playwright.sync_api import sync_playwright

        return sync_playwright().start()

    def _call(self, operation):
        # Sync Playwright objects are bound to the thread that starts them; never queue another payload.
        if not self._gate.acquire(blocking=False):
            raise RuntimeError('Browser operation already active')
        try:
            if self._closed:
                raise RuntimeError('Browser is shut down')
            return self._worker.submit(operation).result()
        finally:
            self._gate.release()

    def _page(self, session_id: str, *, open_context: bool = False):
        if not session_id:
            raise PermissionError('Browser session missing')
        if session_id in self._pages:
            return self._pages[session_id]
        if not open_context:
            raise PermissionError('Browser session is not open')
        if len(self._contexts) >= self._MAX_CONTEXTS:
            raise RuntimeError('Browser context limit reached')
        if self._browser is None:
            try:
                expected = self._expected_chromium_version()
                self._pw = self._start_playwright()
                self._browser = self._pw.chromium.launch(headless=True, timeout=self._TIMEOUT_MS)
                actual = self._browser.version
            except Exception:
                self._stop_browser()
                raise RuntimeError('Browser startup failed; check the pinned Playwright Chromium installation') from None
            if actual != expected:
                self._stop_browser()
                raise RuntimeError('Browser version does not match the pinned Playwright Chromium installation')
            self._verified = True
        context = self._browser.new_context(accept_downloads=False)
        try:
            context.set_default_timeout(self._TIMEOUT_MS)
            page = context.new_page()
        except Exception:
            with suppress(Exception):
                context.close()
            raise
        self._contexts[session_id] = context
        self._pages[session_id] = page
        return page

    def navigate(self, session_id, url):
        def run():
            page = self._page(session_id, open_context=True)
            page.goto(url, wait_until='domcontentloaded')
            return {'url': page.url, 'title': page.title()}

        return self._call(run)

    def extract(self, session_id, selector=None):
        def run():
            return self._page(session_id).inner_text(selector or 'body')

        return self._call(run)

    def click(self, session_id, selector):
        self._call(lambda: self._page(session_id).click(selector))

    def fill(self, session_id, selector, value):
        self._call(lambda: self._page(session_id).fill(selector, value))

    def capture(self, session_id, kind, path):
        def run():
            page = self._page(session_id)
            if kind == 'pdf':
                page.pdf(path=path)
            else:
                page.screenshot(path=path, full_page=True)
            return path

        return self._call(run)

    def cookies(self, session_id):
        return self._call(lambda: self._contexts[session_id].cookies() if session_id in self._contexts else [])

    def _close_context(self, session_id):
        self._pages.pop(session_id, None)
        context = self._contexts.pop(session_id, None)
        if context is not None:
            context.close()  # Playwright closes any owned pages with the context.

    def close(self, session_id):
        self._call(lambda: self._close_context(session_id))

    def _stop_browser(self):
        self._verified = False
        for session_id in tuple(self._contexts):
            with suppress(Exception):
                self._close_context(session_id)
        try:
            if self._browser is not None:
                self._browser.close()
        finally:
            self._browser = None
            if self._pw is not None:
                try:
                    self._pw.stop()
                finally:
                    self._pw = None

    def shutdown(self) -> None:
        with self._gate:
            if self._closed:
                return
            self._closed = True
            try:
                if self._pw is not None:
                    self._worker.submit(self._stop_browser).result()
            finally:
                self._worker.shutdown(cancel_futures=True)


class BrowserManager:
    def __init__(self):
        self._driver: BrowserDriver | None = None
        self._lock = Lock()

    def set_driver(self, driver: BrowserDriver) -> None:
        with self._lock:
            if self._driver is not None and self._driver is not driver:
                self._driver.shutdown()
            self._driver = driver

    def driver(self) -> BrowserDriver:
        with self._lock:
            if self._driver is None:
                self._driver = PlaywrightDriver()
            return self._driver

    def shutdown(self) -> None:
        with self._lock:
            driver, self._driver = self._driver, None
            if driver is not None:
                driver.shutdown()


browser_manager = BrowserManager()

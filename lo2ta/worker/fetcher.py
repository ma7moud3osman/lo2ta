"""Polite page fetching: per-site rate limit with jitter, HTTP or real browser, block detection."""

import contextlib
import os
import random
import threading
import time
from urllib.parse import urlsplit

import httpx

from lo2ta.adapters.base import BlockedError

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
BLOCK_STATUSES = {403, 429, 503}


class RateLimiter:
    """At most one request per `interval` seconds per host, plus 0–50% random jitter."""

    def __init__(self, sleep=time.sleep, clock=time.monotonic):
        self._next: dict[str, float] = {}
        self._lock = threading.Lock()
        self._sleep = sleep
        self._clock = clock

    def wait(self, host: str, interval: float) -> None:
        with self._lock:
            now = self._clock()
            ready = self._next.get(host, now)
            self._next[host] = max(ready, now) + interval * (1 + random.random() * 0.5)
        if ready > now:
            self._sleep(ready - now)


class Fetcher:
    def __init__(self, browser_channel: str | None = None, limiter: RateLimiter | None = None):
        self.limiter = limiter or RateLimiter()
        self.http = httpx.Client(
            headers={
                "User-Agent": USER_AGENT,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9,ar;q=0.8",
            },
            follow_redirects=True,
            timeout=30,
        )
        default = os.environ.get("LO2TA_BROWSER_CHANNEL", "chromium")
        self.browser_channel = browser_channel or default
        self._pw = None
        self._browser = None
        self._context = None

    def get(
        self,
        url: str,
        *,
        browser: bool = False,
        min_interval: float = 20,
        wait_for: str | None = None,
        group: str | None = None,
        group_interval: float = 0,
    ) -> str:
        host = urlsplit(url).hostname or ""
        if group:
            self.limiter.wait(f"group:{group}", group_interval)
        self.limiter.wait(host, min_interval)
        return self._browser_get(url, wait_for) if browser else self._http_get(url)

    def _http_get(self, url: str) -> str:
        resp = self.http.get(url)
        if resp.status_code in BLOCK_STATUSES:
            raise BlockedError(f"HTTP {resp.status_code} from {url}")
        resp.raise_for_status()
        return resp.text

    def _browser_get(self, url: str, wait_for: str | None = None) -> str:
        from playwright.sync_api import Error as PlaywrightError

        if self._context is None:
            from playwright.sync_api import sync_playwright

            self._pw = sync_playwright().start()
            self._browser = self._pw.chromium.launch(headless=True, channel=self.browser_channel)
            self._context = self._browser.new_context(locale="en-US", user_agent=USER_AGENT)
        page = self._context.new_page()
        try:
            resp = page.goto(url, wait_until="domcontentloaded", timeout=60_000)
            if resp is not None and resp.status in BLOCK_STATUSES:
                raise BlockedError(f"HTTP {resp.status} from {url}")
            if wait_for:
                # On timeout parse what we have; the adapter decides if it is enough.
                with contextlib.suppress(PlaywrightError):
                    page.wait_for_selector(wait_for, timeout=10_000)
            page.wait_for_timeout(1500)  # let client-side rendering settle
            return page.content()
        except PlaywrightError as e:
            if "ERR_HTTP2_PROTOCOL_ERROR" in str(e) or "ERR_CONNECTION_RESET" in str(e):
                raise BlockedError(f"browser refused: {e}") from e
            raise
        finally:
            page.close()

    def close(self) -> None:
        self.http.close()
        if self._browser is not None:
            self._browser.close()
        if self._pw is not None:
            self._pw.stop()


def browser_available(channel: str | None = None) -> bool:
    """True when Playwright is installed and the configured browser can start."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False
    channel = channel or os.environ.get("LO2TA_BROWSER_CHANNEL", "chromium")
    try:
        with sync_playwright() as pw:
            pw.chromium.launch(headless=True, channel=channel).close()
        return True
    except Exception:
        return False

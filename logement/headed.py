"""A headed Scrapling browser for DataDome-protected search pages that load from GitHub's runners without a cookie.

Measured on runners 2026-12-27 (8 runners x 3 fresh sessions, straight to the search URL, nothing clicked): Logic-Immo
13 of 24 sessions with headless=False + real_chrome=True (both flags needed), SeLoger 21 of 24. A refused session gets a
1.5 KB DataDome block page (403), so every URL is tried up to three times, each time in a fresh session, with a pause in
between. 2026-12-29 (runner test, 4 fresh sessions each): straight to a Logic-Immo search page 0 of 4, but the site's home page first
and the search page in the same session 4 of 4 -- every fresh session therefore opens the home page first.
Needs a display (xvfb-run on a runner) and Chrome; only deep sweeps use it. A refusal ends as a clean Blocked,
never as an empty list.
"""
import time
from urllib.parse import urlsplit

from .errors import Blocked

SLEEP = time.sleep
MARKS = ("geo.captcha-delivery.com", "captcha-delivery.com/captcha")


class HeadedSession:
    def __init__(self, attempts=3, pause=5.0):
        self.attempts, self.pause, self.sess, self.warmed = attempts, pause, None, False

    def _open(self):
        from scrapling.fetchers import StealthySession

        self.sess = StealthySession(headless=False, real_chrome=True, solve_cloudflare=True, network_idle=True, timeout=90000)
        self.sess.__enter__()
        self.warmed = False

    def _warm(self, url):
        """Open the site's home page once per fresh session, so DataDome has seen a normal first visit before the search."""
        if self.warmed:
            return
        self.warmed = True
        parts = urlsplit(url)
        try:
            self.sess.fetch(f"{parts.scheme}://{parts.netloc}/", page_action=lambda p: p.wait_for_timeout(4000))
        except Exception:
            pass  # the search page below decides whether this session is good

    def close(self):
        if self.sess is not None:
            try:
                self.sess.__exit__(None, None, None)
            except Exception:
                pass
            self.sess = None

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()
        return False

    def get(self, url):
        """The page's HTML from the first attempt that is not a refusal; Blocked when every attempt is."""
        last = "no attempt"
        for n in range(1, self.attempts + 1):
            if self.sess is None:
                self._open()
            self._warm(url)
            page = self.sess.fetch(url, page_action=lambda p: p.wait_for_timeout(3000))
            raw = getattr(page, "html_content", None)
            html = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw if raw is not None else page.body)
            if page.status not in (403, 429, 503) and not any(m in html.lower() for m in MARKS):
                return html
            last = f"HTTP {page.status}"
            self.close()  # a refused session is burnt: the next try starts clean
            if n < self.attempts:
                SLEEP(self.pause)
        raise Blocked(f"{last} after {self.attempts} fresh browser sessions")

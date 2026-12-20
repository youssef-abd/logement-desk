"""AVendreALouer: DataDome-protected, but -- unlike Leboncoin/SeLoger/Logic-Immo -- Scrapling's real_chrome
mode (a genuine Chrome binary, not its own patched one) gets through cleanly on its own, confirmed from both
the owner's home IP and a GitHub Actions runner (2026-12-19): no PC button, no shared cookie, no human
interaction needed at all. Runs fully in the cloud, same shape as pap.py's Scrapling use (but real_chrome
instead of solve_cloudflare: this site's own DataDome isn't a Cloudflare challenge, so that solver finds
nothing to solve and still gets refused).

Each result page server-renders its cards directly into the HTML (no embedded JSON store like the other
sites) -- but each has precise data-testid attributes (property-price, property-card-wide-title, a plain
href) rather than needing to guess at loose numbers in the markup: a card's raw text contains several
unrelated price-like numbers (a nested "similar listings" widget), so the naive "any digit then €" approach
silently picks the wrong one -- the named fields do not have that problem.

Some listings' photos come from img.leboncoin.fr's own CDN: this site republishes at least part of
Leboncoin's own inventory, so there is real overlap with the existing leboncoin source. Still worth having:
Leboncoin's own cloud runs are frequently blocked, so this can surface ads that source misses that run.
"""
import re
import time
from urllib.parse import unquote

from ..errors import Blocked, DriftError
from .. import districts
from ..listing import Listing

SLEEP = time.sleep
CARD = re.compile(r'data-testid="property-card-wide"')
PRICE = re.compile(r'data-testid="property-price"[^>]*>(.*?)</', re.S)
TITLE = re.compile(r'data-testid="property-card-wide-title"[^>]*>(.*?)</', re.S)
HREF = re.compile(r'href="(/location/[^"]+)"')
DESC = re.compile(r'data-testid="property-card-wide-desc"[^>]*>(.*?)</', re.S)
IMG = re.compile(r"url=(https%3A%2F%2F[^&\"]+)")
CHALLENGE = ("geo.captcha-delivery.com",)
ROOMS = re.compile(r"(\d+)\s*pi[eè]ces?", re.I)
SURFACE = re.compile(r"(\d+)\s*m")
DISTRICT = re.compile(rf"({districts.NAMES})-(\d+)e-", re.I)


def _text(m):
    return re.sub(r"\s+", " ", m.group(1)).strip() if m else ""


def parse_html(page_html, max_photos):
    if any(s in page_html.lower() for s in CHALLENGE) and not CARD.search(page_html):
        raise Blocked("DataDome challenge page")
    idxs = [m.start() for m in CARD.finditer(page_html)] + [len(page_html)]
    if len(idxs) == 1:
        raise DriftError("no listing cards found")
    out = []
    for i in range(len(idxs) - 1):
        card = page_html[idxs[i]:idxs[i + 1]]
        href = HREF.search(card)
        price_raw = _text(PRICE.search(card))
        digits = re.sub(r"\D", "", price_raw.split("CC")[0].split("/")[0]) if price_raw else ""
        if not href or not digits:
            continue
        title = _text(TITLE.search(card))
        desc = _text(DESC.search(card))
        text = f"{title} {desc}"
        rooms = ROOMS.search(title)
        surface = SURFACE.search(title)
        d = DISTRICT.search(href.group(1))
        source_id = href.group(1).rsplit("-", 1)[-1]
        out.append(Listing(
            source="avendrealouer", source_id=source_id, url="https://www.avendrealouer.fr" + href.group(1),
            title=title, rent_cc=float(digits), surface_m2=float(surface.group(1)) if surface else None,
            rooms=int(rooms.group(1)) if rooms else None, district=(districts.of(d.group(1), d.group(2)) or (None,))[0] if d else None,
            furnished=False if re.search(r"non[ -]meubl", text, re.I) else (True if re.search(r"meubl", text, re.I) else None),
            poster="agence", description=desc[:600],
            photos=[unquote(u) for u in IMG.findall(card)][:max_photos],
        ))
    return out


class _Browser:
    """Scrapling's real_chrome mode (a genuine Chrome, not Scrapling's own patched one): gets through
    AVendreALouer's DataDome on its own, confirmed 2026-12-19 from a GitHub runner. Opened on first use,
    reused across pages; the caller closes it."""

    def __init__(self):
        self.sess = None

    def get(self, url):
        if self.sess is None:
            from scrapling.fetchers import StealthySession

            self.sess = StealthySession(headless=True, real_chrome=True, network_idle=True, timeout=90000)
            self.sess.__enter__()
        page = self.sess.fetch(url)
        raw = getattr(page, "html_content", None)
        html = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw if raw is not None else page.body)
        if page.status in (403, 429, 503):
            raise Blocked(f"HTTP {page.status}")
        return html

    def close(self):
        if self.sess is not None:
            self.sess.__exit__(None, None, None)
            self.sess = None


def _page_url(url, n):
    return url if n == 1 else f"{url}?page={n}"


def fetch(profile):
    opts = profile["sources"]["avendrealouer"]
    pages = opts.get("deep_pages", 4) if profile.get("deep", False) else 1
    browser = _Browser()
    out, seen = [], set()
    try:
        for url in opts["urls"]:
            for n in range(1, pages + 1):
                try:
                    items = parse_html(browser.get(_page_url(url, n)), profile["max_photos"])
                except Blocked:
                    if n == 1 and not out:
                        raise
                    break
                new = [l for l in items if l.source_id not in seen]
                if not new:
                    break
                seen.update(l.source_id for l in new)
                out += new
                if n < pages:
                    SLEEP(1.5)
    finally:
        browser.close()
    return out

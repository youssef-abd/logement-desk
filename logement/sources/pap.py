import html as htmllib
import re
import time
import urllib.error

from .. import districts, relay
from ..errors import SESSION_DEAD, Blocked
from ..listing import Listing

SLEEP = time.sleep
SPLIT = '<div class="col-1-3">'
SPLIT_MARK = "search-list-item"
LINK = re.compile(r'href="(/annonces/[^"]*-r(\d+))"')
PRICE = re.compile(r'class="item-price[^"]*"[^>]*>\s*([\d.\s ]+?)\s*(?:&nbsp;|\s)*(?:€|&euro;)', re.I)
PLACE = re.compile(r'<span class="h1">\s*([^<]+?)\s*</span>')
TAG = re.compile(r"<li>\s*([^<]+?)\s*</li>")
DESC = re.compile(r'class="item-description"[^>]*>\s*(.*?)\s*</p>', re.S)
IMG = re.compile(r'<img[^>]+src="(https://cdn\.pap\.fr/[^"]+)"')


def page_url(url, n):
    return url if n == 1 else f"{url}-{n}"


def parse_html(html, max_photos, furnished_search=None):
    out, seen = [], set()
    for raw in html.split(SPLIT)[1:]:
        chunk = htmllib.unescape(raw)
        link = LINK.search(chunk)
        if not link or link.group(2) in seen:
            continue
        seen.add(link.group(2))
        price, place = PRICE.search(chunk), (PLACE.search(chunk) or [None, ""])[1].strip()
        tags = [t.replace(" ", " ").strip() for t in TAG.findall(chunk)]
        rooms = surface = None
        for t in tags:
            if m := re.match(r"(\d+)\s*pi[èe]ces?", t, re.I):
                rooms = int(m.group(1))
            elif m := re.match(r"([\d.,]+)\s*m", t):
                surface = float(m.group(1).replace(",", "."))
        postal = (re.search(r"\((\d{5})\)", place) or [None, None])[1]
        city = place.split("(")[0].strip()
        found = districts.parse(city)
        postal = postal or (found[1] if found else None)
        district = found[0] if found else (city.title() or None)
        desc = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", (DESC.search(chunk) or [None, ""])[1])).strip()
        text = f"{place} {' '.join(tags)} {desc}"
        furnished = False if re.search(r"non[ -]meubl", text, re.I) else (True if re.search(r"meubl", text, re.I) else furnished_search)
        out.append(Listing(
            source="pap", source_id=link.group(2), url="https://www.pap.fr" + link.group(1), title=f"{place} {' '.join(tags)}".strip(),
            rent_cc=float(re.sub(r"\D", "", price.group(1))) if price and re.sub(r"\D", "", price.group(1)) else None,
            surface_m2=surface, rooms=rooms, district=district, postal_code=postal, furnished=furnished, poster="particulier",
            description=desc, photos=list(dict.fromkeys(IMG.findall(chunk)))[:max_photos],
        ))
    return out


CHALLENGE = re.compile(r"just a moment|checking your browser|verify you are human|access denied", re.I)


class _Browser:
    """Scrapling's stealth browser with its Cloudflare solver: PAP shows a Cloudflare challenge page to plain requests and to GitHub's servers,
    and this passes it (tested from a GitHub runner on 2026-12-13). Opened on first use; the caller closes it."""

    def __init__(self):
        self.sess = None

    def get(self, url):
        if "pap" in SESSION_DEAD:
            raise Blocked("Cloudflare challenge not passed earlier in this run")
        if self.sess is None:
            from scrapling.fetchers import StealthySession

            self.sess = StealthySession(headless=False, solve_cloudflare=True, network_idle=True, timeout=90000)  # headed (needs a display: xvfb-run on a runner): headless=True is refused by Cloudflare's challenge, measured 2026-12-24
            self.sess.__enter__()
        page = self.sess.fetch(url)
        raw = getattr(page, "html_content", None)
        html = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw if raw is not None else page.body)
        if page.status in (404, 410):
            return ""
        if page.status in (403, 429, 503) or (CHALLENGE.search(html[:3000]) and SPLIT_MARK not in html):
            SESSION_DEAD.add("pap")  # a 3-attempt solve costs minutes: do not repeat it for every page (it ate a whole 25-minute check on 2026-12-24)
            raise Blocked(f"HTTP {page.status}")
        return html

    def close(self):
        if self.sess is not None:
            self.sess.__exit__(None, None, None)
            self.sess = None


def fetch(profile):
    opts = profile["sources"]["pap"]
    browser = _Browser() if opts.get("scrapling") else None

    def get(url):
        """The desk's Cloudflare relay first (PAP answers Cloudflare's own network at once, checked 2026-12-24), the stealth
        browser only when the relay refuses: from GitHub's servers the browser's challenge solve stopped working
        on 2026-12-21 and each failure cost minutes."""
        try:
            return relay.get(url)
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):
                return ""
            if browser is None:
                raise
        except Blocked:
            if browser is None:
                raise
        return browser.get(url)
    try:
        return _fetch(profile, opts, get)
    finally:
        if browser:
            browser.close()


def _fetch(profile, opts, get):
    pages = opts.get("deep_pages", 4) if profile.get("deep", False) else 1
    out, seen = [], set()
    for url in opts["urls"]:
        for n in range(1, pages + 1):
            try:
                items = parse_html(get(page_url(url, n)), profile["max_photos"], True if "meuble" in url else None)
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
    return out

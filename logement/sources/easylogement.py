"""EasyLogement (a French storefront of the Kvikbolig group): no bot protection at all, plain HTTP
works from anywhere, confirmed 2026-12-19. Each search page server-renders its cards with clear,
labeled markup (`property-item`/`property-price`, `<dd>` fields for surface/type/rooms) -- no loose
digit-scanning needed.

The catch: a search page shows only 18 cards and there is no working pagination -- `?page=2` and
other guesses return the identical 18 cards (confirmed 2026-12-19). The page's own FAQ copy claims
far more inventory ("3983 biens a louer a Lyon") but nothing accessible backs that number; treat this
source as a small, roughly-fixed top-up, not a deep one. No furnished/description detail is shown on
the search card itself, so `furnished` is always unknown from this source.
"""
import re
from urllib.parse import urlparse

from .. import relay
from ..errors import Blocked, DriftError, EmptyResult
from ..listing import Listing

CARD = re.compile(r'class="property-item')
HREF = re.compile(r'href="(/locations/[^"]+)"')
PRICE = re.compile(r'class="property-price[^>]*>.*?>([\d\s\u202f]+)\s*€', re.S)
TITLE = re.compile(r'<h2[^>]*>\s*([^<]+?)\s*<')
SURFACE = re.compile(r'<span class="icon-sm area-icon">.*?<dd[^>]*>\s*([\d.,]+)\s*m', re.S)
ROOMS = re.compile(r'<span class="icon-sm bedroom-icon">.*?<dd[^>]*>\s*(\d+)\s*<', re.S)
IMG = re.compile(r'<img[^>]+src="([^"]+)"')
CHALLENGE = ("geo.captcha-delivery.com", "just a moment", "checking your browser")
DISTRICT_HREF = re.compile(r"lyon-(\d{2})-", re.I)
DISTRICT_TITLE = re.compile(r"lyon\s+0?(\d{1,2})(?:e|er|ème)?\b", re.I)


def _district(href, title):
    m = DISTRICT_HREF.search(href) or DISTRICT_TITLE.search(title)
    return f"Lyon {int(m.group(1))}e" if m else None


def parse_html(page_html, max_photos):
    if any(s in page_html.lower() for s in CHALLENGE) and not CARD.search(page_html):
        raise Blocked("challenge page")
    idxs = [m.start() for m in CARD.finditer(page_html)] + [len(page_html)]
    if len(idxs) == 1:
        raise DriftError("no listing cards found")
    out = []
    for i in range(len(idxs) - 1):
        card = page_html[idxs[i]:idxs[i + 1]]
        href = HREF.search(card)
        price = PRICE.search(card)
        if not href or not price:
            continue
        digits = re.sub(r"\D", "", price.group(1))
        if not digits:
            continue
        title = TITLE.search(card)
        title_text = title.group(1).strip() if title else ""
        surface = SURFACE.search(card)
        rooms = ROOMS.search(card)
        source_id = href.group(1).rsplit("-", 1)[-1]
        out.append(Listing(
            source="easylogement", source_id=source_id, url="https://easylogement.fr" + href.group(1),
            title=title_text, rent_cc=float(digits),
            surface_m2=float(surface.group(1).replace(",", ".")) if surface else None,
            rooms=int(rooms.group(1)) if rooms else None,
            district=_district(href.group(1), title_text), poster="agence",
            photos=list(dict.fromkeys(IMG.findall(card)))[:max_photos],
        ))
    return out


def _get(url, use_relay=False):
    if use_relay:  # GitHub's servers are refused by this site, Cloudflare's are not: ask the desk to fetch it
        text, final = relay.get_final(url)
        if urlparse(final).path.rstrip("/") != urlparse(url).path.rstrip("/"):
            raise EmptyResult("no page for this city")
        return text
    from curl_cffi import requests

    r = requests.get(url, impersonate="chrome", timeout=25, headers={"Accept-Language": "fr-FR,fr;q=0.9"})
    if r.status_code in (403, 429, 503):
        raise Blocked(f"HTTP {r.status_code}")
    r.raise_for_status()
    if urlparse(str(r.url)).path.rstrip("/") != urlparse(url).path.rstrip("/"):  # a city it does not know is answered with the national page
        raise EmptyResult("no page for this city")
    return r.text


def fetch(profile):
    opts = profile["sources"]["easylogement"]
    out, seen = [], set()
    for n, url in enumerate(opts["urls"]):
        try:
            items = parse_html(_get(url, opts.get("relay", False)), profile["max_photos"])
        except Blocked:
            if n == 0 and not out:
                raise
            continue
        out += [l for l in items if l.source_id not in seen and not seen.add(l.source_id)]
    return out

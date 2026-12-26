"""Logic-Immo: each search page embeds its first 25 listings (newest first) as JSON in window["__UFRN_FETCHER__"].

DataDome-protected, same family as Leboncoin. The plain Chrome-TLS-fingerprint request that used to work on
its own (no cookie) stopped working at some point (confirmed 403 even from the owner's home IP on 2026-12-19)
-- _fetch_plain is kept only as a last, usually-futile try, same as leboncoin.py's shape. What works now is
the same cookie trick as Leboncoin: a real Chrome visit earns a cookie (no human interaction needed here,
confirmed -- unlike SeLoger, this one clears on a plain automated page load, and tolerates a later reload/
re-navigation in the same session without getting re-challenged), and that cookie replays over plain HTTP
(curl_cffi, either TLS profile tested clean) for every other URL in the list, no further browser needed.
"""
import json
import re
import time

from ..errors import Blocked, DriftError
from .. import districts
from ..listing import Listing

SLEEP = time.sleep
BASE = "https://www.logic-immo.com/recherche-immo/location/appartement/"
FETCHER = re.compile(r'__UFRN_FETCHER__"\]\s*=\s*JSON\.parse\((".*?")\)\s*;?\s*</script>', re.S)
CHALLENGE = ("geo.captcha-delivery.com",)


def _district(city):
    found = districts.parse(city)
    return found[0] if found else (city or None)


def parse_html(page_html, max_photos):
    if any(s in page_html.lower() for s in CHALLENGE):
        raise Blocked("DataDome challenge page")
    m = FETCHER.search(page_html)
    if not m:
        raise DriftError("no embedded listing data")
    try:
        serp = json.loads(json.loads(m.group(1)))["data"]["classified-serp-data"]
        cards = serp["classifiedsData"]
        order = serp["classifieds"]
    except (ValueError, KeyError, TypeError) as e:
        raise DriftError("listing data changed shape") from e
    out = []
    for ident in order:  # the main results only: the "suggested" ones come from other searches
        c = cards.get(ident)
        raw = (c or {}).get("rawData") or {}
        if not c or not raw.get("price") or not c.get("url"):
            continue
        loc = (c.get("location") or {}).get("address") or {}
        head = (c.get("mainDescription") or {}).get("headline") or ""
        desc = re.sub(r"\s+", " ", (c.get("mainDescription") or {}).get("description") or "").strip()
        text = f"{head} {desc}"
        prov = c.get("provider") or {}
        private = bool(prov.get("isPrivateOwner"))
        name = ((prov.get("intermediaryCard") or {}).get("title") or "").strip()
        out.append(Listing(
            source="logicimmo", source_id=str(ident), url=c["url"], title=head, rent_cc=float(raw["price"]),
            surface_m2=float((raw.get("surface") or {}).get("main") or 0) or None, rooms=int(raw["nbroom"]) if raw.get("nbroom") else None,
            district=_district(loc.get("city") or raw.get("providercity")), postal_code=str(loc.get("zipCode") or raw.get("providerzipcode") or "") or None,
            furnished=False if re.search(r"non[ -]meubl", text, re.I) else (True if re.search(r"meubl", text, re.I) else None),
            poster="particulier" if private else "agence", poster_name=None if private else (name[:60] or None),
            published_at=(c.get("metadata") or {}).get("creationDate"), description=desc[:600],
            photos=[i["url"] for i in ((c.get("gallery") or {}).get("images") or []) if i.get("url")][:max_photos],
        ))
    return out


def _urls(profile, opts):
    urls = [u if u.startswith("http") else BASE + u for u in opts["paths"]]
    if not profile.get("deep", False):
        urls = urls[: opts.get("light_count", 2)]  # the light poll reads the widest searches only: one page is ~1 MB
    return urls


def _get_plain(url):
    from curl_cffi import requests

    r = requests.get(url, impersonate="chrome", timeout=30, headers={"Accept-Language": "fr-FR,fr;q=0.9"})
    if r.status_code in (403, 429, 503):
        raise Blocked(f"HTTP {r.status_code}")
    r.raise_for_status()
    return r.text


def _get_with_cookie(url, cookie):
    from curl_cffi import requests

    r = requests.get(url, impersonate="safari_ios", timeout=30, headers={"Accept-Language": "fr-FR,fr;q=0.9", "cookie": cookie})
    if r.status_code in (403, 429, 503):
        raise Blocked(f"HTTP {r.status_code}")
    r.raise_for_status()
    return r.text


def _walk(get, urls, max_photos):
    out, seen = [], set()
    for n, url in enumerate(urls):
        try:
            items = parse_html(get(url), max_photos)
        except Blocked:
            if n == 0 and not out:
                raise
            break
        out += [l for l in items if l.source_id not in seen and not seen.add(l.source_id)]
        if n < len(urls) - 1:
            SLEEP(1.5)
    return out


def fetch_with_cached_cookie(cookie, profile):
    """Plain HTTP only, no browser. Raises Blocked on the first URL when the cookie no longer works, so the
    caller knows to get a fresh one (see fetch_fast)."""
    opts = profile["sources"]["logicimmo"]
    return _walk(lambda u: _get_with_cookie(u, cookie), _urls(profile, opts), profile["max_photos"])


def fetch_via_browser(profile, launch_chrome, save_cookie=None):
    """A real Chrome visit to the first URL earns a cookie that then replays over plain HTTP for the rest --
    no human interaction needed here (confirmed 2026-12-19: a command-line-launched, non-interactive page
    load clears it, unlike SeLoger). launch_chrome() returns a connected Playwright browser; its caller owns
    closing it."""
    opts = profile["sources"]["logicimmo"]
    urls = _urls(profile, opts)
    browser = launch_chrome()
    ctx = browser.contexts[0] if browser.contexts else browser.new_context()
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    resp = page.goto(urls[0], wait_until="networkidle", timeout=40000)
    html = page.content()
    if (resp is not None and resp.status in (403, 429, 503)) or any(m in html.lower() for m in CHALLENGE):
        raise Blocked("datadome challenge on page load")
    cookie = "; ".join(f"{c['name']}={c['value']}" for c in ctx.cookies("https://www.logic-immo.com"))
    if save_cookie:
        save_cookie(cookie)
    first = parse_html(html, profile["max_photos"])
    rest = _walk(lambda u: _get_with_cookie(u, cookie), urls[1:], profile["max_photos"])
    seen = {l.source_id for l in first}
    return first + [l for l in rest if l.source_id not in seen]


def fetch_fast(profile, launch_chrome, cookie_path):
    """PC entry point: try the cookie cached from the last real visit first (near-instant); only pay for a
    fresh Chrome visit when there is none yet or it stopped working."""
    try:
        cached = json.load(open(cookie_path, encoding="utf-8"))["cookie"]
        return fetch_with_cached_cookie(cached, profile)
    except (FileNotFoundError, KeyError, Blocked):
        return fetch_via_browser(profile, launch_chrome, save_cookie=lambda c: json.dump({"cookie": c}, open(cookie_path, "w", encoding="utf-8")))


def _fetch_plain(profile):
    """No cookie at all: kept as a last, usually-futile try (see module docstring) -- cheap, and if the
    site's config ever relaxes again this starts working for free."""
    opts = profile["sources"]["logicimmo"]
    return _walk(_get_plain, _urls(profile, opts), profile["max_photos"])


def fetch_with_browser(profile):
    """No cookie: a headed Scrapling browser with real Chrome loads the search pages itself (logement/headed.py: three fresh
    sessions per page; 13 of 24 sessions passed on runners 2026-12-27, and every runner got a good page within three tries).
    Each page is ~1 MB and costs up to a minute, so only the first `browser_count` searches of each city are read (the widest ones)."""
    from ..headed import HeadedSession

    opts = profile["sources"]["logicimmo"]
    urls = _urls(profile, opts)[: opts.get("browser_count", 2)]
    with HeadedSession() as browser:
        return _walk(browser.get, urls, profile["max_photos"])


def fetch(profile):
    """Cloud entry point: tries the cookie shared from the PC first; with none (or an expired one) the deep sweep, which has
    a display, loads the pages with a headed browser; light runs fall back to the plain, usually-blocked request."""
    import os

    cookie = os.environ.get("LOGICIMMO_COOKIE")
    if cookie:
        try:
            return fetch_with_cached_cookie(cookie, profile)
        except Blocked:
            pass
    if profile.get("deep", False):
        return fetch_with_browser(profile)
    return _fetch_plain(profile)

import json
import os
import time

from ..errors import Blocked, DriftError
from ..listing import Listing
from ..paging import collect

SLEEP = time.sleep
CHALLENGE = ("just a moment", "checking your browser", "geo.captcha-delivery.com")


def _attr(ad, key):
    a = ad.attributes.get(key)
    return a.value if a is not None else None


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def parse_ad(ad, max_photos):
    price = _num(ad.price)
    charges = _num(_attr(ad, "monthly_charges"))
    rent = price
    if price is not None and charges and _attr(ad, "charges_included") == "2":
        rent = price + charges
    rooms = _num(_attr(ad, "rooms"))
    owner = (ad.raw.get("owner") or {}).get("type")
    loc = ad.location
    return Listing(
        source="leboncoin", source_id=str(ad.id), url=ad.url, title=ad.subject or "",
        rent_cc=rent, charges=charges, surface_m2=_num(_attr(ad, "square")),
        rooms=int(rooms) if rooms is not None else None,
        district=f"{loc.city} {loc.zipcode}".strip() if loc else None,
        postal_code=loc.zipcode if loc else None,
        furnished={"1": True, "2": False}.get(_attr(ad, "furnished")),
        poster={"private": "particulier", "pro": "agence"}.get(owner),
        poster_name=(str((ad.raw.get("owner") or {}).get("name") or "").strip()[:60] or None) if owner == "pro" else None,
        published_at=str(ad.first_publication_date) if ad.first_publication_date else None,
        description=ad.body or "", photos=list(ad.images or [])[:max_photos],
    )


def fetch(profile):
    """Tries the cookie shared from the PC's last real-Chrome refresh first (the LBC_COOKIE secret, set only
    when the owner's own click on the desk button actually minted a fresh one — a human decides every time a
    credential reaches here, there is no schedule). A cookie earned on a residential IP was confirmed, 2026-12-
    18, to still be accepted when replayed from here. Falls back to the plain client when there is no shared
    cookie yet, or DataDome no longer accepts it (rarely works on its own, but harmless to still try)."""
    cookie = os.environ.get("LBC_COOKIE")
    if cookie:
        try:
            return fetch_with_cached_cookie(cookie, profile)
        except Blocked:
            pass  # the shared cookie is stale and nothing has refreshed it since: fall through to the plain client
    return _fetch_plain(profile)


def _fetch_plain(profile):
    import lbc
    from lbc.exceptions import DatadomeError, RequestError

    opts = profile["sources"]["leboncoin"]
    client = lbc.Client()
    loc = lbc.City(lat=opts["lat"], lng=opts["lng"], radius=opts["radius_m"], city=opts["city"])
    extra = {"real_estate_type": ["2"]}  # apartments only: parkings and caves share the category
    if profile["furnished"] == "required":
        extra["furnished"] = ["1"]
    limit = opts.get("limit", 35)

    def get_page(n):
        try:
            res = client.search(
                locations=[loc], page=n + 1, limit=limit, sort=lbc.Sort.NEWEST,
                category=lbc.Category.IMMOBILIER_LOCATIONS,
                price=[0, int(profile["max_rent_cc"] + profile["near_miss_margin"])],
                square=[int(profile["min_surface_m2"]), int(opts.get("max_square", 60))], **extra,
            )
        except DatadomeError as e:
            raise Blocked("datadome") from e
        except RequestError as e:
            if any(code in str(e) for code in ("403", "429")):
                raise Blocked(str(e)[:60]) from e
            raise
        return [parse_ad(ad, profile["max_photos"]) for ad in res.ads]

    pages = opts.get("deep_pages", 9) if profile.get("deep", False) else 1
    return collect(get_page, pages, limit, lambda l: l.source_id, sleep=lambda s: SLEEP(s), pause=1.5)


def _search_body(profile, opts, page):
    """The same filters as fetch()'s lbc.Client.search() call, as the raw POST body /finder/search takes
    (a radius search: the site's own URL-driven city filter has no radius and misses most real ads)."""
    enums = {"ad_type": ["offer"], "real_estate_type": ["2"]}
    if profile["furnished"] == "required":
        enums["furnished"] = ["1"]
    limit = opts.get("limit", 35)
    return {
        "filters": {
            "enums": enums, "category": {"id": "10"},
            "location": {"locations": [{"locationType": "area", "lat": opts["lat"], "lng": opts["lng"], "radius": opts["radius_m"], "city": opts["city"]}]},
            "ranges": {"square": {"min": int(profile["min_surface_m2"]), "max": int(opts.get("max_square", 60))},
                      "price": {"min": 0, "max": int(profile["max_rent_cc"] + profile["near_miss_margin"])}},
        },
        "sort_by": "time", "sort_order": "desc", "limit": limit, "limit_alu": 0,
        "offset": page * limit if page else 0,
    }


def _pages_wanted(profile, opts):
    return opts.get("deep_pages", 3) if profile.get("deep", False) else 1


def _page_results(poster, profile, opts, pages):
    """poster(body) -> (status, text). Pages the search, shared by the real-browser path and the cached-cookie
    path below: both ultimately call the same /finder/search, just by a different transport."""
    import lbc

    out, seen = [], set()
    for n in range(pages):
        status, text = poster(_search_body(profile, opts, n))
        if status in (403, 429):
            if n == 0 and not out:
                raise Blocked(f"HTTP {status}")
            break
        try:
            data = json.loads(text)
        except ValueError as e:
            raise DriftError("search response was not JSON") from e
        ads_raw = data.get("ads")
        if ads_raw is None:
            raise DriftError("search response has no 'ads' field")
        new = [l for l in (parse_ad(lbc.Ad._build(raw, client=None), profile["max_photos"]) for raw in ads_raw) if l.source_id not in seen]
        if not new:
            break
        seen.update(l.source_id for l in new)
        out += new
        if n < pages - 1:
            SLEEP(1)
    return out


def fetch_via_browser(profile, launch_chrome, save_cookie=None):
    """For a machine whose own IP is not datacenter-flagged: the plain API (fetch()) is refused by DataDome even
    from a clean residential IP, but a real, normally-launched Chrome clears its device check on page load. This
    then runs our own correctly-shaped search (fetch()'s URL-driven city filter has no radius and finds almost
    nothing real) as an in-page fetch, so it carries the cookie that page load just earned — no CORS issue,
    since it runs on leboncoin.fr itself, not our own origin. `launch_chrome()` returns a connected Playwright
    browser (its caller owns closing it). `save_cookie(cookie_header)`, if given, is handed the session cookie
    this page load just earned, so a later call can skip the browser entirely (see fetch_fast)."""
    opts = profile["sources"]["leboncoin"]
    pages = _pages_wanted(profile, opts)
    # launch_chrome's caller owns closing the browser, even if this raises: a failed fetch must not leak it.
    browser = launch_chrome()
    ctx = browser.contexts[0] if browser.contexts else browser.new_context()
    page = ctx.new_page()
    resp = page.goto(f"https://www.leboncoin.fr/recherche?category=10&locations={opts['city']}", wait_until="networkidle", timeout=40000)
    html = page.content()
    if (resp is not None and resp.status in (403, 429, 503)) or any(m in html.lower() for m in CHALLENGE):
        raise Blocked("datadome challenge on page load")
    if save_cookie:
        save_cookie("; ".join(f"{c['name']}={c['value']}" for c in ctx.cookies("https://www.leboncoin.fr")))

    def poster(body):
        result = page.evaluate(
            """async (body) => { const r = await fetch('https://api.leboncoin.fr/finder/search',
                 {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify(body), credentials: 'include'});
               return {status: r.status, text: await r.text()}; }""", body)
        return result["status"], result["text"]

    out = _page_results(poster, profile, opts, pages)
    page.close()
    return out


def fetch_with_cached_cookie(cookie, profile):
    """Plain HTTP, no browser at all: a real browser's session cookie, replayed with curl_cffi's `safari_ios` TLS
    profile, is accepted even though the plain API alone is refused (the `chrome` profile with the very same
    cookie was NOT accepted — tested 2026-12-18; matches what omkarcloud/leboncoin-scraper's research documents
    independently). Confirmed to hold for at least 6 calls over a minute without a fresh browser visit. Raises
    Blocked when the cookie no longer works, so the caller knows to get a fresh one (see fetch_fast)."""
    from curl_cffi import requests as cr

    opts = profile["sources"]["leboncoin"]

    def poster(body):
        r = cr.post("https://api.leboncoin.fr/finder/search", json=body, impersonate="safari_ios", timeout=25,
                    headers={"content-type": "application/json", "cookie": cookie, "accept": "application/json"})
        return r.status_code, r.text

    return _page_results(poster, profile, opts, _pages_wanted(profile, opts))


def fetch_fast(profile, launch_chrome, cookie_path):
    """Try the cookie cached from the last real-browser visit first (near-instant, no Chrome launch); only pay
    for launching Chrome when there is no cached cookie yet, or DataDome no longer accepts it — which also
    refreshes the cached cookie for next time."""
    cookie = None
    try:
        cookie = json.load(open(cookie_path, encoding="utf-8")).get("cookie")
    except (OSError, ValueError):
        pass
    if cookie:
        try:
            return fetch_with_cached_cookie(cookie, profile)
        except Blocked:
            pass  # the cached cookie no longer works: fall through to a fresh browser visit

    def save(c):
        json.dump({"cookie": c}, open(cookie_path, "w", encoding="utf-8"))

    return fetch_via_browser(profile, launch_chrome, save_cookie=save)

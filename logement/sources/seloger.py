"""SeLoger: DataDome-protected like Leboncoin, but a notch stricter -- a real Chrome visit driven by actual
human browsing clears it (confirmed 2026-12-19 with the owner's own PC), while a visit my own automation
drives through the SAME live browser afterward (a .reload(), a second .goto()) gets that session re-challenged
mid-visit. So the capture (fetch_via_browser) loads the page exactly ONCE, then only behaves like a person on
it -- curved mouse movement, wheel scrolling down and back up, pauses (humanize) -- and only after that reads
the cookie out, read-only. It never reloads or navigates again. If the page still shows the challenge (a
slider), the owner finishes it by hand in the open window: the capture just watches and waits for that.

Once earned, the cookie behaves exactly like Leboncoin's: reusable over plain HTTP (curl_cffi, either TLS
profile, both tested clean) across many requests, no further browser needed. Each search page embeds its
listings as JSON in window["__GSL_CORE_WEB_FETCHER__"] (same shape as Logic-Immo's __UFRN_FETCHER__), and
&page=N pages through the rest (2026-12-28, runner test: page=2 shares 0 listings with page 1; the old
?LISTING-LISTpg=N was a bug twice over -- after the existing "?" it gave an empty page, and with "&" it just returned page 1
again, so a deep sweep only ever saw 30 listings), and &priceMax=N keeps the search to the rents the desk can use.
"""
import json
import math
import random
import re
import time

from ..errors import Blocked, DriftError, HardBlocked, NotThisRun
from ..listing import Listing

SLEEP = time.sleep
FETCHER = re.compile(r'__GSL_CORE_WEB_FETCHER__"\]=window\["__UFRN_FETCHER__"\]=JSON\.parse\((".*?")\)\s*;?\s*</script>', re.S)
CHALLENGE = ("geo.captcha-delivery.com", "on s'assure qu'on s'adresse")


class NoCookie(Blocked):
    """No usable SeLoger cookie is shared yet: the owner needs to browse it once from the PC button."""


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
    for ident in order:
        c = cards.get(ident)
        raw = (c or {}).get("rawData") or {}
        if not c or not raw.get("price") or not c.get("url"):
            continue
        head = (c.get("hardFacts") or {}).get("title") or ""
        desc = re.sub(r"\s+", " ", (c.get("mainDescription") or {}).get("description") or "").strip()
        text = f"{head} {desc}"
        facts = {f["type"]: f.get("splitValue") for f in (c.get("hardFacts") or {}).get("facts") or []}
        surface = raw.get("surface")
        if isinstance(surface, dict):  # 2026-12-19: {"main": 111, "plot": null}; older pages had a bare number
            surface = surface.get("main")
        prov = c.get("provider") or {}
        private = bool(prov.get("isPrivateOwner") is True) if "isPrivateOwner" in prov else False
        name = ((prov.get("intermediaryCard") or {}).get("title") or "").strip()
        out.append(Listing(
            source="seloger", source_id=str(ident), url=c["url"], title=head, rent_cc=float(raw["price"]),
            surface_m2=float(surface) if surface else None,
            rooms=int(facts["numberOfRooms"]) if facts.get("numberOfRooms") else None,
            district=raw.get("providercity"), postal_code=str(raw.get("providerzipcode") or "") or None,
            furnished=False if re.search(r"non[ -]meubl", text, re.I) else (True if re.search(r"meubl", text, re.I) else None),
            poster="particulier" if private else "agence", poster_name=None if private else (name[:60] or None),
            published_at=(c.get("metadata") or {}).get("creationDate"), description=desc[:600],
            photos=[i["url"] for i in ((c.get("gallery") or {}).get("images") or []) if i.get("url")][:max_photos],
        ))
    return out


def read_identity(page):
    """What the browser that earned the cookie looks like on the wire. DataDome ties the cookie to it: replayed with
    a generic Chrome identity a fresh cookie died on its 2nd request, replayed with this one it lived 16+ min and
    11 requests (measured 2026-12-19). None when the page cannot say (then the generic identity is used)."""
    try:
        raw = page.evaluate("() => ({ua: navigator.userAgent, langs: navigator.languages, brands: (navigator.userAgentData && navigator.userAgentData.brands) || []})")
    except Exception:
        return None
    if not isinstance(raw, dict) or not raw.get("ua"):
        return None
    return {"user_agent": raw["ua"], "languages": list(raw.get("langs") or []),
            "sec_ch_ua": ", ".join(f'"{b["brand"]}";v="{b["version"]}"' for b in raw.get("brands") or [])}


def _impersonate_for(user_agent):
    """The newest TLS fingerprint curl_cffi has that is not newer than the browser's own version (else its newest)."""
    from curl_cffi.requests import BrowserType

    have = sorted(int(b.value[6:]) for b in BrowserType if re.fullmatch(r"chrome\d+", b.value))
    m = re.search(r"Chrome/(\d+)", user_agent or "")
    major = int(m.group(1)) if m else None
    pick = max([v for v in have if major is None or v <= major] or have[-1:])
    return f"chrome{pick}"


def _headers(cookie, identity):
    if not identity:
        return "chrome", {"Accept-Language": "fr-FR,fr;q=0.9", "cookie": cookie}
    langs = identity.get("languages") or ["fr-FR", "fr"]
    accept_language = ",".join(l if k == 0 else f"{l};q={max(0.1, 1 - 0.1 * k):.1f}" for k, l in enumerate(langs))
    headers = {
        "User-Agent": identity["user_agent"], "Upgrade-Insecure-Requests": "1", "Accept-Language": accept_language, "cookie": cookie,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,image/apng,*/*;q=0.8,application/signed-exchange;v=b3;q=0.7",
        "Sec-Fetch-Site": "none", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-User": "?1", "Sec-Fetch-Dest": "document",
    }
    if identity.get("sec_ch_ua"):
        headers.update({"sec-ch-ua": identity["sec_ch_ua"], "sec-ch-ua-mobile": "?0", "sec-ch-ua-platform": '"Windows"'})
    return _impersonate_for(identity["user_agent"]), headers


def _get(url, cookie, identity=None):
    from curl_cffi import requests

    impersonate, headers = _headers(cookie, identity)
    r = requests.get(url, impersonate=impersonate, timeout=30, headers=headers)
    if r.status_code in (403, 429, 503):
        raise Blocked(f"HTTP {r.status_code}")
    r.raise_for_status()
    return r.text


def _describe(page_html):
    """What an unexpectedly empty page looked like, with nothing sensitive in it (these logs are public)."""
    title = re.search(r"<title[^>]*>(.*?)</title>", page_html, re.S | re.I)
    m = FETCHER.search(page_html)
    cards = None
    if m:
        try:
            cards = len(json.loads(json.loads(m.group(1)))["data"]["classified-serp-data"]["classifieds"])
        except (ValueError, KeyError, TypeError):
            cards = "unreadable"
    return f"{len(page_html)} bytes, title={(title.group(1).strip()[:80] if title else None)!r}, embedded cards={cards}"


def fetch_with_cached_cookie(cookie, profile, identity=None):
    """Plain HTTP only, no browser. Raises Blocked when the cookie is stale -- the caller then knows to
    fall back (cloud: give up for this run; PC: re-earn it by asking for a fresh human visit)."""
    opts = profile["sources"]["seloger"]
    urls = opts["urls"]
    pages = opts.get("deep_pages", 3) if profile.get("deep", False) else opts.get("light_pages", 1)
    out, seen = [], set()
    for base in urls:
        for page_num in range(1, pages + 1):
            html = _get(page_url(base, page_num, profile), cookie, identity)
            items = parse_html(html, profile["max_photos"])
            if not items:
                if page_num == 1:  # a first page with no listings is not "the end of the results": say what came back
                    raise DriftError(f"empty first page: {_describe(html)}")
                break
            out += [l for l in items if l.source_id not in seen and not seen.add(l.source_id)]
            if page_num < pages:
                SLEEP(1.5)
    return out


def _bezier(p0, p1, p2, t):
    u = 1 - t
    return (u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0], u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1])


def _move(page, start, end, rng, sleep):
    """One mouse stroke along a curved path (a quadratic bezier with a random bend), eased so it speeds up
    then slows near the target, with a pixel or two of tremor: a straight, constant-speed line is the tell."""
    dist = math.hypot(end[0] - start[0], end[1] - start[1])
    bend = (rng.uniform(-0.25, 0.25) * dist, rng.uniform(-0.25, 0.25) * dist)
    ctrl = ((start[0] + end[0]) / 2 + bend[0], (start[1] + end[1]) / 2 + bend[1])
    n = max(12, min(45, int(dist / 18)))
    for i in range(1, n + 1):
        t = i / n
        t = t * t * (3 - 2 * t)  # smoothstep easing
        x, y = _bezier(start, ctrl, end, t)
        page.mouse.move(x + rng.uniform(-1, 1), y + rng.uniform(-1, 1))
        sleep(rng.uniform(0.008, 0.022))
    return end


def humanize(page, rng=None, sleep=time.sleep, rounds=4):
    """Behave like a person reading a results page: wander the cursor, scroll down in uneven wheel ticks with
    reading pauses, drift the cursor between ticks, scroll part-way back up, down again, then settle near the
    top. About 8-14 seconds. Input events only (mouse + wheel): nothing here navigates or reloads."""
    rng = rng or random.Random()
    try:
        w, h = page.evaluate("[window.innerWidth, window.innerHeight]")
    except Exception:
        w, h = 1280, 800
    pos = (rng.uniform(0.2, 0.8) * w, rng.uniform(0.2, 0.6) * h)
    page.mouse.move(*pos)
    sleep(rng.uniform(0.4, 0.9))
    for _ in range(2):  # look around before touching the page
        pos = _move(page, pos, (rng.uniform(0.1, 0.9) * w, rng.uniform(0.15, 0.85) * h), rng, sleep)
        sleep(rng.uniform(0.2, 0.7))
    plan = [1] * rng.randint(3, 5) + [-1] * rng.randint(1, 2) + [1] * rng.randint(2, 3) + [-1] * 2  # down, a little up, down, back up
    for direction in plan[: max(4, rounds * 3)]:
        page.mouse.wheel(0, direction * rng.uniform(140, 420))
        sleep(rng.uniform(0.35, 1.2))
        if rng.random() < 0.6:
            pos = _move(page, pos, (min(max(pos[0] + rng.uniform(-160, 160), 20), w - 20), min(max(pos[1] + rng.uniform(-120, 120), 20), h - 20)), rng, sleep)


HARD_BLOCK = ("accès temporairement restreint", "acces temporairement restreint", "temporarily restricted")


def _hard_blocked(page):
    """SeLoger's 'Accès temporairement restreint' page (seen 2026-12-19 after a day of testing): no slider, nothing to solve."""
    try:
        texts = [page.content()] + [f.content() for f in getattr(page, "frames", []) if "captcha-delivery" in f.url]
    except Exception:
        return False
    return any(m in t.lower() for t in texts for m in HARD_BLOCK)


def _challenged(page):
    try:
        html = page.content().lower()
    except Exception:
        return True  # mid-redirect: not usable yet
    return any(s in html for s in CHALLENGE)


def _default_solver(page):
    from . import seloger_slider  # PC only: needs Pillow + numpy, never imported by the cloud run

    return seloger_slider.solve(page)


def fetch_via_browser(profile, launch_chrome, save_cookie=None, wait_s=90, sleep=time.sleep, humanize_fn=None, solve_fn=None):
    """Opens SeLoger in a real Chrome ONCE, humanizes (see humanize), and only then lifts the cookie. If the
    challenge page is still showing, the slider solver (seloger_slider) gets two goes at it; if that fails the
    page is only watched for up to wait_s seconds (so the owner can still finish the slider by hand) and never
    reloaded. Raises Blocked if it never clears.
    launch_chrome() returns a connected Playwright browser; its caller owns closing it."""
    humanize_fn = humanize_fn or humanize
    browser = launch_chrome()
    ctx = browser.contexts[0] if browser.contexts else browser.new_context()
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    urls = profile["sources"]["seloger"].get("urls") or []
    if "seloger.com" not in (page.url or ""):
        page.goto(urls[0] if urls else "https://www.seloger.com/", wait_until="domcontentloaded", timeout=40000)
    else:  # the launcher opened it like a person typing the address: never navigate a second time
        wait = getattr(page, "wait_for_load_state", None)
        if wait:
            try:
                wait("domcontentloaded", timeout=40000)
            except Exception:
                pass
    sleep(2)  # let DataDome's own device check run before any input
    humanize_fn(page)
    waited, solves = 0, 0
    solve_fn = solve_fn or _default_solver
    while _challenged(page):
        if _hard_blocked(page):
            raise HardBlocked("SeLoger says access is temporarily restricted from this connection")
        if waited >= wait_s:
            raise Blocked("DataDome challenge still showing after humanizing, solving and waiting")
        if solves < 2:  # a solver that fails records what it saw and returns False; it never raises
            solves += 1
            try:
                solve_fn(page)
            except Exception:
                pass
            continue
        sleep(3)  # solver gave up: no synthetic input from here, the owner may be dragging the slider and ours would fight their cursor
        waited += 3
    cookie = "; ".join(f"{c['name']}={c['value']}" for c in ctx.cookies("https://www.seloger.com"))
    if not cookie:
        raise Blocked("no SeLoger cookie in this browser session")
    identity = read_identity(page)
    if save_cookie:
        save_cookie(cookie, identity)
    return fetch_with_cached_cookie(cookie, profile, identity)


def fetch_fast(profile, launch_chrome, cookie_path):
    """PC entry point: try the cookie cached from the owner's last real visit first (near-instant); only
    ask for a fresh browser read when there is none yet or it stopped working."""
    try:
        saved = json.load(open(cookie_path, encoding="utf-8"))
        return fetch_with_cached_cookie(saved["cookie"], profile, saved.get("identity"))
    except (FileNotFoundError, KeyError, Blocked):
        return fetch_via_browser(profile, launch_chrome, save_cookie=lambda c, ident=None: json.dump({"cookie": c, "identity": ident}, open(cookie_path, "w", encoding="utf-8")))


def fetch_with_browser(profile):
    """No cookie at all: a headed Scrapling browser loads the search pages itself (logement/headed.py: three fresh
    sessions per page, real Chrome; 21 of 24 sessions passed on runners 2026-12-27). Needs a display, so only the deep
    sweep uses it."""
    from ..headed import HeadedSession

    opts = profile["sources"]["seloger"]
    pages = opts.get("deep_pages", 3) if profile.get("deep", False) else opts.get("light_pages", 1)
    out, seen = [], set()
    with HeadedSession() as browser:
        for base in opts["urls"]:
            for page_num in range(1, pages + 1):
                html = browser.get(page_url(base, page_num, profile))
                items = parse_html(html, profile["max_photos"])
                if not items:
                    if page_num == 1:
                        raise DriftError(f"empty first page: {_describe(html)}")
                    break
                out += [l for l in items if l.source_id not in seen and not seen.add(l.source_id)]
                if page_num < pages:
                    SLEEP(2.5)
    return out


def page_url(base, number, profile):
    """One search page: the price ceiling (the desk's collect cap, so a raised budget still finds listings) and &page=N."""
    cap = int((profile.get("collect") or {}).get("max_rent_cc") or profile.get("max_rent_cc") or 0)
    url = base
    if cap and "priceMax=" not in url:
        url += f"&priceMax={cap}"
    return url if number == 1 else f"{url}&page={number}"


def _shared_cookie():
    """(cookie, identity) from the SELOGER_COOKIE secret; NoCookie when there is none or it is unreadable."""
    import os

    raw = (os.environ.get("SELOGER_COOKIE") or "").strip()
    if not raw:
        raise NoCookie("no cookie shared from the PC yet")
    if raw.startswith("{"):  # the PC shares {"cookie": ..., "identity": ...}; a bare cookie string (older share) still works
        try:
            bundle = json.loads(raw)
            return bundle["cookie"], bundle.get("identity")
        except (ValueError, KeyError, TypeError):
            raise NoCookie("the shared SeLoger secret is not readable")
    return raw, None


def fetch(profile):
    """Cloud entry point. The cookie shared from the PC goes first (plain HTTP, instant). When it is missing or has
    expired, the deep sweep (which has a display for a browser) loads the pages with Scrapling instead; the light
    10-minute runs just report blocked, as before."""
    try:
        cookie, identity = _shared_cookie()
        return fetch_with_cached_cookie(cookie, profile, identity)
    except Blocked:
        if not profile.get("deep", False):
            raise NotThisRun("no working shared cookie; the hourly deep sweep loads SeLoger with a browser")
    return fetch_with_browser(profile)

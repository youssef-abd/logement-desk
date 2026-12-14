"""Studapart: the search page loads its listings from search-api.studapart.com/property, a JSON POST that needs no cookie or token
(checked 2026-12-14, also from a GitHub runner). This adapter sends that same request itself: the page's own query, stored per kind of
search in studapart_bodies.json, with the city's tags and the time windows filled in. A real headless Chrome that reads the page's answer
is the fallback when the request fails (it needs Chrome installed, so on the cloud runner a failure is just reported)."""
import json
import os
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

from ..errors import Blocked, DriftError
from ..listing import Listing

BASE = "https://www.studapart.com"
MEDIA = "https://media.studapart.com"
API = "https://search-api.studapart.com/property"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36"  # the default Python agent gets a 403
SEARCH_URL = re.compile(r"/fr/location-(studio|appartement)-([a-z0-9-]+?)/?$")
SLEEP = time.sleep
# Cities the site tags by postcode instead of by name (read off the page's own request); every other city is the single tag search-<slug>.
POSTCODE_CITIES = {"lyon": [f"690{n:02d}" for n in range(10)], "marseille": [f"130{n:02d}" for n in range(17)],
                   "paris": [f"750{n:02d}" for n in range(21)] + ["75116"]}


def _photos(media, max_photos):
    if isinstance(media, str):
        try:
            media = json.loads(media)
        except ValueError:
            return []
    out = []
    for m in media or []:
        url = None
        try:
            urls = json.loads(m.get("final_url") or "{}")
            url = next((u for k, u in urls.items() if k.endswith("_large")), None) or next(iter(urls.values()), None)
        except (ValueError, AttributeError):
            pass
        if not url and m.get("filesystem") and m.get("key"):
            url = f"{MEDIA}/{m['filesystem']}_large/{m['key']}"
        if url and url not in out:
            out.append(url)
        if len(out) >= max_photos:
            break
    return out


def parse_item(it, max_photos):
    path = (it.get("canonicalUrls") or {}).get("fr")
    ident, rent = it.get("distinctId"), it.get("rentWithExpensesAmount")
    if not (path and ident and rent):
        return None
    residence = it.get("ad_type") == "residence"
    address = str(it.get("full_address") or it.get("address") or "")
    postal = str(it.get("zipcode") or "") or (re.search(r"\b(\d{5})\b", address) or [None, ""])[1] or None
    city = str(it.get("city") or "").strip()
    district = f"Lyon {postal[4]}{'er' if postal[4] == '1' else 'e'}" if postal and postal.startswith("6900") and city.lower() == "lyon" else (city or None)
    agency = residence or it.get("lessorType") == "agency"
    created = it.get("createdAt")
    return Listing(
        source="studapart", source_id=str(ident), url=BASE + path, title=str(it.get("title") or it.get("residenceName") or "").strip(),
        rent_cc=float(rent), surface_m2=float(it["propertySurface"]) if it.get("propertySurface") else None,
        rooms=int(it["roomsCount"]) if it.get("roomsCount") else None, district=district, postal_code=postal,
        furnished=it.get("isFurnished") if isinstance(it.get("isFurnished"), bool) else None,
        poster="agence" if agency else "particulier",
        poster_name=(str(it.get("residenceName") or it.get("ownerName") or "") or None) if agency else None,
        published_at=datetime.fromtimestamp(created, timezone.utc).isoformat(timespec="seconds") if created and not residence else None,
        description=re.sub(r"\s+", " ", str(it.get("description") or "")).strip()[:600], photos=_photos(it.get("media"), max_photos),
        tags=["residence"] if residence else [],
    )


def parse_response(data, max_photos):
    out = []
    for it in (data or {}).get("results") or []:
        l = parse_item(it, max_photos)
        if l:
            out.append(l)
    return out


def _bodies():
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "studapart_bodies.json"), encoding="utf-8") as f:
        return json.load(f)


def _city_tags(slug):
    return [f"search-{c}" for c in POSTCODE_CITIES.get(slug, [slug])]


def _stamp(o, now):
    """Refresh the page query's time windows: availability from today (UTC midnight) for 60 days, 'now' as the scoring origin, boosts from the last 7 days."""
    today = now - now % 86400
    if isinstance(o, dict):
        for k, v in o.items():
            if k in ("availabilities.start", "availabilities.end") and isinstance(v, dict):
                if "gte" in v:
                    v["gte"] = today
                if "lte" in v:
                    v["lte"] = today + 60 * 86400
                if isinstance(v.get("origin"), int):  # the scoring decay under the same key
                    v["origin"] = now
            elif k == "boost" and isinstance(v, dict) and "gte" in v:
                v["gte"] = now - 7 * 86400
            elif k == "origin" and isinstance(v, int):
                o[k] = now
            else:
                _stamp(v, now)
    elif isinstance(o, list):
        for x in o:
            _stamp(x, now)


def _retag(o, tags):
    if isinstance(o, dict):
        for k, v in o.items():
            if k == "terms" and isinstance(v, dict) and any(str(t).startswith("search-") for t in v.get("tags", [])):
                v["tags"] = list(tags)
            else:
                _retag(v, tags)
    elif isinstance(o, list):
        for x in o:
            _retag(x, tags)


def build_body(kind, slug, page, now=None):
    body = json.loads(json.dumps(_bodies()["studio" if kind == "studio" else "apartment"]))
    _retag(body["data"], _city_tags(slug))
    _stamp(body["data"], int(now if now is not None else time.time()))
    body["filters"]["page"] = page
    return body


def _post(body):
    req = urllib.request.Request(API, data=json.dumps(body).encode(), method="POST", headers={
        "content-type": "application/json", "accept": "application/json", "user-agent": UA, "referer": BASE + "/"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        if e.code in (403, 429, 503):
            raise Blocked(f"HTTP {e.code}") from e
        raise


def _api_answers(kind, slug, pages):
    """The answers (one per result page) the site's own search request returns for the city, up to `pages` pages."""
    answers = []
    for page in range(1, pages + 1):
        a = _post(build_body(kind, slug, page))
        if not isinstance(a, dict) or not isinstance(a.get("results"), list):
            raise DriftError("the search API answered without a results list")
        answers.append(a)
        if a.get("isLastPage", True) or not a["results"]:
            break
        SLEEP(1)
    return answers


def _load(url, scrolls, launch):
    from playwright.sync_api import sync_playwright

    answers = []
    with sync_playwright() as p:
        browser = p.chromium.launch(**launch)
        try:
            page = browser.new_page(locale="fr-FR")

            def on_response(r):
                if r.request.method == "POST" and r.url.endswith("/property"):
                    try:
                        answers.append(r.json())
                    except Exception:
                        pass

            page.on("response", on_response)
            resp = page.goto(url, wait_until="networkidle", timeout=60000)
            if resp is not None and resp.status in (403, 429, 503):
                raise Blocked(f"HTTP {resp.status}")
            for _ in range(scrolls):
                if not answers or answers[-1].get("isLastPage", True):
                    break
                page.mouse.wheel(0, 4000)
                page.wait_for_timeout(1500)
        finally:
            browser.close()
    return answers


def _answers(url, pages, launch):
    m = SEARCH_URL.search(url)
    if not m:
        return _load(url, pages, launch)
    try:
        return _api_answers(m.group(1), m.group(2), pages)
    except (Blocked, DriftError, OSError, ValueError) as e:
        try:
            return _load(url, pages, launch)
        except Exception:
            raise e  # the browser cannot help here (not installed, or blocked too): report the API's own failure


def fetch(profile):
    opts = profile["sources"]["studapart"]
    out, seen = [], set()
    for n, url in enumerate(opts["urls"]):
        answers = _answers(url, opts.get("scrolls", 4), opts.get("launch", {}))
        if not answers:
            if n == 0 and not out:
                raise DriftError("the page made no listing request")  # the site changed: a parser problem, not an empty market
            continue
        for a in answers:
            for l in parse_response(a, profile["max_photos"]):
                if l.source_id not in seen:
                    seen.add(l.source_id)
                    out.append(l)
    return out

import json
import re
import time

from .. import districts
from ..errors import Blocked
from ..listing import Listing

LD = re.compile(r'<script[^>]*application/ld\+json[^>]*>(.*?)</script>', re.S | re.I)
ROOMS = re.compile(r'(\d+)\s*pi[eè]ces?', re.I)
SLEEP = time.sleep
DETAIL_CAP = 20  # per deep run: each listing's own page is a separate request, for its postal code and full photo set


def _walk(o):
    if isinstance(o, dict):
        if o.get("@type") == "RealEstateListing":
            yield o
        for v in o.values():
            yield from _walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v)


def parse_html(html, max_photos):
    out, seen = [], set()
    for m in LD.finditer(html):
        try:
            data = json.loads(m.group(1))
        except ValueError:
            continue
        for o in _walk(data):
            url = o.get("url") or ""
            sid = url.rstrip("/").rsplit("/", 1)[-1]
            if not sid or sid in seen:
                continue
            seen.add(sid)
            about, offers = o.get("about") or {}, o.get("offers") or {}
            name, avail, img = o.get("name") or "", offers.get("availabilityStarts"), o.get("image")
            rooms = ROOMS.search(name)
            out.append(Listing(
                source="lacartedescolocs", source_id=sid, url=url, title=name, kind="coloc",
                rent_cc=offers.get("price"), surface_m2=(about.get("floorSize") or {}).get("value"),
                rooms=int(rooms.group(1)) if rooms else None,
                district=(about.get("address") or {}).get("addressLocality"),
                description=f"{name}. Disponible dès {avail}" if avail else name,
                photos=[img][:max_photos] if img else [],
            ))
    return out


def _detail(url):
    """The listing's own RealEstateListing JSON-LD: its postal code, room count and full photo list,
    none of which the shared index page gives (that one only has the city and a single photo)."""
    from curl_cffi import requests

    r = requests.get(url, impersonate="chrome", timeout=30, headers={"Accept-Language": "fr-FR,fr;q=0.9"})
    if r.status_code in (403, 429, 503):
        raise Blocked(f"HTTP {r.status_code}")
    r.raise_for_status()
    for m in LD.finditer(r.text):
        try:
            d = json.loads(m.group(1))
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("@type") == "RealEstateListing" and d.get("about"):
            return d
    return None


def _enrich(listing, max_photos):
    try:
        d = _detail(listing.url)
    except Blocked:
        return
    if not d:
        return
    about = d.get("about") or {}
    address = about.get("address") or {}
    postal = address.get("postalCode")
    if postal:
        listing.postal_code = str(postal)
        listing.district = districts.from_postal(postal, address.get("addressLocality")) or listing.district
    if about.get("numberOfRooms"):
        listing.rooms = int(about["numberOfRooms"])
    images = [i for i in (d.get("image") or []) if isinstance(i, str)]
    if images:
        listing.photos = images[:max_photos]


def fetch(profile):
    from curl_cffi import requests

    url = profile["sources"]["lacartedescolocs"]["url"]
    r = requests.get(url, impersonate="chrome", timeout=30, headers={"Accept-Language": "fr-FR,fr;q=0.9"})
    if r.status_code in (403, 429, 503):
        raise Blocked(f"HTTP {r.status_code}")
    r.raise_for_status()
    listings = parse_html(r.text, profile["max_photos"])
    if profile.get("deep"):  # the quartier and the full photo set cost one extra request per listing: deep sweep only
        for l in listings[:DETAIL_CAP]:
            _enrich(l, profile["max_photos"])
            SLEEP(1.5)
    return listings

"""Leboncoin cloud routes probe: (1) the desk's Cloudflare relay, (2) Scrapling's stealth browser. Writes nothing."""
import json
import os
import re
import sys
import urllib.parse

from logement import relay

URL = ("https://www.leboncoin.fr/recherche?category=10&locations=Lyon_69000__45.764_4.8357_5000"
       "&price=min-700&square=9-60&real_estate_type=2&sort=time&order=desc")
NEXT = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)


def count(html):
    m = NEXT.search(html or "")
    if not m:
        return None
    try:
        d = json.loads(m.group(1))
    except ValueError:
        return "badjson"
    ads = (((d.get("props") or {}).get("pageProps") or {}).get("searchData") or {}).get("ads") or []
    return len(ads)


def show(name, html, status=""):
    print(f"[{name}] status={status} len={len(html or '')} ads={count(html)} head={(html or '')[:100]!r}", flush=True)


def via_relay():
    try:
        show("relay", relay.get(URL), 200)
    except Exception as e:  # noqa: BLE001
        print(f"[relay] FAIL {type(e).__name__}: {e}", flush=True)


def via_scrapling():
    try:
        from scrapling.fetchers import StealthySession
        with StealthySession(headless=True, solve_cloudflare=True, network_idle=True, timeout=90000) as s:
            page = s.fetch(URL)
            raw = getattr(page, "html_content", None)
            html = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw if raw is not None else page.body)
            show("scrapling", html, page.status)
    except Exception as e:  # noqa: BLE001
        print(f"[scrapling] FAIL {type(e).__name__}: {str(e)[:200]}", flush=True)


for r in sys.argv[1:] or ["relay", "scrapling"]:
    {"relay": via_relay, "scrapling": via_scrapling}[r]()

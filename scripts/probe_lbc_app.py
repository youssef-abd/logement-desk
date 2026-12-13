"""One-off, single request: does Leboncoin's own mobile-app API surface (different TLS profile, the app's public
api_key, no web headers) answer where the web-style request is Datadome-blocked? Source: a read of
omkarcloud/leboncoin-scraper's fetch.py (api_key and headers are public, sent by Leboncoin's own apps/pages)."""
import json
import uuid

from curl_cffi import requests as cr

API_KEY = "ba0c2dad52b3ec"  # the public api_key header Leboncoin's own pages and app send
UA = f"LBC;iOS;18.5;iPhone;phone;{str(uuid.uuid4()).upper()};wifi;101.45.0"
BODY = {"filters": {"enums": {"ad_type": ["offer"]}, "keywords": {"text": "appartement lyon"}}, "limit": 35}

r = cr.post(
    "https://api.leboncoin.fr/finder/search",
    headers={"accept": "application/json", "content-type": "application/json", "user-agent": UA, "api_key": API_KEY},
    json=BODY, impersonate="safari_ios", timeout=25,
)
print("status:", r.status_code, "| bytes:", len(r.content))
try:
    d = r.json()
    ads = d.get("ads", [])
    print("ads returned:", len(ads))
    for a in ads[:3]:
        print(" ", a.get("subject"), "-", (a.get("price") or [None])[0] if isinstance(a.get("price"), list) else a.get("price"))
except Exception as e:
    print("not JSON / parse failed:", type(e).__name__, r.text[:300])

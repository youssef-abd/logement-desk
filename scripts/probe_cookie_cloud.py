"""One-off: does a DataDome cookie earned on the home IP still get accepted when replayed from a GitHub runner's
IP? Status and ad count only; the cookie itself is never printed."""
from curl_cffi import requests as cr
import os

COOKIE = os.environ["TEST_LBC_COOKIE"]
BODY = {"filters": {"enums": {"ad_type": ["offer"], "real_estate_type": ["2"], "furnished": ["1"]},
                   "category": {"id": "10"},
                   "location": {"locations": [{"locationType": "area", "lat": 45.764, "lng": 4.8357, "radius": 9000, "city": "Lyon"}]},
                   "ranges": {"square": {"min": 9, "max": 60}, "price": {"min": 0, "max": 800}}},
       "sort_by": "time", "sort_order": "desc", "limit": 35}

for label, impersonate in (("safari_ios", "safari_ios"), ("chrome", "chrome")):
    r = cr.post("https://api.leboncoin.fr/finder/search", json=BODY, impersonate=impersonate, timeout=25,
               headers={"content-type": "application/json", "cookie": COOKIE, "accept": "application/json"})
    print(f"{label}: status={r.status_code} len={len(r.text)}")
    if r.status_code == 200:
        import json
        print("  ads:", len(r.json().get("ads", [])))

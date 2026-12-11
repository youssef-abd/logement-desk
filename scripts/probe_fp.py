"""One-off: from a GitHub runner, does changing the browser fingerprint or adding realistic headers change what the blocked sites answer? Status codes only."""
import time

import lbc
from curl_cffi import requests as cr

FPS = ("chrome", "safari", "firefox", "edge", "chrome_android", "safari_ios")
SITES = {
    "logicimmo": ("https://www.logic-immo.com/recherche-immo/location/appartement/piece-1/lyon-69000/lyon-2eme-arrondissement-69002/ad09fr18", "https://www.logic-immo.com/"),
    "pap": ("https://www.pap.fr/annonce/location-appartement-meuble-lyon-69-g43590", "https://www.pap.fr/"),
    "seloger": ("https://www.seloger.com/immobilier/locations/immo-lyon-69/", "https://www.seloger.com/"),
}
for name, (url, home) in SITES.items():
    for fp in FPS:
        for variant, headers in (("plain", {"Accept-Language": "fr-FR,fr;q=0.9"}), ("referer", {"Accept-Language": "fr-FR,fr;q=0.9", "Referer": home, "Accept": "text/html,application/xhtml+xml"})):
            try:
                r = cr.get(url, impersonate=fp, timeout=30, headers=headers)
                print("SITE", name, fp, variant, r.status_code, len(r.text))
            except Exception as e:
                print("SITE", name, fp, variant, "ERR", type(e).__name__)
            time.sleep(2)

loc = lbc.City(lat=45.764, lng=4.8357, radius=8000, city="Lyon")
for fp in (None,) + FPS:
    for attempt in (1, 2):
        try:
            res = lbc.Client(impersonate=fp, max_retries=1).search(locations=[loc], page=1, limit=35, sort=lbc.Sort.NEWEST, category=lbc.Category.IMMOBILIER_LOCATIONS, price=[0, 700])
            print("LBC", fp, attempt, "OK", len(res.ads))
        except Exception as e:
            print("LBC", fp, attempt, "FAIL", type(e).__name__)
        time.sleep(3)

"""One-off, France-filtered: do Proxifly's live French-geolocated free proxies change Leboncoin's verdict from a
GitHub runner? One request per proxy, short timeout, status codes only."""
import time

import requests

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
TARGET = "https://www.leboncoin.fr/recherche?category=10&locations=Lyon_69000&furnished=1"

r = requests.get("https://cdn.jsdelivr.net/gh/proxifly/free-proxy-list@main/proxies/countries/FR/data.json", timeout=20)
proxies = [p["proxy"] for p in r.json() if p.get("protocol") in ("http", "https")]
print(f"{len(proxies)} France-geolocated http/https proxies listed")

try:
    base = requests.get(TARGET, headers={"User-Agent": UA, "Accept-Language": "fr-FR"}, timeout=20)
    print("baseline (this runner's own IP):", base.status_code, len(base.text))
except Exception as e:
    print("baseline ERR", e)

alive, got_through = 0, 0
for p in proxies[:40]:
    try:
        r = requests.get(TARGET, headers={"User-Agent": UA, "Accept-Language": "fr-FR"},
                          proxies={"http": p, "https": p}, timeout=10)
        alive += 1
        tag = "PASSED" if r.status_code == 200 and "datadome" not in r.text.lower()[:2000] else "blocked"
        if tag == "PASSED":
            got_through += 1
        print(f"  {p:35} -> {r.status_code} len={len(r.text)} {tag}")
    except Exception:
        pass  # dead proxy, the common case
print(f"\n{alive} of {min(len(proxies), 40)} tried were alive; {got_through} got a non-blocked response")

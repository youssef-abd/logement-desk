"""One-off, from a GitHub runner: does Leboncoin's ordinary mobile site answer where the desktop site is blocked, and does an isolated single request (no burst) change the answer? Status and length only."""
import time

import requests

UA_MOBILE = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
UA_DESK = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"

try:
    print("outbound ipv4:", requests.get("https://api.ipify.org?format=json", timeout=10).text)
except Exception as e:
    print("ipv4 ERR", e)

time.sleep(5)  # a cold, isolated request: rules out "too many requests too fast" rather than "this address"
try:
    r = requests.get("https://m.leboncoin.fr/recherche?category=10&locations=Lyon_69000&furnished=1",
                      headers={"User-Agent": UA_MOBILE, "Accept-Language": "fr-FR,fr;q=0.9"}, timeout=20)
    print("leboncoin mobile site ->", r.status_code, "len", len(r.text), "final", r.url[:70])
except Exception as e:
    print("leboncoin mobile site -> ERR", type(e).__name__, str(e)[:100])

time.sleep(5)
try:
    r = requests.get("https://www.leboncoin.fr/recherche?category=10&locations=Lyon_69000&furnished=1",
                      headers={"User-Agent": UA_DESK, "Accept-Language": "fr-FR,fr;q=0.9"}, timeout=20)
    print("leboncoin desktop, single cold request ->", r.status_code, "len", len(r.text))
except Exception as e:
    print("leboncoin desktop, single cold request -> ERR", type(e).__name__, str(e)[:100])

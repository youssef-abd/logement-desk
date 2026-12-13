"""One-off: do any genuinely free, no-signup public proxies get a different reception from Leboncoin than GitHub's own IP?
Pulls a couple of free proxy lists, tries a handful of entries. Expected: most are dead; this only checks whether any live
one changes the Datadome verdict. Status codes only, no scraping payload kept."""
import re
import time

import requests

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
TARGET = "https://www.leboncoin.fr/recherche?category=10&locations=Lyon_69000&furnished=1"


def get_proxy_list():
    out = []
    try:
        r = requests.get("https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/http.txt", timeout=15)
        out += [p.strip() for p in r.text.splitlines() if p.strip()][:25]
    except Exception as e:
        print("list1 failed:", e)
    try:
        r = requests.get("https://api.proxyscrape.com/v4/free-proxy-list/get?request=display_proxies&protocol=http&proxy_format=ipport&format=text", timeout=15)
        out += [p.strip() for p in r.text.splitlines() if p.strip()][:25]
    except Exception as e:
        print("list2 failed:", e)
    return list(dict.fromkeys(out))


try:
    r = requests.get(TARGET, headers={"User-Agent": UA, "Accept-Language": "fr-FR"}, timeout=20)
    print("baseline (no proxy, this runner's own IP):", r.status_code, len(r.text))
except Exception as e:
    print("baseline ERR", e)

proxies = get_proxy_list()
print(f"\n{len(proxies)} candidate free proxies pulled, trying each (short timeout, most will be dead)")
alive, got_through = 0, 0
for p in proxies[:40]:
    try:
        r = requests.get(TARGET, headers={"User-Agent": UA, "Accept-Language": "fr-FR"},
                          proxies={"http": f"http://{p}", "https": f"http://{p}"}, timeout=8)
        alive += 1
        tag = "PASSED" if r.status_code == 200 and "datadome" not in r.text.lower()[:2000] else "blocked"
        if tag == "PASSED":
            got_through += 1
        print(f"  {p:22} -> {r.status_code} len={len(r.text)} {tag}")
    except Exception:
        pass  # dead proxy: the overwhelmingly common case, not worth printing each
print(f"\n{alive} of {len(proxies[:40])} tried proxies were alive at all; {got_through} got a non-blocked response from Leboncoin")

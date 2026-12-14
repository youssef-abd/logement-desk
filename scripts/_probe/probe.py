import json, requests
from curl_cffi import requests as cr
d = json.load(open("scripts/_probe/req.json")); b = json.loads(d["body"])
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/139.0.0.0 Safari/537.36"
H = {"content-type": "application/json", "user-agent": UA, "referer": "https://www.studapart.com/"}
def sp(tag, fn):
    try:
        r = fn(); n = None
        try: n = len(r.json().get("results") or [])
        except Exception: pass
        print("studapart", tag, r.status_code, "results", n)
    except Exception as e: print("studapart", tag, "ERR", type(e).__name__)
sp("requests", lambda: requests.post(d["url"], json=b, headers=H, timeout=30))
sp("curl_cffi", lambda: cr.post(d["url"], json=b, headers=H, timeout=30, impersonate="chrome"))
for u in ("https://www.pap.fr/annonce/location-appartement-meuble-lyon-69-g43590", "https://www.pap.fr/json/ac-geo?q=lyon"):
    for tag, fn in (("requests", lambda: requests.get(u, headers={"user-agent": UA}, timeout=30)), ("curl_cffi", lambda: cr.get(u, impersonate="chrome", timeout=30))):
        try:
            r = fn(); print("pap", u[-24:], tag, r.status_code, len(r.text), "listings" if "search-list-item" in r.text else "no-listings", "challenge" if "just a moment" in r.text[:3000].lower() else "")
        except Exception as e: print("pap", u[-24:], tag, "ERR", type(e).__name__)

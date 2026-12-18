"""Anonymous-session replay test. capture (home PC): warm up, run one search, print the cookies as JSON.
replay (runner): COOKIES_JSON + PROFILE env, POST one search with those cookies, no warm-up. Writes nothing."""
import json
import os
import sys

from curl_cffi import requests

sys.path.insert(0, os.path.dirname(__file__))
from probe_lbc import URL, headers, payload  # noqa: E402  (importing runs main(); guarded below)

PROFILE = os.environ.get("PROFILE", "chrome152")


def session():
    s = requests.Session(impersonate=PROFILE, timeout=25)
    s.headers.update(headers("web"))
    return s


if sys.argv[1] == "capture":
    s = session()
    s.get("https://www.leboncoin.fr/")
    r = s.post(URL, json=payload())
    print("capture search:", r.status_code, file=sys.stderr)
    print(json.dumps({"profile": PROFILE, "ua": s.headers.get("User-Agent"), "cookies": [
        {"name": c.name, "value": c.value, "domain": c.domain} for c in s.cookies.jar]}))
else:
    data = json.loads(os.environ["COOKIES_JSON"])
    s = session()
    for c in data["cookies"]:
        s.cookies.set(c["name"], c["value"], domain=c["domain"])
    print("egress ip:", requests.get("https://api.ipify.org", timeout=15).text)
    for i in range(3):
        r = s.post(URL, json=payload())
        ads = len(r.json().get("ads") or []) if r.ok else None
        print(f"replay {i}: search={r.status_code} ads={ads} {'' if r.ok else r.text[:80]}", flush=True)

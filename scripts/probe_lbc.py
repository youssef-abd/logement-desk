"""Leboncoin probe: cycles TLS profiles and header sets against the search API and prints which pass.
Run from the repo root: python scripts/probe_lbc.py [--quick]. Writes nothing; 1.5 s between attempts."""
import random
import sys
import time

import lbc
from curl_cffi import requests
from lbc.utils import build_search_payload_with_args

URL = "https://api.leboncoin.fr/finder/search"
PROFILES = ["firefox133", "firefox147", "firefox155", "tor145", "safari270_ios", "safari184_ios",
            "chrome131_android", "chrome136", "chrome146", "chrome152", "chrome152_macos", "edge101"]
QUICK = ["firefox147", "safari270_ios", "chrome131_android", "chrome152"]


def payload():
    return build_search_payload_with_args(
        text=None, category=lbc.Category.IMMOBILIER_LOCATIONS, sort=lbc.Sort.NEWEST,
        locations=[lbc.City(lat=45.764, lng=4.8357, radius=10000, city="Lyon")], limit=10, limit_alu=3, page=1,
        ad_type=lbc.AdType.OFFER, owner_type=None, shippable=None, search_in_title_only=False,
        price=[0, 700], square=[9, 60], real_estate_type=["2"],
    )


def headers(kind):
    if kind == "app":
        return {"User-Agent": _app_ua(),
                "Sec-Fetch-Dest": "empty", "Sec-Fetch-Mode": "cors", "Sec-Fetch-Site": "same-site"}
    return {"Accept": "application/json, text/plain, */*", "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.5",
            "Origin": "https://www.leboncoin.fr", "Referer": "https://www.leboncoin.fr/",
            "Content-Type": "application/json", "Sec-Fetch-Dest": "empty", "Sec-Fetch-Mode": "cors", "Sec-Fetch-Site": "same-site"}


def _app_ua():
    from lbc.mixin.session import SessionMixin
    return SessionMixin._generate_user_agent(None)


def attempt(profile, kind, warm):
    s = requests.Session(impersonate=profile, timeout=25)
    s.headers.update(headers(kind))
    home = None
    if warm:
        home = s.get("https://www.leboncoin.fr/").status_code
    r = s.post(URL, json=payload())
    ads = None
    if r.ok:
        try:
            ads = len(r.json().get("ads") or [])
        except ValueError:
            ads = "notjson"
    dd = "datadome" in {c.lower() for c in s.cookies.keys()}
    return home, r.status_code, ads, dd, r.text[:80].replace("\n", " ") if not r.ok else ""


def main():
    ip = requests.get("https://api.ipify.org", timeout=15).text
    print("egress ip:", ip)
    profiles = QUICK if "--quick" in sys.argv else PROFILES
    ok = 0
    for p in profiles:
        for kind in ("app", "web"):
            for warm in (True, False):
                try:
                    home, st, ads, dd, body = attempt(p, kind, warm)
                except Exception as e:  # noqa: BLE001
                    home, st, ads, dd, body = None, "ERR", None, False, str(e)[:80]
                ok += st == 200
                print(f"{p:18} hdr={kind:3} warm={int(warm)} home={home} search={st} ads={ads} dd_cookie={int(dd)} {body}", flush=True)
                time.sleep(1.5 + random.random())
    print("passes:", ok)


if __name__ == "__main__":
    main()

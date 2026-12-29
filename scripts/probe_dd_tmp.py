import re, time
from scrapling.fetchers import StealthySession

URL = "https://www.seloger.com/classified-search?distributionTypes=Rent&estateTypes=Apartment&locations=AD08FR28808&priceMax=1200"
KW = dict(headless=False, real_chrome=True, solve_cloudflare=True, network_idle=True, timeout=90000)

def body(page):
    raw = getattr(page, "html_content", None)
    return raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw if raw is not None else page.body)

def verdict(pg):
    h = body(pg)
    return f"{pg.status} len={len(h)} " + ("OK" if pg.status == 200 and "captcha-delivery" not in h.lower() and "__GSL_CORE_WEB_FETCHER__" in h else "REFUSED")

PATHS = {
    "home": ["https://www.seloger.com/"],
    "home_then_location_page": ["https://www.seloger.com/", "https://www.seloger.com/immobilier/locations/immo-lyon-69/"],
    "logicimmo_then_seloger": ["https://www.logic-immo.com/"],
    "robots_then": ["https://www.seloger.com/robots.txt"],
    "home_long_wait": ["https://www.seloger.com/"],
}
for name, steps in PATHS.items():
    for rep in range(2):
        try:
            with StealthySession(**KW) as s:
                out = []
                for u in steps:
                    wait = 12000 if name == "home_long_wait" else 4000
                    out.append(u.split("/", 3)[-1][:28] + "=" + verdict(s.fetch(u, page_action=lambda p, w=wait: p.wait_for_timeout(w)))[:3])
                pg = s.fetch(URL, page_action=lambda p: p.wait_for_timeout(3000))
                print("RESULT", name, rep, "steps", out, "| search:", verdict(pg), flush=True)
        except Exception as e:
            print("RESULT", name, rep, "ERR", str(e)[:100], flush=True)
        time.sleep(3)

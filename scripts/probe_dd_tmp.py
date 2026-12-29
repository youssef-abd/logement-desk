import re, subprocess, time
from scrapling.fetchers import StealthySession

SITES = {
    "seloger": "https://www.seloger.com/classified-search?distributionTypes=Rent&estateTypes=Apartment&locations=AD08FR28808&priceMax=1200",
    "logicimmo": "https://www.logic-immo.com/recherche-immo/location/appartement/piece-1/auvergne-rhone-alpes/lyon-69000/ad08fr28808",
}
HOMES = {"seloger": "https://www.seloger.com/", "logicimmo": "https://www.logic-immo.com/"}
VARIANTS = {
    "A_current": dict(headless=False, real_chrome=True, solve_cloudflare=True, network_idle=True, timeout=90000),
    "B_humanize_google": dict(headless=False, real_chrome=True, solve_cloudflare=True, network_idle=True, timeout=90000, humanize=True, google_search=True),
    "C_no_realchrome": dict(headless=False, real_chrome=False, solve_cloudflare=True, network_idle=True, timeout=90000),
    "D_hardened": dict(headless=False, real_chrome=True, solve_cloudflare=True, network_idle=True, timeout=90000, block_webrtc=True, allow_webgl=True, hide_canvas=True),
}

def body(page):
    raw = getattr(page, "html_content", None)
    return raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw if raw is not None else page.body)

def brief(h):
    t = re.sub(r"<[^>]+>", " ", re.sub(r"(?s)<(script|style).*?</\1>", " ", h))
    return re.sub(r"\s+", " ", t).strip()[:120]

try:
    print("RESULT runner ip:", subprocess.run(["curl", "-s", "https://ipinfo.io/json"], capture_output=True, text=True, timeout=20).stdout.replace("\n", " ")[:260])
except Exception as e:
    print("RESULT ip ERR", e)

for vname, kw in VARIANTS.items():
    for site, url in SITES.items():
        for warm in (False, True):
            if warm and vname != "A_current": continue
            try:
                with StealthySession(**kw) as s:
                    if warm:
                        h0 = s.fetch(HOMES[site], page_action=lambda p: p.wait_for_timeout(4000))
                    pg = s.fetch(url, page_action=lambda p: p.wait_for_timeout(3000))
                    h = body(pg)
                    ok = pg.status == 200 and "captcha-delivery" not in h.lower()
                    print("RESULT", vname, site, "warm" if warm else "cold", pg.status, len(h), "OK" if ok else "REFUSED " + brief(h), flush=True)
            except TypeError as e:
                print("RESULT", vname, "option error", str(e)[:100]); break
            except Exception as e:
                print("RESULT", vname, site, "ERR", str(e)[:100], flush=True)
            time.sleep(4)

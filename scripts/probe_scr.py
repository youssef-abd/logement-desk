"""One-off: Scrapling's other stealth options on the Datadome sites. Counts only."""
import inspect
import re
import time

from scrapling.fetchers import StealthySession

print("SCR params:", [p for p in inspect.signature(StealthySession.__init__).parameters if p != "self"])
SITES = {
    "logicimmo": ("https://www.logic-immo.com/recherche-immo/location/appartement/piece-1/lyon-69000/lyon-2eme-arrondissement-69002/ad09fr18", "serp-core-classified-card-testid"),
    "seloger": ("https://www.seloger.com/classified-search?distributionTypes=Rent&estateTypes=Apartment&locations=AD08FR31096", "serp-core-classified-card-testid"),
    "leboncoin": ("https://www.leboncoin.fr/recherche?category=10&locations=Lyon_69000&furnished=1", "aditem"),
}
accepted = set(inspect.signature(StealthySession.__init__).parameters)
VARIANTS = {
    "real_chrome": {"real_chrome": True},
    "humanize": {"humanize": True},
    "google_search": {"google_search": True},
    "real_chrome+humanize+allow_webgl": {"real_chrome": True, "humanize": True, "allow_webgl": True},
}
for label, extra in VARIANTS.items():
    extra = {k: v for k, v in extra.items() if k in accepted}
    if not extra:
        print("SCR", label, "SKIPPED (option not available)")
        continue
    try:
        sess = StealthySession(headless=True, solve_cloudflare=True, network_idle=True, timeout=90000, **extra)
        sess.__enter__()
    except Exception as e:
        print("SCR", label, "START-FAIL", type(e).__name__, str(e)[:90])
        continue
    for name, (url, marker) in SITES.items():
        try:
            page = sess.fetch(url)
            html = str(page.html_content) if hasattr(page, "html_content") else str(page.body)
            print("SCR", label, name, "status", page.status, "html", len(html), "cards", html.count(marker), "euro", html.count("€"))
        except Exception as e:
            print("SCR", label, name, "ERR", type(e).__name__, str(e)[:80])
        time.sleep(3)
    sess.__exit__(None, None, None)

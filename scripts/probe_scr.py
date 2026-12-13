"""One-off: Scrapling's stealth browser with the Cloudflare solver, as the JobTeaser portal uses it, against the blocked sites. Counts only."""
import re
import time

from scrapling.fetchers import StealthySession

SITES = {
    "pap": ("https://www.pap.fr/annonce/location-appartement-meuble-lyon-69-g43590", "search-list-item"),
    "logicimmo": ("https://www.logic-immo.com/recherche-immo/location/appartement/piece-1/lyon-69000/lyon-2eme-arrondissement-69002/ad09fr18", "serp-core-classified-card-testid"),
    "seloger": ("https://www.seloger.com/classified-search?distributionTypes=Rent&estateTypes=Apartment&locations=AD08FR31096", "serp-core-classified-card-testid"),
    "leboncoin": ("https://www.leboncoin.fr/recherche?category=10&locations=Lyon_69000&furnished=1", "aditem"),
}
CHALLENGE = re.compile(r"just a moment|checking your browser|captcha|verify you are human|access denied|geo\.captcha-delivery|datadome", re.I)
for mode in ("headless", "headed"):
    try:
        sess = StealthySession(headless=(mode == "headless"), solve_cloudflare=True, network_idle=True, timeout=90000)
        sess.__enter__()
    except Exception as e:
        print("SCR", mode, "START-FAIL", type(e).__name__, str(e)[:80])
        continue
    for name, (url, marker) in SITES.items():
        try:
            page = sess.fetch(url)
            html = str(page.html_content) if hasattr(page, "html_content") else str(page.body)
            text = page.get_all_text()[:500] if hasattr(page, "get_all_text") else ""
            print("SCR", mode, name, "status", page.status, "html", len(html), "cards", html.count(marker), "euro", html.count("€"), "challenge", bool(CHALLENGE.search(text) or CHALLENGE.search(html[:3000])))
        except Exception as e:
            print("SCR", mode, name, "ERR", type(e).__name__, str(e)[:80])
        time.sleep(3)
    sess.__exit__(None, None, None)

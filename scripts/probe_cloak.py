"""One-off: CloakBrowser (a patched Chromium) from a GitHub runner against the blocked sites. Status and counts only."""
import re
import time

from cloakbrowser import launch

SITES = {
    "leboncoin": ("https://www.leboncoin.fr/recherche?category=10&locations=Lyon_69000&furnished=1", "aditem"),
    "seloger": ("https://www.seloger.com/classified-search?distributionTypes=Rent&estateTypes=Apartment&locations=AD08FR31096", "serp-core-classified-card-testid"),
    "logicimmo": ("https://www.logic-immo.com/recherche-immo/location/appartement/piece-1/lyon-69000/lyon-2eme-arrondissement-69002/ad09fr18", "serp-core-classified-card-testid"),
}
for mode in ("headless", "headed"):
    for name, (url, marker) in SITES.items():
        try:
            browser = launch(headless=(mode == "headless"), humanize=True)
            try:
                page = browser.new_page()
                resp = page.goto(url, wait_until="domcontentloaded", timeout=60000)
                page.wait_for_timeout(8000)
                html = page.content()
                print("CLOAK", mode, name, "status", resp.status if resp else None, "html", len(html), "cards", html.count(marker), "euro", html.count("€"),
                      "challenge", bool(re.search(r"captcha-delivery|datadome|access denied|just a moment", html[:6000], re.I)))
            finally:
                browser.close()
        except Exception as e:
            print("CLOAK", mode, name, "ERR", type(e).__name__, str(e)[:100])
        time.sleep(4)

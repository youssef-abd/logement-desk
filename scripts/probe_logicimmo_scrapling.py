"""One-off (2026-12-27): does Scrapling StealthySession(headless=False, real_chrome=True, solve_cloudflare=True)
load Logic-Immo's search page from a GitHub runner, and does the existing logicimmo.parse_html() parser
read real rows out of it? Throwaway -- nothing reaches the desk. Deleted after reading."""
import sys

sys.path.insert(0, ".")

from logement.sources.logicimmo import parse_html
from logement.errors import Blocked, DriftError

URL = "https://www.logic-immo.com/recherche-immo/location/appartement/piece-1/lyon-69000/ad08fr28808"


def main():
    from scrapling.fetchers import StealthySession

    with StealthySession(headless=False, real_chrome=True, solve_cloudflare=True, network_idle=True, timeout=90000) as sess:
        page = sess.fetch(URL)
    html = page.html_content if hasattr(page, "html_content") else str(page.body)
    print("status:", page.status, "bytes:", len(html))
    try:
        rows = parse_html(html, max_photos=6)
    except (Blocked, DriftError) as e:
        print("parse_html raised:", type(e).__name__, str(e)[:200])
        return
    print("parsed rows:", len(rows))
    for l in rows[:3]:
        print(" -", l.title[:60], "|", l.rent_cc, "EUR |", l.district, "|", l.url[:70])


if __name__ == "__main__":
    main()

"""One-off probe: load the SeLoger search page with a headed Scrapling browser (no cookie) and show where the listings live."""
import json, re, sys
from scrapling.fetchers import StealthySession

URL = "https://www.seloger.com/classified-search?distributionTypes=Rent&estateTypes=Apartment&locations=AD08FR28808"
seen = []

def action(page):
    def on_response(r):
        try:
            ct = r.headers.get("content-type", "")
            if "json" in ct:
                body = r.text()
                seen.append((r.status, r.url[:140], len(body), "classified" in body.lower() or "price" in body.lower()))
        except Exception:
            pass
    page.on("response", on_response)
    page.wait_for_timeout(9000)
    page.mouse.wheel(0, 1500)
    page.wait_for_timeout(3000)

with StealthySession(headless=False, solve_cloudflare=True, network_idle=True, timeout=90000) as s:
    p = s.fetch(URL, page_action=action)
    raw = p.html_content
    html = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
open("seloger_page.html", "w", encoding="utf-8").write(html)
print("status", p.status, "len", len(html), "title", re.findall(r"<title>(.*?)</title>", html, re.S)[:1])
print("euro", html.count("€"), "m²", html.count("m²"), "annonces links", len(re.findall(r'href="[^"]*/annonces/', html)), "classified links", len(re.findall(r"/classified/|/detail/", html)))
print("JSON responses seen:"); [print("  ", x) for x in seen[:25]]
for m in re.finditer(r"<script([^>]*)>(.*?)</script>", html, re.S):
    attrs, body = m.group(1), m.group(2)
    if len(body) > 20000:
        print("big script", attrs[:80].strip(), len(body), body[:90].replace("\n", " "))
print("data-testid values:", sorted(set(re.findall(r'data-testid="([^"]+)"', html)))[:40])

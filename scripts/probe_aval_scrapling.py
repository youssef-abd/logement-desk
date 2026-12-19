"""One-off: does Scrapling's real_chrome mode get past AVendreALouer's DataDome from a GitHub Actions
runner (cloud IP), the way it does from the owner's home IP? Deleted after the test either way."""
from scrapling.fetchers import StealthyFetcher

r = StealthyFetcher.fetch(
    "https://www.avendrealouer.fr/location/rhone/lyon/loc-4-69123",
    headless=True, network_idle=True, real_chrome=True,
)
t = r.html_content if hasattr(r, "html_content") else str(r)
print(f"status={r.status} len={len(t)} euro={t.count(chr(0x20AC))} title={t[t.find('<title'):t.find('<title')+100]!r}")

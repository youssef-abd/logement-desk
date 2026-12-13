"""One-off: evaluate Scrapfly Antibot-Detector's published rule files (detectors/*.json, vendored unmodified) against our real
responses from the blocked sites. Prints which protections match and at what confidence. No bypass, no evasion: read-only detection."""
import json
import re
import urllib.error
import urllib.request
from pathlib import Path

DETECTORS = Path(__file__).parent / "detector_rules"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36"
SITES = {
    "leboncoin": "https://www.leboncoin.fr/recherche?category=10&locations=Lyon_69000&furnished=1",
    "seloger": "https://www.seloger.com/classified-search?distributionTypes=Rent&estateTypes=Apartment&locations=AD08FR31096",
    "logicimmo": "https://www.logic-immo.com/recherche-immo/location/appartement/piece-1/lyon-69000/lyon-2eme-arrondissement-69002/ad09fr18",
    "pap": "https://www.pap.fr/annonce/location-appartement-meuble-lyon-69-g43590",  # contrast: known Cloudflare, not Datadome
}


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "fr-FR,fr;q=0.9"})
    try:
        r = urllib.request.urlopen(req, timeout=25)
        return r.status, dict(r.getheaders()), r.read().decode("utf-8", "replace"), [], str(r.geturl())
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers.items()), e.read().decode("utf-8", "replace"), [], url


def match_atom(kind, rule, status, headers, body, cookies_set, scripts):
    if kind == "cookie":
        pat = re.compile(rule["name"], re.I) if rule.get("nameRegex") else None
        return any((pat.search(c) if pat else c == rule["name"]) for c in cookies_set)
    if kind == "header":
        pat = re.compile(rule["name"], re.I) if rule.get("nameRegex") else None
        for hname, hval in headers.items():
            if (pat.search(hname) if pat else hname.lower() == rule["name"].lower()):
                if "value" not in rule:
                    return True
                vpat = re.compile(rule["value"], re.I) if rule.get("valueRegex") else None
                if vpat.search(hval) if vpat else hval == rule["value"]:
                    return True
        return False
    if kind == "url":
        pat = re.compile(rule["text"], 0 if rule.get("textCaseSensitive") else re.I) if rule.get("textRegex") else None
        hay = body  # we only have the main document; script-src urls inside it still count
        return bool(pat.search(hay)) if pat else rule["text"].lower() in hay.lower()
    if kind == "content":
        hay = body
        if rule.get("textWholeWord"):
            return bool(re.search(r"\b" + re.escape(rule["text"]) + r"\b", hay, 0 if rule.get("textCaseSensitive") else re.I))
        return (rule["text"] in hay) if rule.get("textCaseSensitive") else (rule["text"].lower() in hay.lower())
    return False  # window.* rules need a real browser; skipped here (noted in the report)


def evaluate(rules, status, headers, body, cookies_set, scripts):
    hits = {}
    for kind, items in rules.get("detection", {}).items():
        for rule in items:
            if match_atom(kind, rule, status, headers, body, cookies_set, scripts):
                hits[rule["id"]] = rule.get("confidence", 0)
    best = max(hits.values()) if hits else 0
    for combo in rules.get("combinations", []):
        def check(cond):
            if "pattern" in cond:
                return cond["pattern"] in hits
            if "all" in cond:
                return all(check(c) for c in cond["all"])
            if "any" in cond:
                return any(check(c) for c in cond["any"])
            return False
        if check(combo["when"]):
            best = max(best, combo.get("confidence", 0))
    return hits, best


all_rules = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(DETECTORS.glob("*.json"))]
print(f"loaded {len(all_rules)} published detector rule files")

for name, url in SITES.items():
    status, headers, body, scripts, final = fetch(url)
    cookies_set = []
    for k, v in headers.items():
        if k.lower() == "set-cookie":
            m = re.match(r"\s*([^=]+)=", v)
            if m:
                cookies_set.append(m.group(1))
    print(f"\n=== {name}  http={status}  len={len(body)}  set-cookie names={cookies_set}")
    results = []
    for rules in all_rules:
        hits, confidence = evaluate(rules, status, headers, body, cookies_set, scripts)
        if confidence > 0:
            results.append((rules.get("name", rules["id"]), rules.get("category", "?"), confidence, list(hits)))
    results.sort(key=lambda x: -x[2])
    if not results:
        print("  no published detector matched (note: window.* JS-runtime rules are skipped by this static check)")
    for pname, cat, conf, hits in results[:6]:
        print(f"  {pname:20} [{cat:10}] confidence={conf:3}  via: {', '.join(hits)}")

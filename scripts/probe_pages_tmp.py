import json, re
from logement.headed import HeadedSession
from logement.sources.seloger import FETCHER, parse_html

BASE = "https://www.seloger.com/classified-search?distributionTypes=Rent&estateTypes=Apartment&locations=AD08FR28808&priceMax=600"

def serp(html):
    return json.loads(json.loads(FETCHER.search(html).group(1)))["data"]

def paths(o, pat, path="", out=None, depth=0):
    out = [] if out is None else out
    if depth > 7: return out
    if isinstance(o, dict):
        for k, v in o.items():
            p = f"{path}.{k}"
            if re.search(pat, k, re.I) and not isinstance(v, (dict, list)): out.append((p, v))
            elif re.search(pat, k, re.I): out.append((p, type(v).__name__ + str(list(v)[:8] if isinstance(v, dict) else len(v))))
            paths(v, pat, p, out, depth + 1)
    elif isinstance(o, list) and o:
        paths(o[0], pat, path + "[0]", out, depth + 1)
    return out

with HeadedSession() as b:
    html = b.get(BASE)
    d = serp(html)
    print("RESULT top keys", list(d)[:12])
    for p, v in paths(d, r"pag|total|count|furnish|next|nb|result")[:40]:
        print("RESULT", p, str(v)[:140])
    ids1 = [l.source_id for l in parse_html(html, 6)]
    for k, extra in {"page=2": "&page=2", "pg=2": "&pg=2", "pageIndex=2": "&pageIndex=2", "LISTING-LISTpg=2": "&LISTING-LISTpg=2",
                     "furnishing": "&furnished=true", "furnishingTypes": "&furnishingTypes=Furnished", "features": "&features=furnished"}.items():
        try:
            items = parse_html(b.get(BASE + extra), 6)
            ids = [l.source_id for l in items]
            fu = sum(1 for l in items if l.furnished)
            print("RESULT", k, len(ids), "overlap p1", len(set(ids) & set(ids1)), "furnished", fu)
        except Exception as e:
            print("RESULT", k, "ERR", str(e)[:90])

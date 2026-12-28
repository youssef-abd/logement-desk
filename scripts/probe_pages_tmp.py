import re
from logement.headed import HeadedSession
from logement.sources.seloger import parse_html

BASE = "https://www.seloger.com/classified-search?distributionTypes=Rent&estateTypes=Apartment&locations=AD08FR28808"
TRY = {
    "p1": BASE,
    "p2_bad_qmark": BASE + "?LISTING-LISTpg=2",
    "p2_amp": BASE + "&LISTING-LISTpg=2",
    "p3_amp": BASE + "&LISTING-LISTpg=3",
    "p1_priceMax600": BASE + "&priceMax=600",
    "p1_priceMax600_furn": BASE + "&priceMax=600&furnished=true",
}
ids = {}
with HeadedSession() as b:
    for k, u in TRY.items():
        try:
            items = parse_html(b.get(u), 6)
        except Exception as e:
            print("RESULT", k, "ERR", str(e)[:100]); continue
        ids[k] = [l.source_id for l in items]
        rents = sorted(int(l.rent_cc) for l in items)
        print("RESULT", k, len(items), "rent min/median/max", rents[:1], rents[len(rents)//2:len(rents)//2+1], rents[-1:])
p1 = set(ids.get("p1", []))
for k in ids:
    if k != "p1": print("RESULT overlap with p1:", k, len(p1 & set(ids[k])), "of", len(ids[k]))

import time
from logement.sources import logicimmo, seloger
base = {"max_photos": 2, "deep": True}
li = dict(base, sources={"logicimmo": {"paths": ["piece-1/lyon-69000/ad08fr28808", "piece-2/lyon-69000/ad08fr28808"], "browser_count": 1}})
sl = dict(base, sources={"seloger": {"urls": ["https://www.seloger.com/classified-search?distributionTypes=Rent&estateTypes=Apartment&locations=AD08FR28808"], "deep_pages": 1}})
for name, mod, prof in (("logicimmo", logicimmo, li), ("seloger", seloger, sl)):
    t = time.time()
    try:
        got = mod.fetch_with_browser(prof)
        print(f"RESULT {name}: {len(got)} listings parsed in {time.time()-t:.0f}s; first: {[(l.title[:40], l.rent_cc, l.postal_code) for l in got[:2]]}", flush=True)
    except Exception as e:
        print(f"RESULT {name}: {type(e).__name__}: {str(e)[:160]} after {time.time()-t:.0f}s", flush=True)
    time.sleep(8)

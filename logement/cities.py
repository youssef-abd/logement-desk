"""Which cities a run collects. The registry (data/cities.json, built by scripts/make_cities.py) lists, per city, the postcodes and the
per-source options that were verified to return listings there. Every city is treated alike: no city is special-cased in code."""
import json
import os
import re
import unicodedata
import urllib.parse
import urllib.request

REGISTRY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "cities.json")


def load_registry(path=None):
    try:
        with open(path or REGISTRY, encoding="utf-8") as f:
            return json.load(f).get("cities", {})
    except (OSError, ValueError):
        return {}


def slug(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return "-".join("".join(c if c.isalnum() else " " for c in s).split())


def options_for(c, zones=(), pap_id=None, place_id=None, commune=None):
    """The per-source options for a city record {name, dept, postal_codes, lat, lng, region}, built from each site's address pattern."""
    name, dept, sl = c["name"], c["dept"], slug(c["name"])
    main_postcode = next((p for p in c.get("postal_codes", []) if p.startswith(dept)), None)
    pv = "https://www.paruvendu.fr/immobilier/recherche/location/appartement/"
    out = {
        "leboncoin": {"city": name, "lat": c["lat"], "lng": c["lng"], "radius_m": 9000},
        "paruvendu": {"urls": [f"{pv}{sl}/"] + ([f"{pv}{sl}-{main_postcode}/"] if main_postcode else [])},
        "foncia": {"urls": [f"https://fr.foncia.com/location/{sl}-{dept}/appartement-meuble", f"https://fr.foncia.com/location/{sl}-{dept}/appartement"]
                   + ([f"https://fr.foncia.com/location/{sl}-{main_postcode}/appartement-meuble", f"https://fr.foncia.com/location/{sl}-{main_postcode}/appartement"] if main_postcode else [])},
        "immojeune": {"urls": [f"https://www.immojeune.com/logement-etudiant/{sl}-{dept}.html", f"https://www.immojeune.com/location-etudiant/{sl}-{dept}.html"]},
        "studapart": {"urls": [f"https://www.studapart.com/fr/location-studio-{sl}", f"https://www.studapart.com/fr/location-appartement-{sl}"]},
    }
    if c.get("region"):
        out["lacartedescolocs"] = {"url": f"https://www.lacartedescolocs.fr/colocations/fr/{c['region']}/{sl}"}
    if zones:
        out["bienici"] = {"zone_ids": list(zones)}
    if place_id:  # SeLoger and Logic-Immo are one group: the same place id, in a search string and in a path
        pc = main_postcode or next(iter(c.get("postal_codes", [])), "")
        out["seloger"] = {"urls": [f"https://www.seloger.com/classified-search?distributionTypes=Rent&estateTypes=Apartment&locations={place_id}"]}
        out["logicimmo"] = {"paths": [f"piece-{n}/{sl}-{pc}/{place_id.lower()}" for n in (1, 2)]}
    out["easylogement"] = {"urls": [f"https://easylogement.fr/location/{sl}"]}  # a city it does not know answers with the national page: the adapter notices
    if commune:  # AVendreALouer: the official commune code decides; the department and city words in the path are corrected by the site itself
        out["avendrealouer"] = {"urls": [f"https://www.avendrealouer.fr/location/{slug(commune.get('dept_name') or '') or dept}/{sl}/loc-4-{commune['code']}"]}
    if pap_id:  # PAP's address carries its own place code: .../location-appartement-grenoble-38-g43606
        base = f"https://www.pap.fr/annonce/location-appartement-%s{sl}-{dept}-g{pap_id}"
        out["pap"] = {"urls": [base % "meuble-", base % ""]}
    return out


def _pap_suggestions(name):
    """PAP's place suggestions for a name. PAP sits behind Cloudflare: a plain request is refused (403), so the stealth browser the PAP source already uses is the fallback."""
    url = "https://www.pap.fr/json/ac-geo?q=" + urllib.parse.quote(name)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 logement-run", "X-Requested-With": "XMLHttpRequest"})
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.load(r)
    except Exception:
        pass
    try:
        from . import relay  # Cloudflare's network gets the same answer at once, with no browser

        found = json.loads(relay.get(url))
        if isinstance(found, list):
            return found
    except Exception:
        pass
    from scrapling.fetchers import StealthySession

    from .errors import SESSION_DEAD

    if "pap" in SESSION_DEAD:
        raise RuntimeError("Cloudflare challenge not passed earlier in this run")
    with StealthySession(headless=False, solve_cloudflare=True, network_idle=True, timeout=90000) as sess:
        page = sess.fetch(url)
        if page.status in (403, 429, 503):
            SESSION_DEAD.add("pap")
        raw = getattr(page, "html_content", None)
        text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw if raw is not None else page.body)
    m = re.search(r"\[.*\]", text, re.S)
    return json.loads(m.group(0)) if m else []


def pap_place(c):
    """PAP's place code for the city (its own search suggestion service); None when it cannot be found.
    A suggestion is the city when its name matches and its bracket holds the department ("Angers (49)") or one of the city's postal codes ("Nanterre (92000)")."""
    try:
        found = _pap_suggestions(c["name"])
    except Exception:
        return None
    ok_brackets = {str(c.get("dept", ""))} | {str(p) for p in c.get("postal_codes") or []}
    for x in found if isinstance(found, list) else []:
        m = re.match(r"^(.*?)\s*\(([^)]+)\)\s*$", str(x.get("name", ""))) if isinstance(x, dict) else None
        if m and isinstance(x.get("id"), int) and slug(m.group(1)) == slug(c["name"]) and m.group(2) in ok_brackets:
            return x["id"]
    return None


def seloger_place(c):
    """SeLoger's (and Logic-Immo's) place id for the city, from SeLoger's own search suggestions, no cookie needed.
    The city is the suggestion of type AD08 that shares a postal code with it (the name alone is ambiguous: Saint-Denis, Angers...)."""
    try:
        req = urllib.request.Request(
            "https://www.seloger.com/search-mfe-bff/autocomplete",
            data=json.dumps({"text": c["name"], "limit": 8, "placeTypes": ["AD08"], "parentTypes": ["AD08"], "locale": "fr"}).encode(),
            headers={"Content-Type": "application/json", "User-Agent": "Mozilla/5.0 logement-run", "Accept-Language": "fr-FR,fr;q=0.9"})
        with urllib.request.urlopen(req, timeout=15) as r:
            found = json.load(r)
    except Exception:
        return None
    want = set(c.get("postal_codes") or [])
    return next((x["id"] for x in found if isinstance(x, dict) and x.get("type_key") == "AD08" and isinstance(x.get("id"), str)
                 and want & set(x.get("postal_codes") or [])), None)


def commune_info(c):
    """The official commune code (INSEE) and department name, from the government's geo API; None when the city cannot be matched.
    The commune is the one whose name matches and that carries one of the city's postal codes."""
    for pc in (c.get("postal_codes") or [])[:3]:
        try:
            url = "https://geo.api.gouv.fr/communes?" + urllib.parse.urlencode({"nom": c["name"], "codePostal": pc, "fields": "code,nom,departement", "limit": 5})
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "logement-run"}), timeout=15) as r:
                found = json.load(r)
        except Exception:
            continue
        for x in found if isinstance(found, list) else []:
            if isinstance(x, dict) and isinstance(x.get("code"), str) and slug(str(x.get("nom", ""))) == slug(c["name"]):
                return {"code": x["code"], "dept_name": str((x.get("departement") or {}).get("nom") or "")}
    return None


def bienici_zones(c):
    """Bien'ici's zone ids for the city (its own search suggestion service); empty when it cannot be found."""
    try:
        req = urllib.request.Request("https://res.bienici.com/suggest.json?q=" + urllib.parse.quote(c["name"]), headers={"User-Agent": "logement-run"})
        with urllib.request.urlopen(req, timeout=15) as r:
            found = json.load(r)
    except Exception:
        return []
    for x in found:
        if x.get("type") == "city" and (c.get("postal_codes") and set(x.get("postalCodes") or []) & set(c["postal_codes"])):
            return list(x.get("zoneIds") or [])
    return []


def _valid(c):
    return (isinstance(c, dict) and isinstance(c.get("key"), str) and isinstance(c.get("name"), str) and isinstance(c.get("dept"), str)
            and isinstance(c.get("postal_codes"), list) and c["postal_codes"] and isinstance(c.get("lat"), (int, float)) and isinstance(c.get("lng"), (int, float)))


def plan(profile, registry, wanted, zones_for=bienici_zones, pap_for=pap_place, place_for=seloger_place, commune_for=commune_info):
    """[(key, name, postal_codes, per-source overrides or None for the profile's own settings)] for the wanted cities.
    An entry is a key (a city whose options were verified in the registry) or a full city record, whose options are then built
    from the address patterns. Unusable entries are ignored; with nothing usable the run uses the profile's own settings, unchanged."""
    pap_on = bool(profile.get("sources", {}).get("pap", {}).get("enabled"))  # the lookup is one request: only when PAP is on
    srcs = profile.get("sources", {})
    place_on = bool(srcs.get("seloger", {}).get("enabled") or srcs.get("logicimmo", {}).get("enabled"))  # one request: only when one of the two is on
    commune_on = bool(srcs.get("avendrealouer", {}).get("enabled"))  # one request: only when AVendreALouer is on
    out, seen = [], set()
    for item in wanted or []:
        key = item if isinstance(item, str) else (item.get("key") if isinstance(item, dict) else None)
        if isinstance(item, dict) and key not in registry:  # a search result for a city the registry already knows (same name, same department) uses its verified entry
            known = slug(str(item.get("name", "")))
            if known in registry and str(registry[known].get("dept")) == str(item.get("dept")):
                key = known
        if key in seen or not isinstance(key, str):
            continue
        seen.add(key)
        if key in registry:
            c = registry[key]
            known = dict(c.get("sources", {}))
            pid = pap_for(c) if pap_on and "pap" not in known and c.get("dept") else None  # PAP was not part of the verified list
            if pid:
                known["pap"] = options_for(c, (), pid)["pap"]
            usable = bool(c.get("dept"))
            place = place_for(c) if place_on and usable and not ({"seloger", "logicimmo"} <= set(known)) else None
            commune = commune_for(c) if commune_on and usable and "avendrealouer" not in known else None
            if usable and (place or commune or "easylogement" not in known):
                built = options_for(c, (), None, place, commune)
                known = {**{k: built[k] for k in ("seloger", "logicimmo", "avendrealouer", "easylogement") if k in built}, **known}  # only these are added; the verified options win
            out.append((key, c["name"], list(c["postal_codes"]), known))
        elif _valid(item):
            out.append((key, item["name"], list(item["postal_codes"]), options_for(item, zones_for(item), pap_for(item) if pap_on else None, place_for(item) if place_on else None, commune_for(item) if commune_on else None)))
    return out or [(profile.get("default_key", "default"), profile.get("default_name", "Default search"), list(profile["areas"].get("allowed_postal_codes") or []), None)]


def desk_cities(env=None):
    """The cities chosen on the desk (None when it cannot be reached: the profile's own choice then applies)."""
    env = os.environ if env is None else env
    base, token = env.get("DESK_URL", "").rstrip("/"), env.get("PUSH_TOKEN", "")
    if not base or not token:
        return None
    req = urllib.request.Request(f"{base}/api/search", headers={"x-push-token": token, "User-Agent": "logement-run"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            cities = json.load(r).get("cities")
    except Exception:
        return None
    return [c for c in cities if isinstance(c, (str, dict))] if isinstance(cities, list) and cities else None

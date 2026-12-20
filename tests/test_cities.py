import io
import json

from factories import make_listing
from logement import cities, store
from logement.errors import Blocked
from logement.run import run

NOW = "2026-11-15T10:00:00+00:00"
REG = {"alpha": {"name": "Alpha", "postal_codes": ["69003"], "sources": {"bienici": {"zone_ids": ["-alpha"]}, "foncia": {"urls": ["https://x/alpha"]}, "leboncoin": {"city": "Alpha"}}},
       "grenoble": {"name": "Grenoble", "postal_codes": ["38000", "38100"], "sources": {"bienici": {"zone_ids": ["-80348"]}, "foncia": {"urls": ["https://x/gre"]}}}}


def only(profile, *names):
    for n, o in profile["sources"].items():
        o["enabled"] = n in names
    return profile


def test_plan_follows_the_wanted_order_ignores_unknown_cities_and_falls_back_to_the_profiles_own_settings(profile):
    none = cities.plan(profile, REG, None)
    assert [p[0] for p in none] == ["default"] and none[0][3] is None and none[0][2] == profile["areas"]["allowed_postal_codes"]
    two = cities.plan(profile, REG, ["grenoble", "atlantis", "alpha", "grenoble"])
    assert [p[0] for p in two] == ["grenoble", "alpha"] and two[0][3] == REG["grenoble"]["sources"]
    assert [p[0] for p in cities.plan(profile, REG, ["atlantis"])] == ["default"]
    named = {**profile, "default_key": "home", "default_name": "Home"}
    assert cities.plan(named, REG, None)[0][:2] == ("home", "Home")


def test_each_city_is_fetched_with_its_own_options_and_listings_know_their_city(profile):
    p = only(profile, "bienici", "foncia")
    seen = {"bienici": [], "foncia": []}

    def fetcher(name):
        def f(prof):
            o = prof["sources"][name]
            seen[name].append(o.get("zone_ids") or o.get("urls"))
            gre = "-80348" in str(o) or "gre" in str(o)
            return [make_listing(source=name, source_id=("g" if gre else "l") + name, postal_code="38000" if gre else "69003", rent_cc=500.0 if name == "bienici" else 600.0)]
        return f
    state = store.empty()
    res = run(p, state, NOW, fetchers={n: fetcher(n) for n in seen}, cities=["alpha", "grenoble"], registry=REG)
    assert seen == {"bienici": [["-alpha"], ["-80348"]], "foncia": [["https://x/alpha"], ["https://x/gre"]]}
    assert {l["city"] for e in state["listings"].values() for l in [e["listing"]]} == {"alpha", "grenoble"}
    assert res["report"]["bienici"] == {"status": "ok", "fetched": 2, "kept": 2}  # both cities' postcodes are allowed
    assert [c["key"] for c in res["cities"]] == ["alpha", "grenoble"] and res["cities"][1]["postal_codes"] == ["38000", "38100"]


def test_a_source_without_a_verified_option_for_a_city_is_skipped_there_and_one_failing_city_keeps_the_others(profile):
    p = only(profile, "leboncoin")  # the registry entry has no leboncoin option for Grenoble
    calls = []
    res = run(p, store.empty(), NOW, fetchers={"leboncoin": lambda prof: calls.append(1) or [make_listing()]}, cities=["alpha", "grenoble"], registry=REG)
    assert len(calls) == 1 and res["report"]["leboncoin"]["status"] == "ok"

    p = only(profile, "bienici")
    def flaky(prof):
        if "-80348" in str(prof["sources"]["bienici"]):
            raise Blocked("403")
        return [make_listing()]
    ok = run(p, store.empty(), NOW, fetchers={"bienici": flaky}, sleep=lambda s: None, cities=["alpha", "grenoble"], registry=REG)
    assert ok["report"]["bienici"]["status"] == "ok"
    both = run(p, store.empty(), NOW, fetchers={"bienici": lambda prof: (_ for _ in ()).throw(Blocked("403"))}, sleep=lambda s: None, cities=["alpha", "grenoble"], registry=REG)
    assert both["report"]["bienici"]["status"] == "blocked"


def test_desk_cities_reads_the_selection_and_never_raises(monkeypatch):
    env = {"DESK_URL": "https://desk.test", "PUSH_TOKEN": "t"}
    monkeypatch.setattr(cities.urllib.request, "urlopen", lambda req, timeout: io.BytesIO(json.dumps({"cities": ["lyon", "grenoble", 7]}).encode()))
    assert cities.desk_cities(env) == ["lyon", "grenoble"]
    monkeypatch.setattr(cities.urllib.request, "urlopen", lambda req, timeout: io.BytesIO(b'{"cities": []}'))
    assert cities.desk_cities(env) is None

    def boom(req, timeout):
        raise OSError("down")
    monkeypatch.setattr(cities.urllib.request, "urlopen", boom)
    assert cities.desk_cities(env) is None and cities.desk_cities({}) is None


ANGERS = {"key": "angers-49", "name": "Angers", "dept": "49", "postal_codes": ["49000", "49100"], "lat": 47.47, "lng": -0.55, "region": "pays-de-la-loire"}


def test_a_city_record_gets_every_sources_address_built_from_its_name_and_codes():
    o = cities.options_for(ANGERS, ["-1234"])
    assert o["foncia"]["urls"][0] == "https://fr.foncia.com/location/angers-49/appartement-meuble"
    assert o["paruvendu"]["urls"] == ["https://www.paruvendu.fr/immobilier/recherche/location/appartement/angers/",
                                      "https://www.paruvendu.fr/immobilier/recherche/location/appartement/angers-49000/"]
    assert o["immojeune"]["urls"][0].endswith("/logement-etudiant/angers-49.html") and o["studapart"]["urls"][0].endswith("/fr/location-studio-angers")
    assert o["lacartedescolocs"]["url"].endswith("/colocations/fr/pays-de-la-loire/angers") and o["bienici"] == {"zone_ids": ["-1234"]}
    assert o["leboncoin"] == {"city": "Angers", "lat": 47.47, "lng": -0.55, "radius_m": 9000}
    assert "bienici" not in cities.options_for(ANGERS) and "lacartedescolocs" not in cities.options_for({**ANGERS, "region": ""})
    assert cities.slug("Saint-Étienne") == "saint-etienne"


def test_plan_builds_a_city_that_is_not_in_the_registry_from_its_record(profile):
    p = cities.plan(profile, REG, [ANGERS, {"key": "broken"}, "atlantis"], zones_for=lambda c: ["-77"])
    assert [x[0] for x in p] == ["angers-49"] and p[0][2] == ["49000", "49100"] and p[0][3]["bienici"] == {"zone_ids": ["-77"]}
    assert cities.plan(profile, REG, [{**ANGERS, "key": "grenoble"}], zones_for=lambda c: [])[0][3] == REG["grenoble"]["sources"]  # verified options win


def test_the_run_reports_what_each_source_found_in_the_city(profile):
    p = only(profile, "bienici", "foncia", "paruvendu")
    p["areas"]["allowed_postal_codes"] = []
    def bienici(prof):
        return [make_listing(source="bienici", source_id="b", postal_code="49000", rent_cc=500.0), make_listing(source="bienici", source_id="c", postal_code="49100", rent_cc=710.0)]
    def foncia(prof):
        raise Blocked("403")
    reg = {"angers-49": {"name": "Angers", "postal_codes": ["49000", "49100"], "sources": {"bienici": {"zone_ids": ["-1"]}, "foncia": {"urls": ["u"]}, "paruvendu": {"urls": ["v"]}}}}
    res = run(p, store.empty(), NOW, fetchers={"bienici": bienici, "foncia": foncia, "paruvendu": lambda prof: []}, sleep=lambda s: None, cities=["angers-49"], registry=reg)
    src = res["cities"][0]["sources"]
    assert src["bienici"] == {"status": "ok", "fetched": 2, "kept": 2}
    assert src["foncia"] == {"status": "blocked", "fetched": 0, "kept": 0}
    assert src["paruvendu"] == {"status": "none", "fetched": 0, "kept": 0}


def test_a_listing_without_an_area_gets_the_city_that_was_searched(profile):
    p = only(profile, "paruvendu")
    p["areas"]["allowed_postal_codes"] = []
    reg = {"angers-49": {"name": "Angers", "postal_codes": ["49000"], "sources": {"paruvendu": {"urls": ["v"]}}}}
    state = store.empty()
    run(p, state, NOW, fetchers={"paruvendu": lambda prof: [make_listing(source="paruvendu", postal_code=None, district=None)]}, cities=["angers-49"], registry=reg)
    [e] = state["listings"].values()
    assert e["listing"]["district"] == "Angers" and e["listing"]["city"] == "angers-49"


def test_an_already_stored_listing_picks_up_its_city_and_district_when_seen_again(profile):
    p = only(profile, "paruvendu")
    p["areas"]["allowed_postal_codes"] = []
    reg = {"angers-49": {"name": "Angers", "postal_codes": ["49000"], "sources": {"paruvendu": {"urls": ["v"]}}}}
    state = store.empty()
    run(p, state, NOW, fetchers={"paruvendu": lambda prof: [make_listing(source="paruvendu", postal_code=None, district=None)]}, cities=["angers-49"], registry=reg)
    [e] = state["listings"].values()
    e["listing"]["district"] = None
    e["listing"]["city"] = None  # as stored before cities existed
    run(p, state, NOW, fetchers={"paruvendu": lambda prof: [make_listing(source="paruvendu", postal_code=None, district=None)]}, cities=["angers-49"], registry=reg)
    assert e["listing"]["district"] == "Angers" and e["listing"]["city"] == "angers-49"


def test_pap_gets_its_address_from_the_place_code_but_only_when_pap_is_on(profile):
    o = cities.options_for(ANGERS, (), 43584)
    assert o["pap"]["urls"] == ["https://www.pap.fr/annonce/location-appartement-meuble-angers-49-g43584", "https://www.pap.fr/annonce/location-appartement-angers-49-g43584"]
    assert "pap" not in cities.options_for(ANGERS) and "pap" not in cities.options_for(ANGERS, (), None)
    looked = []
    def lookup(c):
        looked.append(c["name"])
        return 7
    reg = {"grenoble": {**REG["grenoble"], "dept": "38", "lat": 45.18, "lng": 5.72}}
    p = cities.plan(profile, reg, [ANGERS, "grenoble"], pap_for=lookup, zones_for=lambda c: [])
    assert looked == [] and all("pap" not in x[3] for x in p)  # PAP is off in this profile: no lookup request
    profile["sources"]["pap"] = {"enabled": True}
    p = {x[0]: x[3] for x in cities.plan(profile, reg, [ANGERS, "grenoble"], pap_for=lookup, zones_for=lambda c: [])}
    assert p["angers-49"]["pap"]["urls"][0].endswith("-angers-49-g7") and p["grenoble"]["pap"]["urls"][1].endswith("-grenoble-38-g7")
    assert "foncia" in p["grenoble"] and p["grenoble"]["bienici"] == reg["grenoble"]["sources"]["bienici"]  # the verified options are kept
    assert cities.plan(profile, REG, [ANGERS], pap_for=lambda c: None, zones_for=lambda c: [])[0][3].get("pap") is None


def test_seloger_and_logicimmo_share_one_place_id_in_two_address_shapes():
    o = cities.options_for({**ANGERS, "name": "Nanterre", "dept": "92", "postal_codes": ["92000"]}, (), None, "AD08FR36622")
    assert o["seloger"]["urls"] == ["https://www.seloger.com/classified-search?distributionTypes=Rent&estateTypes=Apartment&locations=AD08FR36622"]
    assert o["logicimmo"]["paths"] == ["piece-1/nanterre-92000/ad08fr36622", "piece-2/nanterre-92000/ad08fr36622"]
    assert "seloger" not in cities.options_for(ANGERS) and "logicimmo" not in cities.options_for(ANGERS, (), None, None)


def _suggest(monkeypatch, answer):
    import io
    import json as _json

    class R(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False
    seen = []

    def fake(req, timeout=0):
        seen.append(_json.loads(req.data) if req.data else req.full_url)
        if isinstance(answer, Exception):
            raise answer
        return R(_json.dumps(answer).encode())
    monkeypatch.setattr(cities.urllib.request, "urlopen", fake)
    return seen


def test_seloger_place_picks_the_city_that_shares_a_postal_code(monkeypatch):
    found = [{"id": "AD08RE11", "type_key": "AD08", "postal_codes": ["97400"]}, {"id": "AD08FR36650", "type_key": "AD08", "postal_codes": ["93450"]},
             {"id": "AD08FR37125", "type_key": "AD08", "postal_codes": ["93200", "93210"]}]
    seen = _suggest(monkeypatch, found)
    assert cities.seloger_place({"name": "Saint-Denis", "postal_codes": ["93200"]}) == "AD08FR37125"  # not the Reunion one, not the neighbour
    assert seen[0]["text"] == "Saint-Denis" and seen[0]["placeTypes"] == ["AD08"]
    assert cities.seloger_place({"name": "Saint-Denis", "postal_codes": ["12345"]}) is None  # nothing shares a postcode: no guess
    assert cities.seloger_place({"name": "X", "postal_codes": []}) is None
    _suggest(monkeypatch, OSError("down"))
    assert cities.seloger_place({"name": "Saint-Denis", "postal_codes": ["93200"]}) is None  # the lookup failing never breaks the run


def test_the_place_lookup_runs_only_when_seloger_or_logicimmo_is_on(profile):
    looked = []

    def lookup(c):
        looked.append(c["name"])
        return "AD08FR1"
    reg = {"grenoble": {**REG["grenoble"], "dept": "38", "lat": 45.18, "lng": 5.72}}
    base = lambda: {x[0]: x[3] for x in cities.plan(profile, reg, [ANGERS, "grenoble"], place_for=lookup, pap_for=lambda c: None, zones_for=lambda c: [])}
    profile["sources"]["seloger"] = {"enabled": False}
    profile["sources"]["logicimmo"] = {"enabled": False}
    p = base()
    assert looked == [] and "seloger" not in p["angers-49"] and "seloger" not in p["grenoble"]
    profile["sources"]["logicimmo"] = {"enabled": True}
    p = base()
    assert looked == ["Angers", "Grenoble"] and p["angers-49"]["seloger"]["urls"][0].endswith("locations=AD08FR1")
    assert p["grenoble"]["logicimmo"]["paths"][0] == "piece-1/grenoble-" + reg["grenoble"]["postal_codes"][0] + "/ad08fr1" and "foncia" in p["grenoble"]  # verified options kept


def test_easylogement_and_avendrealouer_addresses_from_the_city_name_and_commune_code():
    nanterre = {**ANGERS, "name": "Nanterre", "dept": "92", "postal_codes": ["92000"]}
    o = cities.options_for(nanterre, (), None, None, {"code": "92050", "dept_name": "Hauts-de-Seine"})
    assert o["easylogement"]["urls"] == ["https://easylogement.fr/location/nanterre"]
    assert o["avendrealouer"]["urls"] == ["https://www.avendrealouer.fr/location/hauts-de-seine/nanterre/loc-4-92050"]
    assert "avendrealouer" not in cities.options_for(nanterre) and "easylogement" in cities.options_for(nanterre)  # no commune code, no guess


def test_commune_info_matches_name_and_postal_code(monkeypatch):
    seen = _suggest(monkeypatch, [{"code": "93066", "nom": "Saint-Denis", "departement": {"code": "93", "nom": "Seine-Saint-Denis"}}])
    assert cities.commune_info({"name": "Saint-Denis", "postal_codes": ["93200"]}) == {"code": "93066", "dept_name": "Seine-Saint-Denis"}
    _suggest(monkeypatch, [{"code": "93001", "nom": "Aubervilliers", "departement": {"nom": "Seine-Saint-Denis"}}])
    assert cities.commune_info({"name": "Saint-Denis", "postal_codes": ["93200"]}) is None  # a different commune: no guess
    _suggest(monkeypatch, OSError("down"))
    assert cities.commune_info({"name": "Saint-Denis", "postal_codes": ["93200"]}) is None
    assert cities.commune_info({"name": "X", "postal_codes": []}) is None


def test_the_commune_lookup_runs_only_when_avendrealouer_is_on(profile):
    looked = []

    def lookup(c):
        looked.append(c["name"])
        return {"code": "49007", "dept_name": "Maine-et-Loire"}
    run_plan = lambda: cities.plan(profile, {}, [ANGERS], commune_for=lookup, place_for=lambda c: None, pap_for=lambda c: None, zones_for=lambda c: [])[0][3]
    profile["sources"]["avendrealouer"] = {"enabled": False}
    assert "avendrealouer" not in run_plan() and looked == []
    profile["sources"]["avendrealouer"] = {"enabled": True}
    assert run_plan()["avendrealouer"]["urls"] == ["https://www.avendrealouer.fr/location/maine-et-loire/angers/loc-4-49007"] and looked == ["Angers"]


def test_pap_place_matches_the_department_or_a_postal_code_in_brackets(monkeypatch):
    monkeypatch.setattr(cities, "_pap_suggestions", lambda name: [{"id": 1, "name": "Nanterre (92000)"}, {"id": 2, "name": "Nanterre (99)"}])
    assert cities.pap_place({"name": "Nanterre", "dept": "92", "postal_codes": ["92000"]}) == 1
    monkeypatch.setattr(cities, "_pap_suggestions", lambda name: [{"id": 7, "name": "Angers (49)"}, {"id": 8, "name": "Angers (49100)"}])
    assert cities.pap_place({"name": "Angers", "dept": "49", "postal_codes": ["49000", "49100"]}) == 7
    monkeypatch.setattr(cities, "_pap_suggestions", lambda name: [{"id": 3, "name": "Nanterre (12000)"}, {"id": 4, "name": "Saint-Nanterre (92)"}])
    assert cities.pap_place({"name": "Nanterre", "dept": "92", "postal_codes": ["92000"]}) is None  # wrong place, other city: no guess

    def boom(name):
        raise OSError("blocked")
    monkeypatch.setattr(cities, "_pap_suggestions", boom)
    assert cities.pap_place({"name": "Nanterre", "dept": "92", "postal_codes": ["92000"]}) is None


def test_a_search_result_for_a_city_in_the_registry_uses_its_verified_entry(profile):
    reg = {"alpha": {"name": "Alpha", "dept": "69", "lat": 45.0, "lng": 4.0, "postal_codes": ["69003"], "sources": {"foncia": {"urls": ["https://x/alpha"]}}}}
    rec = {"key": "alpha-69", "name": "Alpha", "dept": "69", "postal_codes": ["69003"], "lat": 45.0, "lng": 4.0}
    out = cities.plan(profile, reg, [rec], zones_for=lambda c: [], pap_for=lambda c: None, place_for=lambda c: None, commune_for=lambda c: None)
    assert [p[0] for p in out] == ["alpha"] and out[0][3]["foncia"] == {"urls": ["https://x/alpha"]}
    other = {**rec, "dept": "13"}  # the same name in another department is a different place
    out = cities.plan(profile, reg, [other], zones_for=lambda c: [], pap_for=lambda c: None, place_for=lambda c: None, commune_for=lambda c: None)
    assert [p[0] for p in out] == ["alpha-69"]

import json

import pytest

from logement.errors import DriftError
from logement.sources import studapart
from logement.sources.studapart import parse_item, parse_response

PROPERTY = {
    "ad_type": "property", "lessorType": "owner", "distinctId": "a59f", "ownerName": "etienne", "title": "Studio TOUT INCLUS Part-Dieu",
    "rentWithExpensesAmount": 590, "propertySurface": 28, "roomsCount": 1, "isFurnished": True, "address": "51 Rue Leon Jouhaux",
    "city": "Lyon", "zipcode": "69003", "createdAt": 1783423816, "description": "Beau studio\r\n  lumineux",
    "canonicalUrls": {"fr": "/fr/logement-Lyon/Studio-de-28m2/property/a59f"},
    "media": json.dumps([{"filesystem": "property_images", "key": "x.jpg"}, {"filesystem": "property_images", "key": "y.jpg", "final_url": json.dumps({"property_images_small": "https://m/s.jpg", "property_images_large": "https://m/l.jpg"})}]),
}
RESIDENCE = {
    "ad_type": "residence", "distinctId": "residence_626", "residenceName": "UXCO Oxygene", "ownerName": "UXCO Oxygene", "rentWithExpensesAmount": 710,
    "propertySurface": 24, "roomsCount": 1, "isFurnished": True, "address": "3 Rue Bechevelin, 69007 Lyon, France", "city": "Lyon", "createdAt": 1650543877,
    "canonicalUrls": {"fr": "/fr/logement-Lyon/UXCO-Oxygene/residence/626"},
    "media": [{"filesystem": "residence_images", "key": "r.jpg", "final_url": json.dumps({"residence_images_large": "https://media.studapart.com/residence_images_large/r.jpg"})}],
}


def test_private_property():
    l = parse_item(PROPERTY, 3)
    assert (l.source, l.source_id, l.rent_cc, l.surface_m2, l.rooms, l.furnished) == ("studapart", "a59f", 590, 28, 1, True)
    assert l.url == "https://www.studapart.com/fr/logement-Lyon/Studio-de-28m2/property/a59f"
    assert l.district == "Lyon 3e" and l.postal_code == "69003" and l.poster == "particulier" and l.poster_name is None  # a private person's name is never kept
    assert l.published_at.startswith("2026-07-07") and l.description == "Beau studio lumineux"
    assert l.photos == ["https://media.studapart.com/property_images_large/x.jpg", "https://m/l.jpg"]


def test_residence_unit_is_an_agency_listing_with_postal_code_from_the_address():
    l = parse_item(RESIDENCE, 3)
    assert l.poster == "agence" and l.poster_name == "UXCO Oxygene" and l.tags == ["residence"] and l.published_at is None
    assert l.postal_code == "69007" and l.district == "Lyon 7e" and l.photos == ["https://media.studapart.com/residence_images_large/r.jpg"]


def test_items_without_rent_or_url_are_dropped_and_response_is_tolerant():
    assert parse_item({**PROPERTY, "rentWithExpensesAmount": None}, 3) is None
    assert parse_item({**PROPERTY, "canonicalUrls": {}}, 3) is None
    assert [l.source_id for l in parse_response({"results": [PROPERTY, RESIDENCE, {}]}, 3)] == ["a59f", "residence_626"]
    assert parse_response(None, 3) == [] and parse_response({}, 3) == []


def profile():
    return {"max_photos": 3, "sources": {"studapart": {"urls": ["https://x/a", "https://x/b"]}}}


def test_fetch_merges_pages_and_urls_without_duplicates(monkeypatch):
    monkeypatch.setattr(studapart, "_load", lambda url, scrolls, launch: [{"results": [PROPERTY]}, {"results": [PROPERTY, RESIDENCE]}])
    assert [l.source_id for l in studapart.fetch(profile())] == ["a59f", "residence_626"]


def test_a_page_that_makes_no_listing_request_is_reported_as_drift(monkeypatch):
    monkeypatch.setattr(studapart, "_load", lambda url, scrolls, launch: [])
    with pytest.raises(DriftError):
        studapart.fetch(profile())


# ---- the direct search API (no browser) ----

def _tags(o):
    if isinstance(o, dict):
        for k, v in o.items():
            if k == "terms" and isinstance(v, dict) and any(str(t).startswith("search-") for t in v.get("tags", [])):
                yield v["tags"]
            else:
                yield from _tags(v)
    elif isinstance(o, list):
        for x in o:
            yield from _tags(x)


def _stamps(o):
    if isinstance(o, dict):
        for k, v in o.items():
            if k in ("availabilities.start", "availabilities.end") and isinstance(v, dict):
                yield from (v[x] for x in ("gte", "lte", "origin") if x in v)
            elif k == "boost" and isinstance(v, dict) and "gte" in v:
                yield v["gte"]
            elif k == "origin" and isinstance(v, int):
                yield v
            else:
                yield from _stamps(v)
    elif isinstance(o, list):
        for x in o:
            yield from _stamps(x)


def test_body_uses_the_city_slug_as_its_only_tag_and_the_requested_page():
    for kind in ("studio", "appartement"):
        b = studapart.build_body(kind, "angers", 3, now=1_800_000_000)
        tags = list(_tags(b["data"]))
        assert tags and all(t == ["search-angers"] for t in tags)
        assert b["filters"]["page"] == 3 and b["raw"] is True and b["isOpenSearch"] is True


def test_cities_the_site_tags_by_postcode_get_their_postcodes():
    lyon = {t for ts in _tags(studapart.build_body("studio", "lyon", 1)["data"]) for t in ts}
    assert lyon == {f"search-690{n:02d}" for n in range(10)}
    paris = {t for ts in _tags(studapart.build_body("appartement", "paris", 1)["data"]) for t in ts}
    assert len(paris) == 22 and "search-75116" in paris and "search-75020" in paris
    assert len({t for ts in _tags(studapart.build_body("studio", "marseille", 1)["data"]) for t in ts}) == 17


def test_time_windows_are_rebuilt_from_the_clock():
    now = 1_800_000_123
    stamps = set(_stamps(studapart.build_body("studio", "lyon", 1, now=now)["data"]))
    today = now - now % 86400
    assert stamps == {today, today + 60 * 86400, now, now - 7 * 86400}


def test_building_a_body_does_not_change_the_stored_template():
    studapart.build_body("studio", "angers", 2, now=1_800_000_000)
    assert {t for ts in _tags(studapart.build_body("studio", "lyon", 1)["data"]) for t in ts} == {f"search-690{n:02d}" for n in range(10)}


def api_profile():
    return {"max_photos": 3, "sources": {"studapart": {"urls": ["https://www.studapart.com/fr/location-studio-angers", "https://www.studapart.com/fr/location-appartement-angers"], "scrolls": 3}}}


def test_fetch_pages_through_the_api_until_the_last_page(monkeypatch):
    monkeypatch.setattr(studapart, "SLEEP", lambda s: None)
    sent = []

    def post(body):
        sent.append((body["filters"]["page"], next(_tags(body["data"]))))
        page = body["filters"]["page"]
        return {"results": [{**PROPERTY, "distinctId": f"p{page}"}], "isLastPage": page == 2}

    monkeypatch.setattr(studapart, "_post", post)
    monkeypatch.setattr(studapart, "_load", lambda *a: pytest.fail("the browser must not open when the API works"))
    assert [l.source_id for l in studapart.fetch(api_profile())] == ["p1", "p2"]
    assert sent == [(1, ["search-angers"]), (2, ["search-angers"])] * 2


def test_the_page_cap_stops_paging(monkeypatch):
    monkeypatch.setattr(studapart, "SLEEP", lambda s: None)
    n = []
    monkeypatch.setattr(studapart, "_post", lambda body: n.append(1) or {"results": [PROPERTY], "isLastPage": False})
    studapart._api_answers("studio", "angers", 3)
    assert len(n) == 3


def test_a_city_with_no_listings_is_an_empty_answer_not_a_failure(monkeypatch):
    monkeypatch.setattr(studapart, "_post", lambda body: {"results": [], "isLastPage": True})
    monkeypatch.setattr(studapart, "_load", lambda *a: pytest.fail("no browser for an empty city"))
    assert studapart.fetch(api_profile()) == []


def test_a_failing_api_falls_back_to_the_browser(monkeypatch):
    def boom(body):
        raise studapart.Blocked("HTTP 403")

    monkeypatch.setattr(studapart, "_post", boom)
    monkeypatch.setattr(studapart, "_load", lambda url, scrolls, launch: [{"results": [PROPERTY]}])
    assert [l.source_id for l in studapart.fetch(api_profile())] == ["a59f"]


def test_when_the_browser_is_missing_too_the_apis_own_failure_is_reported(monkeypatch):
    def boom(body):
        raise studapart.Blocked("HTTP 403")

    def no_chrome(*a):
        raise RuntimeError("Executable doesn't exist")

    monkeypatch.setattr(studapart, "_post", boom)
    monkeypatch.setattr(studapart, "_load", no_chrome)
    with pytest.raises(studapart.Blocked):
        studapart.fetch(api_profile())


def test_an_answer_without_a_results_list_is_drift(monkeypatch):
    monkeypatch.setattr(studapart, "_post", lambda body: {"unexpected": True})
    monkeypatch.setattr(studapart, "_load", lambda *a: (_ for _ in ()).throw(RuntimeError("no chrome")))
    with pytest.raises(DriftError):
        studapart.fetch(api_profile())

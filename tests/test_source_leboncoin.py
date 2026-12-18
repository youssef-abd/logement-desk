import json
from types import SimpleNamespace as NS

from logement.sources.leboncoin import parse_ad


def fake_ad(attrs=None, **over):
    a = {"furnished": "1", "square": "25", "rooms": "1", "real_estate_type": "2",
         "charges_included": "1", "monthly_charges": "40"}
    a.update(attrs or {})
    base = dict(
        id=123, url="https://www.leboncoin.fr/ad/locations/123", subject="T1 proche campus", price=506.0,
        first_publication_date="2026-11-15 12:13:07", body="Studio meuble", images=["u1", "u2", "u3"],
        location=NS(city="City", zipcode="69100"), raw={"owner": {"type": "private"}},
        attributes={k: NS(value=v) for k, v in a.items()},
    )
    base.update(over)
    return NS(**base)


def test_parse_maps_fields():
    l = parse_ad(fake_ad(), max_photos=2)
    assert l.source == "leboncoin" and l.source_id == "123"
    assert l.url == "https://www.leboncoin.fr/ad/locations/123"
    assert (l.rent_cc, l.charges, l.surface_m2, l.rooms) == (506.0, 40.0, 25.0, 1)
    assert l.furnished is True and l.poster == "particulier"
    assert l.district == "City 69100" and l.postal_code == "69100"
    assert l.published_at == "2026-11-15 12:13:07" and l.description == "Studio meuble"
    assert l.photos == ["u1", "u2"]


def test_charges_not_included_are_added_to_the_rent():
    l = parse_ad(fake_ad({"charges_included": "2", "monthly_charges": "40"}), max_photos=6)
    assert l.rent_cc == 546.0 and l.charges == 40.0


def test_furnished_values_and_missing_attributes():
    assert parse_ad(fake_ad({"furnished": "2"}), 6).furnished is False
    ad = fake_ad()
    del ad.attributes["furnished"]
    del ad.attributes["rooms"]
    del ad.attributes["monthly_charges"]
    l = parse_ad(ad, 6)
    assert l.furnished is None and l.rooms is None and l.charges is None and l.rent_cc == 506.0


def test_professional_owner_is_an_agency():
    assert parse_ad(fake_ad(raw={"owner": {"type": "pro"}}), 6).poster == "agence"
    assert parse_ad(fake_ad(raw={}), 6).poster is None


def test_charges_are_not_added_when_the_included_attribute_is_missing():
    ad = fake_ad({"monthly_charges": "40"})
    del ad.attributes["charges_included"]
    assert parse_ad(ad, max_photos=6).rent_cc == 506.0


# ---- fetch_via_browser: the real Chrome path for a machine whose own IP is not datacenter-flagged ----

import pytest

from logement import errors
from logement.sources import leboncoin


def raw_ad(ident, **over):
    base = {
        "list_id": ident, "url": f"https://www.leboncoin.fr/ad/locations/{ident}", "subject": "Studio meuble",
        "price_cents": 55000, "first_publication_date": "2026-12-18 10:00:00", "body": "Beau studio",
        "images": {"urls_large": ["https://img/1.jpg"]},
        "location": {"city": "Lyon", "zipcode": "69003"},
        "attributes": [{"key": "furnished", "value": "1"}, {"key": "square", "value": "22"}, {"key": "rooms", "value": "1"}],
        "owner": {"type": "private"},
    }
    base.update(over)
    return base


class FakePage:
    def __init__(self, goto_status=200, html="<html></html>", answers=None, raise_on_evaluate=None):
        self.goto_status, self.html, self.answers = goto_status, html, list(answers or [])
        self.raise_on_evaluate, self.closed, self.evaluated = raise_on_evaluate, False, []

    def goto(self, url, wait_until=None, timeout=None):
        return NS(status=self.goto_status) if self.goto_status is not None else None

    def content(self):
        return self.html

    def evaluate(self, script, body):
        self.evaluated.append(body)
        if self.raise_on_evaluate:
            raise self.raise_on_evaluate
        return self.answers.pop(0) if self.answers else {"status": 200, "text": '{"ads": []}'}

    def close(self):
        self.closed = True


class FakeContext:
    def __init__(self, page):
        self._page = page

    def new_page(self):
        return self._page

    def cookies(self, url):
        return [{"name": "datadome", "value": "abc"}]


class FakeBrowser:
    def __init__(self, page):
        self.contexts = [FakeContext(page)]


def answer(*ads):
    import json as _json
    return {"status": 200, "text": _json.dumps({"ads": list(ads)})}


def profile(deep=False):
    return {"max_photos": 3, "deep": deep, "min_surface_m2": 9, "max_rent_cc": 700, "near_miss_margin": 50, "furnished": "required",
            "sources": {"leboncoin": {"city": "Lyon", "lat": 45.764, "lng": 4.8357, "radius_m": 9000, "limit": 35, "deep_pages": 3}}}


def test_fetch_via_browser_parses_real_shaped_ads_through_the_real_lbc_library():
    page = FakePage(answers=[answer(raw_ad("1"), raw_ad("2"))])
    out = leboncoin.fetch_via_browser(profile(), lambda: FakeBrowser(page))
    assert [l.source_id for l in out] == ["1", "2"]
    assert out[0].rent_cc == 550.0 and out[0].surface_m2 == 22.0 and out[0].furnished is True and out[0].poster == "particulier"
    assert page.closed is True
    assert page.evaluated[0]["filters"]["location"]["locations"][0] == {"locationType": "area", "lat": 45.764, "lng": 4.8357, "radius": 9000, "city": "Lyon"}


def test_a_challenge_on_page_load_is_blocked_before_any_search_call():
    page = FakePage(goto_status=403)
    with pytest.raises(errors.Blocked):
        leboncoin.fetch_via_browser(profile(), lambda: FakeBrowser(page))
    assert page.evaluated == []  # never tried the in-page fetch against a page that never loaded


def test_a_datadome_interstitial_with_http_200_is_also_blocked():
    page = FakePage(goto_status=200, html="<iframe src='https://geo.captcha-delivery.com/x'></iframe>")
    with pytest.raises(errors.Blocked):
        leboncoin.fetch_via_browser(profile(), lambda: FakeBrowser(page))


def test_light_run_reads_one_page_deep_run_pages_until_a_page_adds_nothing():
    page = FakePage(answers=[answer(raw_ad("1"))])
    assert len(leboncoin.fetch_via_browser(profile(deep=False), lambda: FakeBrowser(page))) == 1
    assert len(page.evaluated) == 1

    page = FakePage(answers=[answer(raw_ad("1")), answer(raw_ad("2")), answer()])
    leboncoin.SLEEP = lambda s: None
    out = leboncoin.fetch_via_browser(profile(deep=True), lambda: FakeBrowser(page))
    assert [l.source_id for l in out] == ["1", "2"] and len(page.evaluated) == 3


def test_the_search_call_itself_blocked_on_the_first_page_raises_but_later_pages_keep_what_was_read():
    page = FakePage(answers=[{"status": 403, "text": ""}])
    with pytest.raises(errors.Blocked):
        leboncoin.fetch_via_browser(profile(), lambda: FakeBrowser(page))

    page = FakePage(answers=[answer(raw_ad("1")), {"status": 403, "text": ""}])
    leboncoin.SLEEP = lambda s: None
    out = leboncoin.fetch_via_browser(profile(deep=True), lambda: FakeBrowser(page))
    assert [l.source_id for l in out] == ["1"]


def test_a_changed_response_shape_is_reported_as_drift_not_silently_zero():
    page = FakePage(answers=[{"status": 200, "text": '{"no_ads_key": true}'}])
    with pytest.raises(errors.DriftError):
        leboncoin.fetch_via_browser(profile(), lambda: FakeBrowser(page))
    page = FakePage(answers=[{"status": 200, "text": "not json"}])
    with pytest.raises(errors.DriftError):
        leboncoin.fetch_via_browser(profile(), lambda: FakeBrowser(page))


# ---- cookie cache: a fast path that skips Chrome when the last cookie still works ----

def test_cached_cookie_path_never_touches_the_browser_when_it_still_works(tmp_path, monkeypatch):
    cookie_path = tmp_path / "cookie.json"
    cookie_path.write_text(json.dumps({"cookie": "datadome=abc"}))
    calls = []

    def fake_fetch(cookie, prof):
        calls.append(cookie)
        import lbc
        return [leboncoin.parse_ad(lbc.Ad._build(raw_ad("1"), client=None), 3)]
    monkeypatch.setattr(leboncoin, "fetch_with_cached_cookie", fake_fetch)

    def must_not_launch():
        pytest.fail("Chrome must not launch while the cached cookie still works")
    out = leboncoin.fetch_fast(profile(), must_not_launch, str(cookie_path))
    assert [l.source_id for l in out] == ["1"] and calls == ["datadome=abc"]


def test_a_missing_or_expired_cookie_falls_back_to_the_browser_and_saves_a_fresh_one(tmp_path, monkeypatch):
    cookie_path = tmp_path / "cookie.json"  # does not exist yet: no cached cookie at all

    def always_blocked(cookie, prof):
        raise errors.Blocked("datadome")
    monkeypatch.setattr(leboncoin, "fetch_with_cached_cookie", always_blocked)
    page = FakePage(answers=[answer(raw_ad("1"))])
    out = leboncoin.fetch_fast(profile(), lambda: FakeBrowser(page), str(cookie_path))
    assert [l.source_id for l in out] == ["1"]
    assert json.loads(cookie_path.read_text())["cookie"]  # fetch_via_browser's save_cookie wrote a fresh one

    cookie_path.write_text(json.dumps({"cookie": "stale"}))  # now a cookie exists but DataDome no longer accepts it
    page2 = FakePage(answers=[answer(raw_ad("2"))])
    out2 = leboncoin.fetch_fast(profile(), lambda: FakeBrowser(page2), str(cookie_path))
    assert [l.source_id for l in out2] == ["2"]


def test_fetch_via_browser_saves_the_cookie_it_earned_only_when_asked_to():
    page = FakePage(answers=[answer(raw_ad("1"))])
    saved = []
    leboncoin.fetch_via_browser(profile(), lambda: FakeBrowser(page), save_cookie=saved.append)
    assert saved == ["datadome=abc"]  # FakeContext.cookies() below returns this fixed cookie
    page2 = FakePage(answers=[answer(raw_ad("1"))])
    leboncoin.fetch_via_browser(profile(), lambda: FakeBrowser(page2))  # no save_cookie given: must not raise


# ---- fetch(): the cloud run's normal entry point now tries a cookie shared from the PC first ----

def test_fetch_uses_the_shared_cookie_when_present_and_never_touches_the_plain_client(monkeypatch):
    monkeypatch.setenv("LBC_COOKIE", "datadome=shared")
    seen = []
    monkeypatch.setattr(leboncoin, "fetch_with_cached_cookie", lambda cookie, prof: seen.append(cookie) or ["x"])
    monkeypatch.setattr(leboncoin, "_fetch_plain", lambda prof: pytest.fail("the plain client must not run while the shared cookie works"))
    assert leboncoin.fetch(profile()) == ["x"] and seen == ["datadome=shared"]


def test_fetch_falls_back_to_the_plain_client_when_the_shared_cookie_is_stale_or_absent(monkeypatch):
    monkeypatch.setenv("LBC_COOKIE", "datadome=stale")
    def blocked(cookie, prof):
        raise errors.Blocked("datadome")
    monkeypatch.setattr(leboncoin, "fetch_with_cached_cookie", blocked)
    monkeypatch.setattr(leboncoin, "_fetch_plain", lambda prof: ["fallback"])
    assert leboncoin.fetch(profile()) == ["fallback"]

    monkeypatch.delenv("LBC_COOKIE", raising=False)  # no secret shared yet at all
    monkeypatch.setattr(leboncoin, "fetch_with_cached_cookie", lambda cookie, prof: pytest.fail("no cookie to try"))
    assert leboncoin.fetch(profile()) == ["fallback"]

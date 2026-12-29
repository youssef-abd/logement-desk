import json

import pytest

from logement.errors import Blocked, DriftError
from logement.sources import logicimmo
from logement.sources.logicimmo import parse_html


def card(ident, price=700, private=False, text="Beau studio meublé", city="Lyon 2ème arrondissement"):
    return {
        "url": f"https://www.logic-immo.com/detail-annonce/location/x/{ident}",
        "location": {"address": {"city": city, "zipCode": "69002"}},
        "mainDescription": {"headline": "Location appartement 1 pièce", "description": text},
        "provider": {"isPrivateOwner": private, "intermediaryCard": {"title": "OXIA Lyon"}},
        "metadata": {"creationDate": "2026-11-21T09:03:00Z"},
        "gallery": {"images": [{"url": "https://cdn/1.jpg"}, {"url": "https://cdn/2.jpg"}]},
        "rawData": {"price": price, "surface": {"main": 25.18}, "nbroom": 1, "providerzipcode": "69002", "providercity": "Lyon"},
    }


def page(cards, order=None, suggested=()):
    data = {"data": {"classified-serp-data": {"classifiedsData": cards, "classifieds": order if order is not None else list(cards), "suggestedClassifieds": list(suggested), "page": 1, "totalCount": 344}}}
    return f'<html><script>window["__UFRN_FETCHER__"]=JSON.parse({json.dumps(json.dumps(data))})</script></html>'


def test_parse_reads_the_embedded_listings():
    [l] = parse_html(page({"A1": card("A1")}), 3)
    assert (l.source, l.source_id, l.rent_cc, l.surface_m2, l.rooms) == ("logicimmo", "A1", 700, 25.18, 1)
    assert l.district == "Lyon 2e" and l.postal_code == "69002" and l.furnished is True
    assert l.poster == "agence" and l.poster_name == "OXIA Lyon" and l.published_at == "2026-11-21T09:03:00Z"
    assert l.photos == ["https://cdn/1.jpg", "https://cdn/2.jpg"] and l.url.endswith("/A1")


def test_parse_private_owner_unknown_furnished_and_skips_suggestions_and_unpriced():
    cards = {"A1": card("A1", private=True, text="Studio lumineux"), "A2": card("A2", price=None), "S1": card("S1")}
    ls = parse_html(page(cards, order=["A1", "A2"], suggested=["S1"]), 3)
    assert [l.source_id for l in ls] == ["A1"]
    assert ls[0].poster == "particulier" and ls[0].poster_name is None and ls[0].furnished is None
    assert parse_html(page({"A1": card("A1", text="Studio non meublé")}), 3)[0].furnished is False


def test_pages_without_the_data_or_with_another_shape_are_drift():
    with pytest.raises(DriftError):
        parse_html("<html>nothing here</html>", 3)
    with pytest.raises(DriftError):
        parse_html('<script>window["__UFRN_FETCHER__"]=JSON.parse("{\\"data\\":{}}")</script>', 3)


def profile(deep):
    return {"max_photos": 3, "deep": deep, "sources": {"logicimmo": {"light_count": 1, "paths": ["a", "b", "c"]}}}


def test_light_run_reads_the_first_searches_only_and_deep_reads_all_without_duplicates(monkeypatch):
    monkeypatch.delenv("LOGICIMMO_COOKIE", raising=False)  # no cookie shared: exercise the plain fallback
    monkeypatch.setattr(logicimmo, "fetch_with_browser", lambda prof: logicimmo._fetch_plain(prof))  # the deep browser step, stood in by the plain walk
    calls = []
    monkeypatch.setattr(logicimmo, "_get_plain", lambda u: calls.append(u) or page({"A1": card("A1")}))
    monkeypatch.setattr(logicimmo, "SLEEP", lambda s: None)
    assert len(logicimmo.fetch(profile(False))) == 1 and calls == [logicimmo.BASE + "a"]
    calls.clear()
    assert len(logicimmo.fetch(profile(True))) == 1 and len(calls) == 3


def test_blocked_first_page_raises_but_a_later_block_keeps_what_was_read(monkeypatch):
    monkeypatch.delenv("LOGICIMMO_COOKIE", raising=False)
    monkeypatch.setattr(logicimmo, "fetch_with_browser", lambda prof: logicimmo._fetch_plain(prof))

    def always(u):
        raise Blocked("403")
    monkeypatch.setattr(logicimmo, "_get_plain", always)
    with pytest.raises(Blocked):
        logicimmo.fetch(profile(True))

    def later(u):
        if u.endswith("b"):
            raise Blocked("403")
        return page({"A1": card("A1")})
    monkeypatch.setattr(logicimmo, "_get_plain", later)
    monkeypatch.setattr(logicimmo, "SLEEP", lambda s: None)
    assert len(logicimmo.fetch(profile(True))) == 1


def test_fetch_uses_the_shared_cookie_when_present_and_never_touches_the_plain_client(monkeypatch):
    monkeypatch.setenv("LOGICIMMO_COOKIE", "datadome=shared")
    seen = []
    monkeypatch.setattr(logicimmo, "fetch_with_cached_cookie", lambda cookie, prof: seen.append(cookie) or ["x"])
    monkeypatch.setattr(logicimmo, "_fetch_plain", lambda prof: pytest.fail("the plain client must not run while the shared cookie works"))
    assert logicimmo.fetch(profile(True)) == ["x"] and seen == ["datadome=shared"]


def test_fetch_falls_back_to_the_plain_client_when_the_shared_cookie_is_stale_or_absent(monkeypatch):
    monkeypatch.setenv("LOGICIMMO_COOKIE", "datadome=stale")
    monkeypatch.setattr(logicimmo, "fetch_with_cached_cookie", lambda cookie, prof: (_ for _ in ()).throw(Blocked("datadome")))
    monkeypatch.setattr(logicimmo, "_fetch_plain", lambda prof: ["fallback"])
    monkeypatch.setattr(logicimmo, "fetch_with_browser", lambda prof: pytest.fail("light run: no browser"))
    assert logicimmo.fetch(profile(False)) == ["fallback"]

    monkeypatch.delenv("LOGICIMMO_COOKIE", raising=False)
    monkeypatch.setattr(logicimmo, "fetch_with_cached_cookie", lambda cookie, prof: pytest.fail("no cookie to try"))
    assert logicimmo.fetch(profile(False)) == ["fallback"]


def test_a_deep_run_without_a_working_cookie_loads_the_pages_with_the_headed_browser(monkeypatch):
    monkeypatch.setattr(logicimmo, "_fetch_plain", lambda prof: pytest.fail("deep run uses the browser"))
    monkeypatch.setattr(logicimmo, "fetch_with_browser", lambda prof: ["from-browser"])
    monkeypatch.delenv("LOGICIMMO_COOKIE", raising=False)
    assert logicimmo.fetch(profile(True)) == ["from-browser"]
    monkeypatch.setenv("LOGICIMMO_COOKIE", "datadome=stale")
    monkeypatch.setattr(logicimmo, "fetch_with_cached_cookie", lambda cookie, prof: (_ for _ in ()).throw(Blocked("datadome")))
    assert logicimmo.fetch(profile(True)) == ["from-browser"]


def test_the_headed_browser_retries_with_fresh_sessions_and_ends_blocked_not_empty(monkeypatch):
    import sys
    import types

    from logement import headed

    opened, fetched = [], []

    class Page:
        def __init__(self, status, html):
            self.status, self.html_content = status, html

    class Sess:
        script = []

        def __init__(self, **kw):
            opened.append(kw)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def fetch(self, url, **kw):
            fetched.append(url)
            if url.endswith("/"):  # the home-page warm-up, not a scripted search page
                return Page(200, "home")
            return Sess.script.pop(0)
    fake = types.ModuleType("scrapling.fetchers")
    fake.StealthySession = Sess
    monkeypatch.setitem(sys.modules, "scrapling", types.ModuleType("scrapling"))
    monkeypatch.setitem(sys.modules, "scrapling.fetchers", fake)
    monkeypatch.setattr(headed, "SLEEP", lambda s: None)
    Sess.script = [Page(403, "blocked"), Page(403, "geo.captcha-delivery.com"), Page(200, "<html>good</html>")]
    with headed.HeadedSession() as b:
        assert b.get("https://x") == "<html>good</html>"
    assert len(opened) == 3 and opened[0]["real_chrome"] is True and opened[0]["headless"] is False  # a fresh session per attempt
    assert fetched[:2] == ["https://x/", "https://x"]  # a fresh session opens the home page first, then the search page
    Sess.script = [Page(403, "x")] * 3
    with pytest.raises(Blocked):
        with headed.HeadedSession() as b:
            b.get("https://x")


def test_fetch_via_browser_earns_a_cookie_once_then_replays_it_plain_for_the_rest(monkeypatch):
    saved = []

    class FakeResp:
        status = 200

    class FakePage:
        url = "about:blank"

        def goto(self, url, **kw):
            return FakeResp()

        def content(self):
            return page({"A1": card("A1")})

    class FakeContext:
        pages = [FakePage()]

        def cookies(self, domain):
            return [{"name": "datadome", "value": "abc"}]

    class FakeBrowser:
        contexts = [FakeContext()]

    monkeypatch.setattr(logicimmo, "_get_with_cookie", lambda u, cookie: page({"B1": card("B1")}))
    out = logicimmo.fetch_via_browser(profile(True), lambda: FakeBrowser(), save_cookie=saved.append)
    assert saved == ["datadome=abc"]
    assert {l.source_id for l in out} == {"A1", "B1"}  # the browser's own first page, plus the rest via plain replay


def test_fetch_fast_tries_the_cached_cookie_before_opening_a_browser(tmp_path, monkeypatch):
    cookie_path = tmp_path / "cookie.json"
    cookie_path.write_text('{"cookie": "datadome=cached"}', encoding="utf-8")
    monkeypatch.setattr(logicimmo, "fetch_with_cached_cookie", lambda cookie, prof: ["cached-hit"] if cookie == "datadome=cached" else pytest.fail("wrong cookie"))
    out = logicimmo.fetch_fast(profile(True), lambda: pytest.fail("must not launch a browser while the cache works"), str(cookie_path))
    assert out == ["cached-hit"]

import pytest

from logement.errors import Blocked, DriftError
from logement.sources import easylogement
from logement.sources.easylogement import parse_html


def card(ident, price="450", title="1 pièces appartement dans Lyon 07", surface="30", rooms="1", photos=("a.jpg", "b.jpg")):
    imgs = "".join(f'<img src="https://de.kvikca.com/{p}">' for p in photos)
    return f"""<div class="property-item"><a href="/locations/{title.replace(' ', '-').lower()}-{ident}">x</a>
<div class="property-price"><a href="/locations/x-{ident}">{price} €</a></div>
{imgs}
<h2>{title}</h2>
<span class="icon-sm area-icon"></span><dd>{surface} m²</dd>
<span class="icon-sm bedroom-icon"></span><dd>{rooms}</dd>
</div>"""


def page(cards_html):
    return "<html><body><ul>" + "".join(cards_html) + "</ul></body></html>"


def test_parse_reads_a_card():
    [l] = parse_html(page([card("27617947")]), 3)
    assert (l.source, l.source_id, l.rent_cc, l.rooms, l.surface_m2) == ("easylogement", "27617947", 450.0, 1, 30.0)
    assert l.district == "Lyon 7e" and l.poster == "agence"
    assert l.photos == ["https://de.kvikca.com/a.jpg", "https://de.kvikca.com/b.jpg"]
    assert l.url.endswith("27617947")


def test_district_from_href_slug_or_title_arrondissement_or_neither():
    [l1] = parse_html(page([card("1", title="1 pièces appartement dans Lyon 01")]), 3)
    assert l1.district == "Lyon 1er"  # the same label every other source and the desk map use
    [l2] = parse_html(page([card("2", title="Appartement T5 de 91 m² à Lyon 7e")]), 3)
    assert l2.district == "Lyon 7e"
    [l3] = parse_html(page([card("3", title="3 pièces appartement dans Villeurbanne")]), 3)
    assert l3.district is None


def test_parse_skips_cards_with_no_price_and_dedupes_nothing_it_shouldnt():
    broken = card("4").replace("450 €", " €")
    ls = parse_html(page([broken, card("5"), card("6")]), 3)
    assert [l.source_id for l in ls] == ["5", "6"]


def test_empty_or_unrecognized_pages_are_drift_but_a_challenge_with_no_cards_is_blocked():
    with pytest.raises(DriftError):
        parse_html("<html>nothing here</html>", 3)
    with pytest.raises(Blocked):
        parse_html("<html>just a moment...</html>", 3)


def profile():
    return {"max_photos": 3, "sources": {"easylogement": {"urls": ["https://x/a", "https://x/b"]}}}


def test_fetch_merges_urls_and_dedupes(monkeypatch):
    pages = {"https://x/a": page([card("1"), card("2")]), "https://x/b": page([card("2"), card("3")])}
    monkeypatch.setattr(easylogement, "_get", lambda u, r=False: pages[u])
    out = easylogement.fetch(profile())
    assert {l.source_id for l in out} == {"1", "2", "3"}


def test_fetch_raises_when_the_first_url_is_blocked_but_tolerates_a_later_block(monkeypatch):
    monkeypatch.setattr(easylogement, "_get", lambda u, r=False: (_ for _ in ()).throw(Blocked("403")))
    with pytest.raises(Blocked):
        easylogement.fetch(profile())

    def later(u, r=False):
        if u.endswith("b"):
            raise Blocked("403")
        return page([card("1")])
    monkeypatch.setattr(easylogement, "_get", later)
    assert len(easylogement.fetch(profile())) == 1


def test_a_city_the_site_does_not_know_is_not_mistaken_for_the_national_page(monkeypatch):
    import sys
    import types

    import pytest

    from logement.errors import EmptyResult
    from logement.sources import easylogement as el

    def fake_get(url, **kw):
        return types.SimpleNamespace(status_code=200, url="https://easylogement.fr/location", text="<html></html>", raise_for_status=lambda: None)
    monkeypatch.setitem(sys.modules, "curl_cffi", types.SimpleNamespace(requests=types.SimpleNamespace(get=fake_get)))
    monkeypatch.setitem(sys.modules, "curl_cffi.requests", types.SimpleNamespace(get=fake_get))
    with pytest.raises(EmptyResult):
        el._get("https://easylogement.fr/location/atlantis")
    assert el._get("https://easylogement.fr/location") == "<html></html>"  # same address back: fine


def test_the_relay_route_returns_the_page_and_still_catches_an_unknown_city(monkeypatch):
    import pytest

    from logement.errors import EmptyResult
    from logement.sources import easylogement as el
    monkeypatch.setattr(el.relay, "get_final", lambda u: ("<html>ok</html>", u))
    assert el._get("https://easylogement.fr/location/nanterre", True) == "<html>ok</html>"
    monkeypatch.setattr(el.relay, "get_final", lambda u: ("<html>national</html>", "https://easylogement.fr/location"))
    with pytest.raises(EmptyResult):
        el._get("https://easylogement.fr/location/atlantis", True)

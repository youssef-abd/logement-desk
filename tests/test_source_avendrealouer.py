import pytest

from logement.errors import Blocked, DriftError
from logement.sources import avendrealouer
from logement.sources.avendrealouer import parse_html


def card(ident, price="780 CC/mois", title="Studio 2 pièces 15 m²", district_slug="lyon-6e-69006", furnished=True,
         noise_prices="196  45  735  45  393  995"):
    """A card's real shape: several unrelated numbers elsewhere in the markup (a nested "similar listings"
    widget) that a naive "any digit then €" scan would wrongly grab -- the real fields are named testids."""
    meubl = "meublé" if furnished else ("non meublé" if furnished is False else "vide")
    return f"""<div data-testid="property-card-wide" class="Card-{ident}">
<div class="noise">{noise_prices} €</div>
<a href="/location/appartement/rhone/{district_slug}/loc-5-69382/fd-{ident}">
<div data-testid="property-card-wide-title">{title}</div>
<div data-testid="property-price">{price} €</div>
<div data-testid="property-card-wide-desc">Bel appartement {meubl}, proche tram.</div>
</a></div>"""


def page(cards_html):
    return "<html><body>" + "".join(cards_html) + "</body></html>"


def test_parse_reads_a_card_using_the_named_fields_not_the_noisy_numbers():
    [l] = parse_html(page([card("3302696897")]), max_photos=3)
    assert (l.source, l.source_id, l.rent_cc, l.rooms, l.surface_m2) == ("avendrealouer", "3302696897", 780.0, 2, 15.0)
    assert l.district == "Lyon 6e" and l.furnished is True and l.poster == "agence"
    assert l.url == "https://www.avendrealouer.fr/location/appartement/rhone/lyon-6e-69006/loc-5-69382/fd-3302696897"


def test_parse_reads_furnished_states_and_dedupes_nothing_it_shouldnt():
    cards = [card("1", furnished=True), card("2", furnished=False, title="Appartement 3 pièces 63 m²"), card("3", furnished=None)]
    ls = parse_html(page(cards), 3)
    assert [l.furnished for l in ls] == [True, False, None]
    assert [l.source_id for l in ls] == ["1", "2", "3"]


def test_parse_skips_cards_with_no_price_or_href_and_handles_empty_pages():
    broken = card("4").replace('data-testid="property-price">780 CC/mois €', 'data-testid="property-price"> €')
    assert parse_html(page([broken, card("5")]), 3) == parse_html(page([card("5")]), 3)
    with pytest.raises(DriftError):
        parse_html("<html><body>nothing here</body></html>", 3)


def test_a_challenge_page_with_no_cards_is_blocked_not_drift():
    with pytest.raises(Blocked):
        parse_html("<html>...geo.captcha-delivery.com...</html>", 3)


def profile(deep, pages=1):
    return {"max_photos": 3, "deep": deep, "sources": {"avendrealouer": {"urls": ["https://x/loc-4-1"], "deep_pages": pages}}}


class FakeBrowser:
    def __init__(self, pages_by_url):
        self.pages_by_url = pages_by_url
        self.calls = []

    def get(self, url):
        self.calls.append(url)
        if url not in self.pages_by_url:
            raise Blocked("no more pages")
        return self.pages_by_url[url]

    def close(self):
        pass


def test_light_run_reads_one_page_deep_run_pages_through_and_stops_when_a_page_has_nothing_new(monkeypatch):
    fb = FakeBrowser({
        "https://x/loc-4-1": page([card("1")]),
        "https://x/loc-4-1?page=2": page([card("2")]),
        "https://x/loc-4-1?page=3": page([card("1")]),  # nothing new: stop here even though deep_pages allows more
    })
    monkeypatch.setattr(avendrealouer, "_Browser", lambda: fb)
    monkeypatch.setattr(avendrealouer, "SLEEP", lambda s: None)
    assert len(avendrealouer.fetch(profile(False))) == 1 and fb.calls == ["https://x/loc-4-1"]

    fb2 = FakeBrowser({
        "https://x/loc-4-1": page([card("1")]),
        "https://x/loc-4-1?page=2": page([card("2")]),
        "https://x/loc-4-1?page=3": page([card("1")]),
    })
    monkeypatch.setattr(avendrealouer, "_Browser", lambda: fb2)
    out = avendrealouer.fetch(profile(True, pages=4))
    assert {l.source_id for l in out} == {"1", "2"} and fb2.calls == ["https://x/loc-4-1", "https://x/loc-4-1?page=2", "https://x/loc-4-1?page=3"]


def test_blocked_first_page_raises_but_a_later_block_keeps_what_was_read(monkeypatch):
    fb = FakeBrowser({})
    monkeypatch.setattr(avendrealouer, "_Browser", lambda: fb)
    with pytest.raises(Blocked):
        avendrealouer.fetch(profile(True, pages=2))

    fb2 = FakeBrowser({"https://x/loc-4-1": page([card("1")])})
    monkeypatch.setattr(avendrealouer, "_Browser", lambda: fb2)
    monkeypatch.setattr(avendrealouer, "SLEEP", lambda s: None)
    assert len(avendrealouer.fetch(profile(True, pages=2))) == 1

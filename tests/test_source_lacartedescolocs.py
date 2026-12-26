import json

from logement.listing import Listing
from logement.sources import lacartedescolocs as ldc
from logement.sources.lacartedescolocs import parse_html

ITEM = {
    "@type": "RealEstateListing", "url": "https://www.example.test/colocations/city/a/abc123",
    "name": "Appartement 3 pièces de 80 m²", "image": "https://img.example.test/1.jpg",
    "about": {"@type": "Room", "address": {"@type": "PostalAddress", "addressLocality": "City"},
              "floorSize": {"@type": "QuantitativeValue", "value": 80}},
    "offers": {"@type": "Offer", "price": 580, "availabilityStarts": "2026-12-14"},
}


def page(*blocks):
    return "<html>" + "".join(f'<script type="application/ld+json">{b}</script>' for b in blocks) + "</html>"


def test_parse_reads_listings_nested_in_a_result_list():
    data = {"@type": "SearchResultsPage", "mainEntity": {"@type": "ItemList",
            "itemListElement": [{"@type": "ListItem", "position": 1, "item": ITEM}]}}
    [l] = parse_html(page(json.dumps(data)), max_photos=6)
    assert l.source == "lacartedescolocs" and l.source_id == "abc123" and l.kind == "coloc"
    assert l.url == ITEM["url"] and l.rent_cc == 580 and l.surface_m2 == 80 and l.district == "City"
    assert l.rooms == 3
    assert "2026-12-14" in l.description and l.photos == ["https://img.example.test/1.jpg"]


def test_parse_skips_duplicates_and_invalid_json():
    html = page("{not json", json.dumps([ITEM, ITEM]))
    assert len(parse_html(html, max_photos=6)) == 1
    assert parse_html("<html></html>", max_photos=6) == []


DETAIL = {
    "@type": "RealEstateListing",
    "about": {"address": {"addressLocality": "Lyon", "postalCode": "69003"}, "numberOfRooms": 4},
    "image": ["https://img.example.test/1.jpg", "https://img.example.test/2.jpg", "https://img.example.test/3.jpg"],
}


def test_enrich_fills_the_precise_district_room_count_and_full_photo_set(monkeypatch):
    monkeypatch.setattr(ldc, "_detail", lambda url: DETAIL)
    l = Listing(source="lacartedescolocs", source_id="x", url="https://x", district="Lyon", rooms=3, photos=["a"])
    ldc._enrich(l, max_photos=2)
    assert l.postal_code == "69003" and l.district == "Lyon 3e" and l.rooms == 4
    assert l.photos == ["https://img.example.test/1.jpg", "https://img.example.test/2.jpg"]


def test_enrich_leaves_the_listing_alone_when_the_detail_page_has_nothing_or_is_blocked(monkeypatch):
    monkeypatch.setattr(ldc, "_detail", lambda url: None)
    l = Listing(source="lacartedescolocs", source_id="x", url="https://x", district="Lyon")
    ldc._enrich(l, max_photos=6)
    assert l.district == "Lyon" and l.postal_code is None

    def blocked(url):
        raise ldc.Blocked("HTTP 429")

    monkeypatch.setattr(ldc, "_detail", blocked)
    ldc._enrich(l, max_photos=6)  # must not raise
    assert l.district == "Lyon"

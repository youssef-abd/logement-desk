from logement import districts as d


def test_of_builds_the_label_and_postal_code_for_each_divided_city():
    assert d.of("lyon", 1) == ("Lyon 1er", "69001") and d.of("Lyon", "3") == ("Lyon 3e", "69003")
    assert d.of("paris", 15) == ("Paris 15e", "75015") and d.of("marseille", 16) == ("Marseille 16e", "13016")
    assert d.of("lyon", 10) is None and d.of("paris", 21) is None and d.of("nice", 1) is None


def test_parse_reads_the_first_arrondissement_in_a_text_in_any_of_its_spellings():
    assert d.parse("Studio Lyon 3 Part-Dieu") == ("Lyon 3e", "69003")
    assert d.parse("Appartement Paris 15ème") == ("Paris 15e", "75015")
    assert d.parse("T2 meublé Marseille 08") == ("Marseille 8e", "13008")
    assert d.parse("Lyon 12") is None and d.parse("Villeurbanne 3") is None and d.parse(None) is None


def test_from_postal_only_names_an_arrondissement_for_a_matching_city():
    assert d.from_postal("69003") == "Lyon 3e" and d.from_postal("75001") == "Paris 1er" and d.from_postal("13002", "Marseille") == "Marseille 2e"
    assert d.from_postal("69003", "Lyon") == "Lyon 3e" and d.from_postal("69003", "Villeurbanne") is None
    assert d.from_postal("69100") is None and d.from_postal("75116") is None and d.from_postal(None) is None


def test_other_divided_cities_get_their_district_and_postal_code_from_the_sources():
    from logement.sources import foncia, immojeune, logicimmo
    assert logicimmo._district("Paris 15") == "Paris 15e" and logicimmo._district("Nanterre") == "Nanterre"
    assert immojeune._district("92000", "Marseille 2") == "Marseille 2e" and immojeune._district("92000", "Nanterre") == "Nanterre"

from research.matchers.fuzzy import build_aliases, match, normalize

CATALOG = [
    {"item_id": "TDR-01", "name": "Sleeping Bag Polar Standar"},
    {"item_id": "TND-04", "name": "Tenda Tendaki Borneo / Java 4"},
]

def test_build_aliases():
    aliases = build_aliases(CATALOG)
    assert "TDR-01" in aliases
    assert "TND-04" in aliases

def test_match():
    results = match("Sleeping Bag Polar", CATALOG)
    assert len(results) > 0
    assert results[0][0] == "TDR-01"

def test_normalize_tanda_kali_dan_spasi():
    assert normalize("  Flysheet 3×3 ") == "flysheet 3x3"
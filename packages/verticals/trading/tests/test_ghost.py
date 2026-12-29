from packages.verticals.trading.agents.ghost import GhostScanner


def test_ghost_scans_all_mock_tokens_safest_first():
    candidates = GhostScanner().scan()
    assert len(candidates) == 5
    assert [c.mint for c in candidates] == [
        "SAFE_MINT_1",
        "SAFE_MINT_2",
        "WARNING_MINT_1",
        "WARNING_MINT_2",
        "DANGER_MINT_1",
    ]
    levels = [c.risk_level for c in candidates]
    assert levels.count("SAFE") == 2
    assert levels.count("WARNING") == 2
    assert levels.count("DANGER") == 1


def test_ghost_scan_filters_by_query():
    scanner = GhostScanner()
    assert [c.mint for c in scanner.scan("SAFE")] == ["SAFE_MINT_1", "SAFE_MINT_2"]
    assert [c.mint for c in scanner.scan("danger1")] == ["DANGER_MINT_1"]
    assert scanner.scan("nonexistent") == []


def test_ghost_get_known_and_unknown_mint():
    scanner = GhostScanner()
    assert scanner.get("SAFE_MINT_1").symbol == "SAFE1"
    assert scanner.get("UNKNOWN_MINT") is None


def test_ghost_corrupt_data_source_fails_closed(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("not json {", encoding="utf-8")
    assert GhostScanner(data_source=bad).scan() == []
    assert GhostScanner(data_source=tmp_path / "missing.json").scan() == []
    assert GhostScanner(data_source=lambda: [{"bogus": True}]).scan() == []


def test_ghost_unknown_risk_level_becomes_danger():
    scanner = GhostScanner(
        data_source=[
            {
                "mint": "WEIRD_MINT",
                "symbol": "WEIRD",
                "risk_level": "PROBABLY_FINE",
                "score": 99,
                "price_sol": 0.001,
                "liquidity_sol": 1000,
            }
        ]
    )
    assert scanner.get("WEIRD_MINT").risk_level == "DANGER"

"""Offline tests for the DexScreener live smoke script."""
import time

from scripts.smoke_dexscreener import run

MINT = "So11111111111111111111111111111111111111112"


def _payload():
    return {"pairs": [{
        "baseToken": {"address": MINT, "symbol": "TEST", "name": "Test"},
        "quoteToken": {"address": "q", "symbol": "SOL"},
        "priceNative": "0.002",
        "liquidity": {"usd": 1, "base": 1, "quote": 2500},
        "volume": {"h24": 10},
        "pairCreatedAt": int((time.time() - 86400) * 1000),
    }]}


def test_smoke_success_reports_veto(capsys):
    code = run("SOL", transport=lambda url, timeout: (200, _payload()))
    out = capsys.readouterr().out
    assert code == 0
    assert "OK" in out and "1 candidate" in out
    assert "auditor decision: veto" in out
    assert "honeypot" in out


def test_smoke_network_failure_skips_exit_zero(capsys):
    def boom(url, timeout):
        raise ConnectionError("no internet")

    code = run("SOL", transport=boom)
    out = capsys.readouterr().out
    assert code == 0
    assert "SKIP" in out


def test_smoke_empty_pairs_ok(capsys):
    code = run("SOL", transport=lambda url, timeout: (200, {"pairs": []}))
    assert code == 0
    assert "0 candidate" in capsys.readouterr().out

"""Phase 5C: enrichment adapter, live MTM pricing/fallback,
SOL-quote mapping regression, dotenv smoke loading. All offline."""
import time

import pytest

from packages.verticals.trading import TradingOrchestrator
from packages.verticals.trading.agents.dexscreener import DexScreenerAdapter
from packages.verticals.trading.agents.enrichment import (
    EnrichmentAdapter,
    apply_enrichment,
)
from packages.verticals.trading.agents.ghost import GhostScanner
from packages.verticals.trading.core.policy import RiskPolicy
from scripts.smoke_llm import load_dotenv

MINT = "So11111111111111111111111111111111111111112"

SAFE_REPORT = {
    "mintAuthority": None,
    "freezeAuthority": None,
    "topHolders": [{"pct": 8}, {"pct": 5}, {"pct": 4}, {"pct": 3}],
    "risks": [{"name": "Low Liquidity"}],
    "safety_score": 88,
}


def _pair(**overrides):
    pair = {
        "baseToken": {"address": MINT, "symbol": "TEST", "name": "Test"},
        "quoteToken": {"address": "q", "symbol": "SOL"},
        "priceNative": "0.002",
        "liquidity": {"usd": 500000, "base": 1000, "quote": 2500},
        "volume": {"h24": 1000},
        "pairCreatedAt": int((time.time() - 86400) * 1000),
    }
    pair.update(overrides)
    return pair


def _candidate_dict(**overrides):
    candidate = {
        "mint": MINT, "symbol": "TEST", "name": "Test",
        "risk_level": "SAFE", "score": 0, "price_sol": 0.002,
        "liquidity_sol": 2500, "holders": 5000,
        "mint_authority_revoked": False, "freeze_authority_revoked": False,
        "top_holder_pct": 100, "expected_edge_bps": 500, "fee_bps": 10,
        "slippage_bps": 10, "age_seconds": 86400, "honeypot": None,
        "top10_holder_pct": None, "quote_age_ms": 100, "snapshots": 5,
        "source": "dexscreener",
    }
    candidate.update(overrides)
    return candidate


# -- enrichment mapping ---------------------------------------------------

def test_enrichment_fills_security_fields():
    enriched = apply_enrichment(_candidate_dict(), SAFE_REPORT)
    assert enriched["mint_authority_revoked"] is True
    assert enriched["freeze_authority_revoked"] is True
    assert enriched["top_holder_pct"] == 8
    assert enriched["top10_holder_pct"] == 20
    assert enriched["honeypot"] is False
    assert enriched["score"] == 88
    assert enriched["enriched"] is True


def test_enrichment_missing_keys_stay_unknown():
    enriched = apply_enrichment(_candidate_dict(), {"unrelated": 1})
    assert enriched["honeypot"] is None
    assert enriched["top10_holder_pct"] is None
    assert enriched["mint_authority_revoked"] is False


def test_enrichment_live_authority_is_not_revoked():
    report = dict(SAFE_REPORT, mintAuthority="SomeAuthorityAddress")
    enriched = apply_enrichment(_candidate_dict(), report)
    assert enriched["mint_authority_revoked"] is False


def test_enrichment_honeypot_risk_detected():
    report = dict(SAFE_REPORT, risks=[{"name": "Honeypot"}])
    assert apply_enrichment(_candidate_dict(), report)["honeypot"] is True
    report2 = dict(SAFE_REPORT, sellable=False)
    assert apply_enrichment(_candidate_dict(), report2)["honeypot"] is True


def test_enrichment_adapter_failure_returns_original():
    def boom(url, timeout, headers):
        raise ConnectionError("offline")

    adapter = EnrichmentAdapter(transport=boom)
    original = _candidate_dict()
    assert adapter.enrich(original) == original


def test_enrichment_adapter_sends_key_header_only():
    seen = {}

    def transport(url, timeout, headers):
        seen["url"] = url
        seen["headers"] = headers
        return 200, SAFE_REPORT

    adapter = EnrichmentAdapter(transport=transport, api_key="test-key")
    enriched = adapter.enrich(_candidate_dict())
    assert enriched["honeypot"] is False
    assert seen["headers"]["Authorization"] == "Bearer test-key"
    assert f"/tokens/{MINT}/report/summary" in seen["url"]


def test_enriched_candidate_can_approve_partial_still_vetoes():
    def dex_transport(url, timeout):
        return 200, {"pairs": [_pair()]}

    def enrich_transport(url, timeout, headers):
        return 200, SAFE_REPORT

    scanner = GhostScanner(
        adapter="http",
        http_transport=dex_transport,
        enrichment="rugcheck",
        enrichment_transport=enrich_transport,
    )
    candidate = scanner.get(MINT)
    assert candidate.enriched is True
    assert candidate.honeypot is False
    # Still vetoed: WARNING + no proven edge from DexScreener.
    orchestrator = TradingOrchestrator(scanner=scanner)
    assert orchestrator.risk_gate(MINT)["decision"] == "veto"
    orchestrator.ledger.close()

    # A SAFE candidate with proven edge + full enrichment approves.
    rich = GhostScanner(
        data_source=[_candidate_dict()],
        enrichment=EnrichmentAdapter(
            transport=lambda url, timeout, headers: (200, SAFE_REPORT)
        ),
    )
    # data_source path is mock scan; enrichment applies on http path,
    # so enrich manually through the adapter for the approve check.
    enriched_raw = rich._enrichment.enrich(_candidate_dict())
    scanner2 = GhostScanner(data_source=[enriched_raw])
    orchestrator2 = TradingOrchestrator(scanner=scanner2)
    assert orchestrator2.risk_gate(MINT)["decision"] == "approve"
    orchestrator2.ledger.close()


# -- live MTM pricing ------------------------------------------------------

def test_live_mtm_uses_provider_price():
    orchestrator = TradingOrchestrator()
    orchestrator.paper_trade("SAFE_MINT_1", 0.1)
    mtm = orchestrator.mark_to_market(
        live=True, price_provider=lambda mint: 0.002
    )
    assert mtm["positions"]["SAFE_MINT_1"]["mark_price_sol"] == 0.002
    assert mtm["unrealized_pnl_sol"] > 0
    assert mtm["unpriced_mints"] == []
    orchestrator.ledger.close()


def test_live_mtm_failure_leaves_unpriced_not_zero():
    orchestrator = TradingOrchestrator()
    orchestrator.paper_trade("SAFE_MINT_1", 0.1)

    def boom(mint):
        raise ConnectionError("offline")

    mtm = orchestrator.mark_to_market(live=True, price_provider=boom)
    assert mtm["unpriced_mints"] == ["SAFE_MINT_1"]
    assert mtm["positions"]["SAFE_MINT_1"]["priced"] is False
    assert mtm["equity_sol"] == mtm["cash_sol"]
    orchestrator.ledger.close()


def test_live_mtm_zero_price_unpriced():
    orchestrator = TradingOrchestrator()
    orchestrator.paper_trade("SAFE_MINT_1", 0.1)
    mtm = orchestrator.mark_to_market(live=True, price_provider=lambda m: 0)
    assert mtm["unpriced_mints"] == ["SAFE_MINT_1"]
    orchestrator.ledger.close()


def test_dexscreener_fetch_price_sol():
    adapter = DexScreenerAdapter(
        transport=lambda url, timeout: (200, {"pairs": [_pair()]})
    )
    assert adapter.fetch_price_sol(MINT) == 0.002


def test_dexscreener_fetch_price_sol_no_pairs_raises():
    adapter = DexScreenerAdapter(
        transport=lambda url, timeout: (200, {"pairs": []})
    )
    with pytest.raises(Exception):
        adapter.fetch_price_sol(MINT)


# -- dotenv + regression ---------------------------------------------------

def test_load_dotenv_fills_missing_env_wins(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\nLLM_API_KEY=file-key\nLLM_MODEL=file-model\n"
        "LLM_BASE_URL=https://example.invalid/v1\nOTHER=ignored\n",
        encoding="utf-8",
    )
    merged = load_dotenv({"LLM_MODEL": "env-model"}, path=env_file)
    assert merged["LLM_API_KEY"] == "file-key"
    assert merged["LLM_MODEL"] == "env-model"
    assert "OTHER" not in merged


def test_load_dotenv_missing_file_unchanged(tmp_path):
    assert load_dotenv({}, path=tmp_path / "nope.env") == {}


def test_allow_warning_still_requires_evidence():
    # Regression: enrichment absent -> WARNING http candidate vetoes
    # even when the policy allows WARNING.
    scanner = GhostScanner(
        adapter="http",
        http_transport=lambda url, timeout: (200, {"pairs": [_pair()]}),
    )
    orchestrator = TradingOrchestrator(
        scanner=scanner, policy=RiskPolicy(allow_warning=True)
    )
    result = orchestrator.risk_gate(MINT)
    assert result["decision"] == "veto"
    assert any("honeypot" in r for r in result["reasons"])
    orchestrator.ledger.close()

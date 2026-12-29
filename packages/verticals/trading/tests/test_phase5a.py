"""Phase 5A: DexScreener http adapter (offline fake transport),
full paper ledger (MTM/unrealized/slippage legs), allow_warning."""
import time

import pytest

from packages.core import MockProvider
from packages.sdk import SuperIntelligenceLab
from packages.verticals.trading import TradingOrchestrator
from packages.verticals.trading.agents.auditor import Auditor
from packages.verticals.trading.agents.dexscreener import (
    DexScreenerAdapter,
    DexScreenerError,
    pair_to_candidate,
)
from packages.verticals.trading.agents.ghost import GhostScanner
from packages.verticals.trading.agents.snake import Snake
from packages.verticals.trading.core.paper import PaperLedger
from packages.verticals.trading.core.policy import RiskPolicy

MINT = "So11111111111111111111111111111111111111112"


def _pair(**overrides):
    pair = {
        "baseToken": {"address": MINT, "symbol": "TEST", "name": "Test Token"},
        "quoteToken": {"address": "quote", "symbol": "SOL"},
        "priceNative": "0.002",
        "liquidity": {"usd": 500000, "base": 1000000, "quote": 2500},
        "volume": {"h24": 123456},
        "pairCreatedAt": int((time.time() - 86400) * 1000),
    }
    pair.update(overrides)
    return pair


def _transport(payload, status=200, calls=None):
    def transport(url, timeout):
        if calls is not None:
            calls.append((url, timeout))
        return status, payload

    return transport


# -- DexScreener adapter -------------------------------------------------

def test_pair_mapping_keeps_unknown_evidence_unknown():
    candidate = pair_to_candidate(_pair())
    assert candidate["mint"] == MINT
    assert candidate["price_sol"] == 0.002
    assert candidate["liquidity_sol"] == 2500
    assert candidate["age_seconds"] == pytest.approx(86400, abs=120)
    assert candidate["honeypot"] is None
    assert candidate["top10_holder_pct"] is None
    assert candidate["risk_level"] == "WARNING"
    assert candidate["source"] == "dexscreener"


def test_pair_mapping_rejects_missing_mint_or_price():
    assert pair_to_candidate(_pair(baseToken={})) is None
    assert pair_to_candidate(_pair(priceNative="0")) is None
    assert pair_to_candidate(_pair(priceNative="bogus")) is None


def test_pair_mapping_non_sol_quote_rejected():
    # priceNative is quote-denominated; a USDC quote is not a SOL price.
    pair = _pair(quoteToken={"address": "q", "symbol": "USDC"})
    assert pair_to_candidate(pair) is None


def test_pair_mapping_null_liquidity_bonding_curve_zero():
    # pump.fun bonding-curve pairs report liquidity=null (live-verified).
    pair = _pair(liquidity=None)
    assert pair_to_candidate(pair)["liquidity_sol"] == 0.0


def test_adapter_search_uses_timeout_10():
    calls = []
    adapter = DexScreenerAdapter(
        transport=_transport({"pairs": [_pair()]}, calls=calls)
    )
    result = adapter.search("TEST")
    assert result[0]["mint"] == MINT
    assert "/search?q=TEST" in calls[0][0]
    assert calls[0][1] == 10.0


def test_adapter_tokens_endpoint_for_address_query():
    calls = []
    adapter = DexScreenerAdapter(
        transport=_transport({"pairs": [_pair()]}, calls=calls)
    )
    adapter.fetch(MINT)
    assert f"/tokens/{MINT}" in calls[0][0]


def test_adapter_retries_5xx_then_succeeds():
    attempts = {"n": 0}

    def flaky(url, timeout):
        attempts["n"] += 1
        if attempts["n"] < 3:
            return 503, None
        return 200, {"pairs": [_pair()]}

    adapter = DexScreenerAdapter(transport=flaky)
    assert adapter.search("TEST")[0]["mint"] == MINT
    assert attempts["n"] == 3  # first + 2 retries


def test_adapter_gives_up_after_max_retries():
    attempts = {"n": 0}

    def down(url, timeout):
        attempts["n"] += 1
        raise TimeoutError("slow")

    adapter = DexScreenerAdapter(transport=down)
    with pytest.raises(DexScreenerError):
        adapter.search("TEST")
    assert attempts["n"] == 3


def test_adapter_no_retry_on_4xx():
    attempts = {"n": 0}

    def not_found(url, timeout):
        attempts["n"] += 1
        return 404, None

    adapter = DexScreenerAdapter(transport=not_found)
    with pytest.raises(DexScreenerError):
        adapter.search("TEST")
    assert attempts["n"] == 1


def test_adapter_dedupes_mint_by_highest_liquidity():
    low = _pair(liquidity={"usd": 1, "base": 1, "quote": 10})
    high = _pair(liquidity={"usd": 2, "base": 1, "quote": 999})
    adapter = DexScreenerAdapter(
        transport=_transport({"pairs": [low, high]})
    )
    result = adapter.search("TEST")
    assert len(result) == 1
    assert result[0]["liquidity_sol"] == 999


def test_ghost_http_scan_marks_source_dexscreener():
    scanner = GhostScanner(
        adapter="http", http_transport=_transport({"pairs": [_pair()]})
    )
    found = scanner.scan("TEST")
    assert found[0].source == "dexscreener"
    assert found[0].mint == MINT


def test_ghost_http_failure_falls_back_to_mock_marked():
    def boom(url, timeout):
        raise ConnectionError("offline")

    scanner = GhostScanner(adapter="http", http_transport=boom)
    found = scanner.scan("SAFE")
    assert [c.mint for c in found] == ["SAFE_MINT_1", "SAFE_MINT_2"]
    assert all(c.source == "fallback" for c in found)


def test_http_candidate_vetoed_until_evidence_proven():
    scanner = GhostScanner(
        adapter="http", http_transport=_transport({"pairs": [_pair()]})
    )
    orchestrator = TradingOrchestrator(scanner=scanner)
    result = orchestrator.paper_trade(MINT, 0.1)
    assert result["decision"] == "veto"
    joined = " ".join(result["reasons"])
    assert "honeypot" in joined
    orchestrator.ledger.close()


# -- Paper ledger: MTM / unrealized / slippage ---------------------------

def test_ledger_mark_to_market_unrealized_and_equity():
    ledger = PaperLedger()
    ledger.record_fill("SAFE_MINT_1", "SAFE1", 0.1, 0.001, fee_bps=25)
    mtm = ledger.mark_to_market({"SAFE_MINT_1": 0.0012})
    assert mtm["cash_sol"] == 9.9
    assert mtm["unrealized_pnl_sol"] > 0
    assert mtm["equity_sol"] == pytest.approx(
        mtm["cash_sol"] + mtm["positions_value_sol"]
    )
    assert mtm["positions"]["SAFE_MINT_1"]["priced"] is True
    ledger.close()


def test_ledger_mark_to_market_unpriced_position_named():
    ledger = PaperLedger()
    ledger.record_fill("SAFE_MINT_1", "SAFE1", 0.1, 0.001)
    mtm = ledger.mark_to_market({})
    assert mtm["unpriced_mints"] == ["SAFE_MINT_1"]
    assert mtm["equity_sol"] == mtm["cash_sol"]
    assert mtm["positions"]["SAFE_MINT_1"]["priced"] is False
    ledger.close()


def test_ledger_slippage_charged_half_per_leg():
    ledger = PaperLedger()
    buy = ledger.record_fill(
        "SAFE_MINT_1", "SAFE1", 0.1, 0.001, fee_bps=0, slippage_bps=100
    )
    assert buy["effective_price_sol"] == pytest.approx(0.001005)
    amount = ledger.positions()["SAFE_MINT_1"]
    sell = ledger.record_sell(
        "SAFE_MINT_1", amount, 0.001, fee_bps=0, slippage_bps=100
    )
    assert sell["effective_price_sol"] == pytest.approx(0.000995)
    assert sell["realized_pnl_sol"] < 0  # flat price, slippage is a cost
    ledger.close()


def test_ledger_partial_sell_keeps_position_and_realizes():
    ledger = PaperLedger()
    ledger.record_fill("SAFE_MINT_1", "SAFE1", 0.1, 0.001, fee_bps=25)
    amount = ledger.positions()["SAFE_MINT_1"]
    receipt = ledger.record_sell(
        "SAFE_MINT_1", amount / 2, 0.0012, fee_bps=25
    )
    assert receipt["remaining_tokens"] == pytest.approx(amount / 2)
    assert ledger.realized_pnl_sol() == receipt["realized_pnl_sol"]
    mtm = ledger.mark_to_market({"SAFE_MINT_1": 0.0012})
    assert mtm["realized_pnl_sol"] > 0
    assert mtm["unrealized_pnl_sol"] > 0
    ledger.close()


def test_ledger_persists_sell_and_mtm_across_objects(tmp_path):
    path = tmp_path / "paper.db"
    first = PaperLedger(path)
    first.record_fill("SAFE_MINT_1", "SAFE1", 0.1, 0.001, fee_bps=25)
    first.close()
    second = PaperLedger(path)
    mtm = second.mark_to_market({"SAFE_MINT_1": 0.0011})
    assert mtm["positions_value_sol"] > 0.1
    second.close()


def test_sdk_mark_to_market_round_trip(tmp_path):
    lab = SuperIntelligenceLab(base_dir=tmp_path / "lab", provider=MockProvider())
    assert lab.trading_paper_trade("SAFE_MINT_1", 0.1)["success"] is True
    mtm = lab.trading_mark_to_market()
    assert mtm["unrealized_pnl_sol"] > 0
    assert mtm["equity_sol"] > 10.0
    sold = lab.trading_paper_sell("SAFE_MINT_1")
    assert sold["receipt"]["realized_pnl_sol"] > 0
    after = lab.trading_mark_to_market()
    assert after["positions"] == {}
    assert after["realized_pnl_sol"] > 0
    lab.close()


# -- Auditor allow_warning ------------------------------------------------

def _warning_candidate():
    tokens = [{
        "mint": "WARN_OK_MINT", "symbol": "WOK", "name": "Warning But Clean",
        "risk_level": "WARNING", "score": 90, "price_sol": 0.001,
        "liquidity_sol": 1000, "holders": 5000,
        "mint_authority_revoked": True, "freeze_authority_revoked": True,
        "top_holder_pct": 5, "expected_edge_bps": 500, "fee_bps": 10,
        "slippage_bps": 10, "age_seconds": 86400, "honeypot": False,
        "top10_holder_pct": 15, "quote_age_ms": 500, "snapshots": 5,
    }]
    return GhostScanner(data_source=tokens).get("WARN_OK_MINT")


def test_warning_vetoed_by_default_policy():
    candidate = _warning_candidate()
    policy = RiskPolicy()
    decision = Auditor(policy).review(
        candidate, Snake(policy).evaluate(candidate, 0.1), 0.1
    )
    assert decision.approved is False
    assert any("allow_warning=False" in r for r in decision.reasons)


def test_warning_approved_only_with_allow_warning():
    candidate = _warning_candidate()
    policy = RiskPolicy(allow_warning=True)
    decision = Auditor(policy).review(
        candidate, Snake(policy).evaluate(candidate, 0.1), 0.1
    )
    assert decision.approved is True


def test_danger_never_allowed_even_if_listed():
    policy = RiskPolicy(
        allowed_risk_levels=("SAFE", "WARNING", "DANGER"),
        allow_warning=True,
    )
    assert "DANGER" not in policy.effective_allowed_risk_levels
    candidate = GhostScanner().get("DANGER_MINT_1")
    decision = Auditor(policy).review(
        candidate, Snake(policy).evaluate(candidate, 0.1), 0.1
    )
    assert decision.approved is False
    assert any("hard veto" in r for r in decision.reasons)


def test_missing_field_still_veto_under_allow_warning():
    tokens = [{
        "mint": "WARN_NOEV_MINT", "symbol": "WNE", "name": "Warning No Evidence",
        "risk_level": "WARNING", "score": 90, "price_sol": 0.001,
        "liquidity_sol": 1000, "mint_authority_revoked": True,
        "freeze_authority_revoked": True, "top_holder_pct": 5,
        "expected_edge_bps": 500, "fee_bps": 10, "slippage_bps": 10,
    }]
    candidate = GhostScanner(data_source=tokens).get("WARN_NOEV_MINT")
    policy = RiskPolicy(allow_warning=True)
    decision = Auditor(policy).review(
        candidate, Snake(policy).evaluate(candidate, 0.1), 0.1
    )
    assert decision.approved is False
    assert any("honeypot" in r for r in decision.reasons)

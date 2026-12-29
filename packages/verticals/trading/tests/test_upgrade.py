"""Phase 4.1 upgrades adopted from the agentic-dollar-lab review:
kill switch, structured checks, evidence gates, both-leg fees,
digest verification, paper sell with realized PnL/daily loss."""
import pytest

from packages.core import MockProvider
from packages.sdk import SuperIntelligenceLab
from packages.verticals.trading import TradingOrchestrator
from packages.verticals.trading.agents.ghost import GhostScanner, evidence_digest
from packages.verticals.trading.agents.snake import Snake
from packages.verticals.trading.core.paper import PaperLedger
from packages.verticals.trading.core.policy import KillSwitch


def test_kill_switch_env_vetoes_safe_mint(monkeypatch):
    monkeypatch.setenv("TRADING_KILL_SWITCH", "1")
    orchestrator = TradingOrchestrator()
    result = orchestrator.paper_trade("SAFE_MINT_1", 0.1)
    assert result["decision"] == "veto"
    assert any("kill_switch" in r for r in result["reasons"])
    assert orchestrator.ledger.fills() == []
    orchestrator.ledger.close()


def test_kill_switch_file_vetoes_and_clear_env_does_not(tmp_path, monkeypatch):
    monkeypatch.setenv("TRADING_KILL_SWITCH", "0")
    switch_file = tmp_path / "KILL_SWITCH"
    switch_file.write_text("manual stop for review", encoding="utf-8")
    orchestrator = TradingOrchestrator(
        kill_switch=KillSwitch(path=switch_file)
    )
    assert orchestrator.risk_gate("SAFE_MINT_1")["decision"] == "veto"
    orchestrator.ledger.close()
    switch_file.unlink()
    orchestrator2 = TradingOrchestrator(
        kill_switch=KillSwitch(path=switch_file)
    )
    assert orchestrator2.risk_gate("SAFE_MINT_1")["decision"] == "approve"
    orchestrator2.ledger.close()


def test_decision_carries_structured_checks():
    orchestrator = TradingOrchestrator()
    result = orchestrator.public_evaluate("DANGER_MINT_1")
    names = {c["name"] for c in result["checks"]}
    assert {
        "kill_switch", "honeypot_clear", "min_age", "quote_fresh",
        "min_snapshots", "max_top10_holders", "max_slippage",
        "max_open_positions",
    } <= names
    assert any(not c["ok"] for c in result["checks"])
    assert result["evidence_digest"]
    orchestrator.ledger.close()


def test_missing_evidence_is_veto_not_pass():
    tokens = [{
        "mint": "NOEVIDENCE_MINT", "symbol": "NOEV", "name": "No Evidence",
        "risk_level": "SAFE", "score": 99, "price_sol": 0.001,
        "liquidity_sol": 5000, "mint_authority_revoked": True,
        "freeze_authority_revoked": True, "top_holder_pct": 1,
        "expected_edge_bps": 500, "fee_bps": 10, "slippage_bps": 10,
        # age/honeypot/top10/quote/snapshots deliberately missing
    }]
    orchestrator = TradingOrchestrator(scanner=GhostScanner(data_source=tokens))
    result = orchestrator.paper_trade("NOEVIDENCE_MINT", 0.1)
    assert result["decision"] == "veto"
    joined = " ".join(result["reasons"])
    assert "honeypot" in joined and "age unknown" in joined
    orchestrator.ledger.close()


def test_snake_charges_both_legs_and_recomputes_gross():
    candidate = GhostScanner().get("SAFE_MINT_1")
    edge = Snake().evaluate(candidate, size_sol=0.1)
    assert edge.gross_recomputed is True
    assert edge.gross_edge_bps == pytest.approx(450)
    assert edge.fee_bps_per_leg == 25
    assert edge.fee_bps == 50
    assert edge.net_edge_bps == pytest.approx(345)


def test_snake_digest_verification_detects_tampering():
    scanner = GhostScanner()
    candidates, digest = scanner.scan_with_digest("SAFE")
    dicts = [c.to_dict() for c in candidates]
    assert Snake.verify_digest(dicts, digest) is True
    tampered = [dict(d) for d in dicts]
    tampered[0]["score"] = 100
    assert Snake.verify_digest(tampered, digest) is False
    assert evidence_digest(dicts) == digest


def test_paper_sell_realizes_pnl_and_updates_balance():
    orchestrator = TradingOrchestrator()
    orchestrator.paper_trade("SAFE_MINT_1", 0.1)
    sold = orchestrator.paper_sell("SAFE_MINT_1")
    assert sold["success"] is True
    assert sold["receipt"]["realized_pnl_sol"] > 0
    assert sold["ledger_balance_sol"] > 10.0
    assert orchestrator.ledger.positions() == {}
    orchestrator.ledger.close()


def test_paper_sell_loss_feeds_daily_loss_gate():
    ledger = PaperLedger()
    ledger.record_fill("SAFE_MINT_1", "SAFE1", 0.5, 0.001, fee_bps=25)
    amount = ledger.positions()["SAFE_MINT_1"]
    receipt = ledger.record_sell(
        "SAFE_MINT_1", amount, price_sol=0.0005, fee_bps=25
    )
    assert receipt["realized_pnl_sol"] < 0
    assert ledger.daily_loss_sol() > 0.2
    ledger.close()


def test_paper_sell_without_position_fails_cleanly():
    orchestrator = TradingOrchestrator()
    result = orchestrator.paper_sell("SAFE_MINT_1")
    assert result["success"] is False
    assert result["receipt"] is None
    orchestrator.ledger.close()


def test_max_open_positions_vetoes_new_mint():
    orchestrator = TradingOrchestrator()
    for mint in ("SAFE_MINT_1", "SAFE_MINT_2"):
        assert orchestrator.paper_trade(mint, 0.1)["success"] is True
    # Third distinct position would exceed a stricter policy cap of 2.
    from packages.verticals.trading.core.policy import RiskPolicy

    strict = TradingOrchestrator(
        policy=RiskPolicy(max_open_positions=2), ledger=orchestrator.ledger
    )
    result = strict.evaluate("SAFE_MINT_1", 0.1)
    # Adding to an existing position is allowed; a new mint is not
    # in the mock set beyond the two SAFE ones, so check the gate
    # directly through the auditor inputs the orchestrator computed.
    assert result["approved"] is True
    decision = strict.auditor.review(
        strict.scanner.get("SAFE_MINT_1"),
        strict.snake.evaluate(strict.scanner.get("SAFE_MINT_1"), 0.1),
        0.1,
        open_positions=2,
        is_new_position=True,
    )
    assert decision.approved is False
    assert any("max_open_positions" in r for r in decision.reasons)
    orchestrator.ledger.close()


def test_sdk_kill_switch_file_and_paper_sell(tmp_path):
    base = tmp_path / "lab"
    lab = SuperIntelligenceLab(base_dir=base, provider=MockProvider())
    assert lab.trading_paper_trade("SAFE_MINT_1", 0.1)["success"] is True
    (base / "KILL_SWITCH").write_text("stop buys", encoding="utf-8")
    blocked = lab.trading_paper_trade("SAFE_MINT_2", 0.1)
    assert blocked["decision"] == "veto"
    assert any("kill_switch" in r for r in blocked["reasons"])
    # Exit stays allowed under kill switch (risk-reducing).
    sold = lab.trading_paper_sell("SAFE_MINT_1")
    assert sold["success"] is True
    assert sold["receipt"]["realized_pnl_sol"] > 0
    lab.close()

import json

from packages.core import MockProvider
from packages.sdk import SuperIntelligenceLab
from packages.tools import build_default_registry
from packages.verticals.trading import TradingOrchestrator
from packages.verticals.trading.agents.ghost import GhostScanner


def test_flow_evaluate_safe_approve_no_fill():
    orchestrator = TradingOrchestrator()
    result = orchestrator.public_evaluate("SAFE_MINT_1")
    assert result["decision"] == "approve"
    assert result["stages"] == ["ghost", "snake", "orion:prepare", "auditor"]
    assert orchestrator.ledger.fills() == []  # evaluate never fills
    orchestrator.ledger.close()


def test_flow_paper_trade_safe_fills_danger_vetoes():
    orchestrator = TradingOrchestrator()
    filled = orchestrator.paper_trade("SAFE_MINT_1", 0.1)
    assert filled["success"] is True
    assert filled["receipt"]["status"] == "filled"
    assert filled["ledger_balance_sol"] == 9.9
    vetoed = orchestrator.paper_trade("DANGER_MINT_1", 0.1)
    assert vetoed["success"] is False
    assert vetoed["decision"] == "veto"
    assert vetoed["receipt"] is None
    assert vetoed["ledger_balance_sol"] == 9.9  # veto never spends
    orchestrator.ledger.close()


def test_flow_unknown_mint_veto_no_fill():
    orchestrator = TradingOrchestrator()
    result = orchestrator.paper_trade("UNKNOWN_MINT", 0.1)
    assert result["success"] is False
    assert result["decision"] == "veto"
    assert orchestrator.ledger.balance_sol() == 10.0
    orchestrator.ledger.close()


def test_flow_new_danger_mint_in_data_is_vetoed():
    # Self-verify (c): adding a DANGER mint to the data must veto,
    # even with a huge bait edge and a high score.
    tokens = [
        {
            "mint": "NEW_DANGER_MINT",
            "symbol": "BAIT",
            "name": "Bait",
            "risk_level": "DANGER",
            "score": 99,
            "price_sol": 0.001,
            "liquidity_sol": 5000,
            "mint_authority_revoked": True,
            "freeze_authority_revoked": True,
            "top_holder_pct": 1,
            "expected_edge_bps": 5000,
            "fee_bps": 1,
            "slippage_bps": 1,
        }
    ]
    orchestrator = TradingOrchestrator(scanner=GhostScanner(data_source=tokens))
    result = orchestrator.paper_trade("NEW_DANGER_MINT", 0.1)
    assert result["decision"] == "veto"
    assert result["success"] is False
    orchestrator.ledger.close()


def test_tools_registered_and_offline():
    registry = build_default_registry()
    for name in ("trading_scan", "trading_risk_gate", "trading_paper_execute"):
        assert name in registry
    candidates = registry.call("trading_scan", query_or_mint="SAFE")
    assert [c["mint"] for c in candidates] == ["SAFE_MINT_1", "SAFE_MINT_2"]
    assert candidates[0]["risk_pre_score"] == 92
    gate = registry.call("trading_risk_gate", mint="DANGER_MINT_1")
    assert gate["decision"] == "veto" and gate["reasons"]
    trade = registry.call(
        "trading_paper_execute", mint="SAFE_MINT_1", size=0.1
    )
    assert trade["success"] is True
    assert trade["receipt"]["paper"] is True


def test_sdk_trading_methods_and_ledger_across_sessions(tmp_path):
    base = tmp_path / "lab"
    lab1 = SuperIntelligenceLab(base_dir=base, provider=MockProvider())
    scan = lab1.trading_scan("SAFE")
    assert [c["mint"] for c in scan["candidates"]] == ["SAFE_MINT_1", "SAFE_MINT_2"]
    evaluation = lab1.trading_evaluate("SAFE_MINT_1")
    assert evaluation["decision"] == "approve"
    trade = lab1.trading_paper_trade("SAFE_MINT_1", 0.1)
    assert trade["success"] is True
    assert trade["ledger_balance_sol"] == 9.9
    lab1.close()

    lab2 = SuperIntelligenceLab(base_dir=base, provider=MockProvider())
    veto = lab2.trading_evaluate("DANGER_MINT_1")
    assert veto["decision"] == "veto"
    assert veto["ledger_balance_sol"] == 9.9  # persisted across sessions
    blocked = lab2.trading_paper_trade("DANGER_MINT_1", 0.1)
    assert blocked["success"] is False
    assert blocked["ledger_balance_sol"] == 9.9
    lab2.close()
    assert (base / "trading_paper.db").exists()


def test_sdk_old_methods_unchanged(tmp_path, monkeypatch):
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    lab = SuperIntelligenceLab(base_dir=tmp_path / "lab")
    result = lab.run("echo hello labs")
    assert result["answer_source"] == "fallback"
    lab.remember("goal", "build an agent framework", section="goals")
    assert lab.profile()["goals"]["goal"] == "build an agent framework"
    assert lab.recall("hello")
    assert lab.forget("goal") is True
    lab.close()


def test_mock_data_shape():
    from pathlib import Path

    path = (
        Path(__file__).resolve().parent.parent / "data" / "mock_tokens.json"
    )
    tokens = json.loads(path.read_text(encoding="utf-8"))["tokens"]
    assert len(tokens) == 5
    levels = [t["risk_level"] for t in tokens]
    assert levels.count("SAFE") == 2
    assert levels.count("WARNING") == 2
    assert levels.count("DANGER") == 1

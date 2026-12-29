from packages.verticals.trading.agents.auditor import Auditor
from packages.verticals.trading.agents.ghost import GhostScanner
from packages.verticals.trading.agents.snake import Snake
from packages.verticals.trading.core.policy import RiskPolicy


def _review(mint, size=0.1, policy=None, daily_loss=0.0):
    policy = policy or RiskPolicy()
    candidate = GhostScanner().get(mint)
    edge = Snake(policy).evaluate(candidate, size) if candidate else None
    return Auditor(policy).review(
        candidate, edge, size, daily_loss_sol=daily_loss, mint=mint
    )


def test_auditor_approves_safe_mint():
    decision = _review("SAFE_MINT_1")
    assert decision.approved is True
    assert decision.decision == "approve"


def test_auditor_vetoes_danger_with_reasons():
    decision = _review("DANGER_MINT_1")
    assert decision.approved is False
    assert decision.decision == "veto"
    assert any("DANGER" in r for r in decision.reasons)
    assert any("mint authority" in r for r in decision.reasons)


def test_auditor_vetoes_warning_by_default_policy():
    decision = _review("WARNING_MINT_1")
    assert decision.approved is False
    assert any("WARNING" in r for r in decision.reasons)


def test_auditor_vetoes_unknown_mint_fail_closed():
    decision = _review("UNKNOWN_MINT")
    assert decision.approved is False
    assert any("fail-closed" in r for r in decision.reasons)


def test_auditor_vetoes_oversized_ticket():
    decision = _review("SAFE_MINT_1", size=1.0)
    assert decision.approved is False
    assert any("max_ticket_sol" in r for r in decision.reasons)


def test_auditor_vetoes_when_daily_loss_limit_reached():
    decision = _review("SAFE_MINT_1", daily_loss=1.0)
    assert decision.approved is False
    assert any("daily loss" in r for r in decision.reasons)


def test_auditor_vetoes_low_score_and_thin_edge_via_policy():
    strict = RiskPolicy(min_score=95, min_net_edge_bps=500)
    decision = _review("SAFE_MINT_1", policy=strict)
    assert decision.approved is False
    assert any("min_score" in r for r in decision.reasons)
    assert any("net edge" in r for r in decision.reasons)

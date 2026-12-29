from packages.verticals.trading.agents.ghost import GhostScanner
from packages.verticals.trading.agents.snake import Snake
from packages.verticals.trading.core.policy import RiskPolicy


def _candidate(mint):
    return GhostScanner().get(mint)


def test_snake_net_edge_subtracts_fee_slippage_buffer():
    edge = Snake().evaluate(_candidate("SAFE_MINT_1"), size_sol=0.1)
    assert edge.gross_edge_bps == 450
    assert edge.net_edge_bps == 450 - 2*25 - 30 - 25
    assert edge.profitable is True
    assert edge.net_edge_sol_estimate == 0.1 * 345 / 10_000


def test_snake_danger_bait_edge_still_computed_honestly():
    # DANGER has the biggest gross edge; Snake reports net, the
    # Auditor is what vetoes it — edge alone never approves.
    edge = Snake().evaluate(_candidate("DANGER_MINT_1"))
    assert edge.net_edge_bps == 900 - 2*50 - 300 - 25


def test_snake_unprofitable_below_min_net_edge():
    policy = RiskPolicy(min_net_edge_bps=500)
    edge = Snake(policy).evaluate(_candidate("SAFE_MINT_1"))
    assert edge.profitable is False


def test_snake_buffer_is_policy_driven():
    edge = Snake(RiskPolicy(buffer_bps=100)).evaluate(_candidate("SAFE_MINT_1"))
    assert edge.buffer_bps == 100
    assert edge.net_edge_bps == 450 - 2*25 - 30 - 100

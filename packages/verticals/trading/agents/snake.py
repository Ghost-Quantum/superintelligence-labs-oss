"""Snake: net edge calculation. Gross edge means nothing until
both legs' fees, slippage, and a safety buffer are subtracted.

Adopted from the agentic-dollar-lab Snake: recompute gross spread
from buy/sell prices when present instead of trusting a claimed
edge, charge fees on both legs, sanity-ceiling absurd spreads, and
verify scan evidence digests before trusting candidates.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from packages.verticals.trading.agents.ghost import TokenCandidate, evidence_digest
from packages.verticals.trading.core.policy import RiskPolicy


@dataclass
class EdgeResult:
    mint: str
    gross_edge_bps: float
    fee_bps: float  # total, both legs
    slippage_bps: float
    buffer_bps: float
    net_edge_bps: float
    size_sol: float
    net_edge_sol_estimate: float
    profitable: bool
    fee_bps_per_leg: float = 0.0
    gross_recomputed: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class Snake:
    def __init__(self, policy: RiskPolicy | None = None) -> None:
        self.policy = policy or RiskPolicy()

    @staticmethod
    def verify_digest(
        candidates: list[dict[str, Any]], claimed_digest: str
    ) -> bool:
        """True only when the claimed scan digest recomputes exactly."""
        return bool(claimed_digest) and evidence_digest(candidates) == claimed_digest

    def evaluate(
        self, candidate: TokenCandidate, size_sol: float = 0.1
    ) -> EdgeResult:
        recomputed = False
        gross_bps = candidate.expected_edge_bps
        if (
            candidate.buy_price_sol
            and candidate.sell_price_sol
            and candidate.buy_price_sol > 0
        ):
            gross_bps = (
                (candidate.sell_price_sol - candidate.buy_price_sol)
                / candidate.buy_price_sol
                * 10_000
            )
            recomputed = True
        fees_total_bps = candidate.fee_bps * 2  # buy leg + sell leg
        net_bps = (
            gross_bps
            - fees_total_bps
            - candidate.slippage_bps
            - self.policy.buffer_bps
        )
        return EdgeResult(
            mint=candidate.mint,
            gross_edge_bps=round(gross_bps, 6),
            fee_bps=fees_total_bps,
            slippage_bps=candidate.slippage_bps,
            buffer_bps=self.policy.buffer_bps,
            net_edge_bps=round(net_bps, 6),
            size_sol=size_sol,
            net_edge_sol_estimate=round(size_sol * net_bps / 10_000, 10),
            profitable=(
                net_bps >= self.policy.min_net_edge_bps
                and gross_bps <= self.policy.max_raw_edge_bps
            ),
            fee_bps_per_leg=candidate.fee_bps,
            gross_recomputed=recomputed,
        )

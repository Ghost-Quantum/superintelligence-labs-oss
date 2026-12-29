"""Orion: paper execution. Prepares an order, fills it in the paper
ledger only after Auditor approval. No live trading, no signing."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from packages.verticals.trading.agents.ghost import TokenCandidate
from packages.verticals.trading.agents.snake import EdgeResult
from packages.verticals.trading.core.paper import PaperLedger


@dataclass
class PaperOrder:
    mint: str
    symbol: str
    size_sol: float
    price_sol: float
    fee_bps: float
    net_edge_bps: float
    slippage_bps: float = 0.0


class OrionPaperExecutor:
    def __init__(self, ledger: PaperLedger) -> None:
        self.ledger = ledger

    def prepare(
        self, candidate: TokenCandidate, edge: EdgeResult, size_sol: float
    ) -> PaperOrder:
        """Quote/intent only — nothing is filled here."""
        return PaperOrder(
            mint=candidate.mint,
            symbol=candidate.symbol,
            size_sol=size_sol,
            price_sol=candidate.price_sol,
            fee_bps=candidate.fee_bps,
            net_edge_bps=edge.net_edge_bps,
            slippage_bps=candidate.slippage_bps,
        )

    def execute(self, order: PaperOrder, approved: bool) -> dict[str, Any]:
        if not approved:
            raise PermissionError(
                "paper execute refused: Auditor did not approve (fail-closed)"
            )
        return self.ledger.record_fill(
            mint=order.mint,
            symbol=order.symbol,
            size_sol=order.size_sol,
            price_sol=order.price_sol,
            fee_bps=order.fee_bps,
            net_edge_bps=order.net_edge_bps,
            slippage_bps=order.slippage_bps,
        )

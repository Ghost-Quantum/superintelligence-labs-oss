"""Trading flow: Ghost -> Snake -> Orion (prepare) -> Auditor.

Orion only *prepares* the paper order before the Auditor runs; the
fill happens exclusively after an approve decision. Any veto, any
unknown mint, any missing data: no fill (fail-closed).
"""
from __future__ import annotations

from typing import Any

from packages.verticals.trading.agents.auditor import Auditor
from packages.verticals.trading.agents.ghost import GhostScanner, evidence_digest
from packages.verticals.trading.agents.orion import OrionPaperExecutor
from packages.verticals.trading.agents.snake import Snake
from packages.verticals.trading.core.paper import PaperLedger
from packages.verticals.trading.core.policy import KillSwitch, RiskPolicy

DEFAULT_SIZE_SOL = 0.1


class TradingOrchestrator:
    def __init__(
        self,
        scanner: GhostScanner | None = None,
        policy: RiskPolicy | None = None,
        ledger: PaperLedger | None = None,
        kill_switch: KillSwitch | None = None,
    ) -> None:
        self.policy = policy or RiskPolicy()
        self.scanner = scanner or GhostScanner()
        self.snake = Snake(self.policy)
        self.auditor = Auditor(self.policy, kill_switch=kill_switch)
        self.ledger = ledger or PaperLedger()
        self.orion = OrionPaperExecutor(self.ledger)

    def scan(self, query: str = "") -> list[dict[str, Any]]:
        return [c.to_dict() for c in self.scanner.scan(query)]

    def evaluate(self, mint: str, size_sol: float = DEFAULT_SIZE_SOL) -> dict[str, Any]:
        """Ghost -> Snake -> Orion prepare -> Auditor. No fill."""
        candidate = self.scanner.get(mint)
        edge = self.snake.evaluate(candidate, size_sol) if candidate else None
        order = (
            self.orion.prepare(candidate, edge, size_sol)
            if candidate and edge
            else None
        )
        positions = self.ledger.positions()
        decision = self.auditor.review(
            candidate,
            edge,
            size_sol,
            daily_loss_sol=self.ledger.daily_loss_sol(),
            mint=mint,
            open_positions=len(positions),
            is_new_position=mint not in positions,
        )
        return {
            "mint": mint,
            "candidate": candidate.to_dict() if candidate else None,
            "edge": edge.to_dict() if edge else None,
            "order_prepared": order is not None,
            "decision": decision.decision,
            "approved": decision.approved,
            "reasons": decision.reasons,
            "checks": decision.checks,
            "evidence_digest": evidence_digest(
                [candidate.to_dict()] if candidate else []
            ),
            "stages": ["ghost", "snake", "orion:prepare", "auditor"],
            "_order": order,
            "_decision": decision,
        }

    def risk_gate(self, mint: str, size_sol: float = DEFAULT_SIZE_SOL) -> dict[str, Any]:
        result = self.evaluate(mint, size_sol)
        return {
            "mint": mint,
            "decision": result["decision"],
            "approved": result["approved"],
            "reasons": result["reasons"],
            "score": result["candidate"]["score"] if result["candidate"] else None,
            "net_edge_bps": result["edge"]["net_edge_bps"] if result["edge"] else None,
        }

    def paper_trade(self, mint: str, size_sol: float = DEFAULT_SIZE_SOL) -> dict[str, Any]:
        """Evaluate, then paper-fill only on Auditor approve."""
        result = self.evaluate(mint, size_sol)
        base = {
            "mint": mint,
            "decision": result["decision"],
            "approved": result["approved"],
            "reasons": result["reasons"],
            "candidate": result["candidate"],
            "edge": result["edge"],
            "ledger_balance_sol": self.ledger.balance_sol(),
        }
        if not result["approved"]:
            return {**base, "success": False, "receipt": None}
        try:
            receipt = self.orion.execute(result["_order"], approved=True)
        except (PermissionError, ValueError) as exc:
            return {
                **base,
                "success": False,
                "receipt": None,
                "reasons": [*result["reasons"], str(exc)],
            }
        return {
            **base,
            "success": True,
            "receipt": receipt,
            "ledger_balance_sol": self.ledger.balance_sol(),
        }

    def paper_sell(
        self,
        mint: str,
        amount_tokens: float | None = None,
        price_sol: float | None = None,
    ) -> dict[str, Any]:
        """Paper exit. Selling reduces risk, so the Auditor/kill
        switch do not block it; price defaults to the candidate's
        mock price. ``amount_tokens=None`` sells the whole position."""
        candidate = self.scanner.get(mint)
        held = self.ledger.positions().get(mint, 0.0)
        amount = held if amount_tokens is None else amount_tokens
        price = price_sol
        if price is None and candidate is not None:
            price = candidate.sell_price_sol or candidate.price_sol
        base = {
            "mint": mint,
            "decision": "sell",
            "ledger_balance_sol": self.ledger.balance_sol(),
        }
        if held <= 0:
            return {**base, "success": False, "receipt": None,
                    "reasons": [f"no open paper position for {mint!r}"]}
        if price is None or price <= 0:
            return {**base, "success": False, "receipt": None,
                    "reasons": ["no price available for paper sell (fail-closed)"]}
        try:
            receipt = self.ledger.record_sell(
                mint=mint,
                amount_tokens=amount,
                price_sol=price,
                fee_bps=candidate.fee_bps if candidate else 0.0,
                symbol=candidate.symbol if candidate else "",
                slippage_bps=candidate.slippage_bps if candidate else 0.0,
            )
        except ValueError as exc:
            return {**base, "success": False, "receipt": None,
                    "reasons": [str(exc)]}
        return {
            **base,
            "success": True,
            "receipt": receipt,
            "reasons": ["paper exit filled"],
            "ledger_balance_sol": self.ledger.balance_sol(),
        }

    def mark_to_market(
        self,
        prices_sol: dict[str, float] | None = None,
        live: bool = False,
        price_provider: Any = None,
    ) -> dict[str, Any]:
        """Equity snapshot.

        Default prices: candidate sell/mock prices. ``live=True``
        fetches read-only live SOL prices (DexScreener adapter or
        an injected ``price_provider(mint) -> float``); a failed or
        non-positive live price leaves the position unpriced
        (``priced=False``), never silently valued at 0. Explicit
        ``prices_sol`` always overrides.
        """
        prices: dict[str, float] = {}
        provider = price_provider
        if live and provider is None:
            adapter = getattr(self.scanner, "_adapter", None)
            fetch_price = getattr(adapter, "fetch_price_sol", None)
            provider = fetch_price
        for mint in self.ledger.positions():
            if live:
                if provider is None:
                    continue
                try:
                    price = float(provider(mint))
                except Exception:
                    continue  # unpriced, named in unpriced_mints
                if price > 0:
                    prices[mint] = price
                continue
            candidate = self.scanner.get(mint)
            if candidate is not None:
                prices[mint] = candidate.sell_price_sol or candidate.price_sol
        if prices_sol:
            prices.update(prices_sol)
        return self.ledger.mark_to_market(prices)

    def public_evaluate(self, mint: str, size_sol: float = DEFAULT_SIZE_SOL) -> dict[str, Any]:
        """evaluate() without internal objects (JSON-safe)."""
        result = self.evaluate(mint, size_sol)
        return {k: v for k, v in result.items() if not k.startswith("_")}

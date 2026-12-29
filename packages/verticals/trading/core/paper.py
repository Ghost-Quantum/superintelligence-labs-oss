"""Paper ledger: SQLite record of simulated fills. No live trading,
no signing, no keys — a fill here is just a row and a balance.

Buy and sell legs with realized PnL (average cost basis), so the
daily-loss gate reads real paper losses instead of always zero —
the round-trip pattern from the agentic-dollar-lab paper adapter.
"""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path
from typing import Any

_SCHEMA = """
CREATE TABLE IF NOT EXISTS paper_fills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    mint TEXT NOT NULL,
    symbol TEXT NOT NULL DEFAULT '',
    size_sol REAL NOT NULL,
    price_sol REAL NOT NULL,
    amount_tokens REAL NOT NULL,
    fee_sol REAL NOT NULL DEFAULT 0,
    net_edge_bps REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'filled',
    side TEXT NOT NULL DEFAULT 'buy',
    realized_pnl_sol REAL NOT NULL DEFAULT 0,
    slippage_bps REAL NOT NULL DEFAULT 0
);
"""


class PaperLedger:
    """Paper account. ``path=':memory:'`` or a file for persistence
    across sessions. Balance = starting balance minus total spent."""

    def __init__(
        self,
        path: str | Path = ":memory:",
        starting_balance_sol: float = 10.0,
    ) -> None:
        self.path = str(path)
        self.starting_balance_sol = float(starting_balance_sol)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA)
        self._migrate()
        self._conn.commit()

    def _migrate(self) -> None:
        columns = {
            row["name"]
            for row in self._conn.execute("PRAGMA table_info(paper_fills)")
        }
        if "side" not in columns:
            self._conn.execute(
                "ALTER TABLE paper_fills ADD COLUMN side TEXT NOT NULL DEFAULT 'buy'"
            )
        if "realized_pnl_sol" not in columns:
            self._conn.execute(
                "ALTER TABLE paper_fills"
                " ADD COLUMN realized_pnl_sol REAL NOT NULL DEFAULT 0"
            )
        if "slippage_bps" not in columns:
            self._conn.execute(
                "ALTER TABLE paper_fills"
                " ADD COLUMN slippage_bps REAL NOT NULL DEFAULT 0"
            )

    def record_fill(
        self,
        mint: str,
        symbol: str,
        size_sol: float,
        price_sol: float,
        fee_bps: float = 0.0,
        net_edge_bps: float = 0.0,
        slippage_bps: float = 0.0,
    ) -> dict[str, Any]:
        if size_sol <= 0:
            raise ValueError("size_sol must be positive")
        if price_sol <= 0:
            raise ValueError("price_sol must be positive")
        if size_sol > self.balance_sol():
            raise ValueError(
                f"insufficient paper balance: {self.balance_sol():.6f} SOL"
            )
        if fee_bps < 0 or slippage_bps < 0:
            raise ValueError("fee_bps/slippage_bps must not be negative")
        fee_sol = size_sol * fee_bps / 10_000
        # Half the round-trip slippage is paid on this leg: the buy
        # fills above the quoted price. Tokens are net of the fee;
        # balance drops by exactly size_sol.
        effective_price = price_sol * (1 + slippage_bps / 20_000)
        amount_tokens = (size_sol - fee_sol) / effective_price
        cur = self._conn.execute(
            "INSERT INTO paper_fills"
            " (ts, mint, symbol, size_sol, price_sol, amount_tokens,"
            "  fee_sol, net_edge_bps, status, side, slippage_bps)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'filled', 'buy', ?)",
            (
                time.time(),
                mint,
                symbol,
                size_sol,
                price_sol,
                amount_tokens,
                fee_sol,
                net_edge_bps,
                slippage_bps,
            ),
        )
        self._conn.commit()
        return {
            "receipt_id": int(cur.lastrowid),
            "mint": mint,
            "symbol": symbol,
            "size_sol": size_sol,
            "price_sol": price_sol,
            "amount_tokens": amount_tokens,
            "fee_sol": fee_sol,
            "slippage_bps": slippage_bps,
            "effective_price_sol": effective_price,
            "net_edge_bps": net_edge_bps,
            "status": "filled",
            "paper": True,
            "balance_sol": self.balance_sol(),
        }

    def record_sell(
        self,
        mint: str,
        amount_tokens: float,
        price_sol: float,
        fee_bps: float = 0.0,
        symbol: str = "",
        slippage_bps: float = 0.0,
    ) -> dict[str, Any]:
        """Paper sell against an open position (average cost basis).

        Proceeds are net of the sell-leg fee; realized PnL is
        proceeds minus the cost basis of the tokens sold.
        """
        if amount_tokens <= 0:
            raise ValueError("amount_tokens must be positive")
        if price_sol <= 0:
            raise ValueError("price_sol must be positive")
        held = self.positions().get(mint, 0.0)
        if amount_tokens > held + 1e-12:
            raise ValueError(
                f"cannot sell {amount_tokens} of {mint}: position is {held}"
            )
        if fee_bps < 0 or slippage_bps < 0:
            raise ValueError("fee_bps/slippage_bps must not be negative")
        avg_cost = self._average_cost_sol(mint)
        # Other half of round-trip slippage: sell fills below quote.
        effective_price = price_sol * (1 - slippage_bps / 20_000)
        if effective_price <= 0:
            raise ValueError("slippage makes effective sell price non-positive")
        gross_proceeds = amount_tokens * effective_price
        fee_sol = gross_proceeds * fee_bps / 10_000
        proceeds = gross_proceeds - fee_sol
        realized_pnl = proceeds - amount_tokens * avg_cost
        cur = self._conn.execute(
            "INSERT INTO paper_fills"
            " (ts, mint, symbol, size_sol, price_sol, amount_tokens,"
            "  fee_sol, net_edge_bps, status, side, realized_pnl_sol, slippage_bps)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, 0, 'filled', 'sell', ?, ?)",
            (
                time.time(),
                mint,
                symbol,
                proceeds,
                price_sol,
                amount_tokens,
                fee_sol,
                realized_pnl,
                slippage_bps,
            ),
        )
        self._conn.commit()
        return {
            "receipt_id": int(cur.lastrowid),
            "mint": mint,
            "symbol": symbol,
            "side": "sell",
            "amount_tokens": amount_tokens,
            "price_sol": price_sol,
            "proceeds_sol": round(proceeds, 10),
            "fee_sol": fee_sol,
            "slippage_bps": slippage_bps,
            "effective_price_sol": effective_price,
            "realized_pnl_sol": round(realized_pnl, 10),
            "status": "filled",
            "paper": True,
            "balance_sol": self.balance_sol(),
            "remaining_tokens": round(self.positions().get(mint, 0.0), 10),
        }

    def _average_cost_sol(self, mint: str) -> float:
        row = self._conn.execute(
            "SELECT COALESCE(SUM(size_sol), 0) AS spent,"
            " COALESCE(SUM(amount_tokens), 0) AS amount"
            " FROM paper_fills WHERE mint = ? AND side = 'buy'",
            (mint,),
        ).fetchone()
        amount = float(row["amount"])
        return float(row["spent"]) / amount if amount > 0 else 0.0

    def total_spent_sol(self) -> float:
        row = self._conn.execute(
            "SELECT COALESCE(SUM(size_sol), 0) AS spent"
            " FROM paper_fills WHERE side = 'buy'"
        ).fetchone()
        return float(row["spent"])

    def total_proceeds_sol(self) -> float:
        row = self._conn.execute(
            "SELECT COALESCE(SUM(size_sol), 0) AS proceeds"
            " FROM paper_fills WHERE side = 'sell'"
        ).fetchone()
        return float(row["proceeds"])

    def balance_sol(self) -> float:
        return round(
            self.starting_balance_sol
            - self.total_spent_sol()
            + self.total_proceeds_sol(),
            10,
        )

    def daily_loss_sol(self) -> float:
        """Realized paper loss over the last 24h (0 when net >= 0)."""
        row = self._conn.execute(
            "SELECT COALESCE(SUM(realized_pnl_sol), 0) AS pnl"
            " FROM paper_fills WHERE side = 'sell' AND ts >= ?",
            (time.time() - 86_400,),
        ).fetchone()
        pnl = float(row["pnl"])
        return round(-pnl, 10) if pnl < 0 else 0.0

    def realized_pnl_sol(self) -> float:
        row = self._conn.execute(
            "SELECT COALESCE(SUM(realized_pnl_sol), 0) AS pnl"
            " FROM paper_fills WHERE side = 'sell'"
        ).fetchone()
        return round(float(row["pnl"]), 10)

    def mark_to_market(
        self, prices_sol: dict[str, float]
    ) -> dict[str, Any]:
        """Value open positions at supplied prices.

        Positions without a supplied positive price are reported
        with ``priced=False`` and excluded from equity — never
        silently valued at cost or zero in the totals that matter:
        ``equity_sol`` counts cash plus priced positions only, and
        ``unpriced_mints`` names what is missing.
        """
        positions: dict[str, dict[str, Any]] = {}
        positions_value = 0.0
        unrealized = 0.0
        unpriced: list[str] = []
        for mint, amount in self.positions().items():
            avg_cost = self._average_cost_sol(mint)
            cost_basis = amount * avg_cost
            price = prices_sol.get(mint)
            if price is None or price <= 0:
                unpriced.append(mint)
                positions[mint] = {
                    "amount_tokens": amount,
                    "avg_cost_sol": avg_cost,
                    "cost_basis_sol": round(cost_basis, 10),
                    "mark_price_sol": None,
                    "market_value_sol": None,
                    "unrealized_pnl_sol": None,
                    "priced": False,
                }
                continue
            market_value = amount * price
            position_unrealized = market_value - cost_basis
            positions_value += market_value
            unrealized += position_unrealized
            positions[mint] = {
                "amount_tokens": amount,
                "avg_cost_sol": avg_cost,
                "cost_basis_sol": round(cost_basis, 10),
                "mark_price_sol": price,
                "market_value_sol": round(market_value, 10),
                "unrealized_pnl_sol": round(position_unrealized, 10),
                "priced": True,
            }
        cash = self.balance_sol()
        return {
            "cash_sol": cash,
            "positions": positions,
            "positions_value_sol": round(positions_value, 10),
            "unrealized_pnl_sol": round(unrealized, 10),
            "realized_pnl_sol": self.realized_pnl_sol(),
            "equity_sol": round(cash + positions_value, 10),
            "unpriced_mints": unpriced,
            "paper": True,
        }

    def fills(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT * FROM paper_fills ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(row) for row in rows]

    def positions(self) -> dict[str, float]:
        rows = self._conn.execute(
            "SELECT mint,"
            " SUM(CASE WHEN side = 'buy' THEN amount_tokens"
            "          ELSE -amount_tokens END) AS amount"
            " FROM paper_fills GROUP BY mint"
        ).fetchall()
        return {
            row["mint"]: amount
            for row in rows
            if (amount := round(float(row["amount"]), 10)) > 0
        }

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "PaperLedger":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

"""Trading demo via SDK: buy -> mark-to-market -> sell -> PnL,
then a fail-closed veto in a second session.

Session 1: evaluate SAFE_MINT_1 -> approve -> paper buy ->
           mark-to-market (unrealized PnL, equity) -> paper sell
           -> realized PnL.
Session 2: new SDK object, same base_dir -> evaluate DANGER_MINT_1
           -> veto with reasons; balance unchanged by the veto.

Paper only, mock data, offline. No live trading, no signing.

    python3 -m examples.trading_demo
"""
from __future__ import annotations

import tempfile
from pathlib import Path

from packages.core import MockProvider
from packages.sdk import SuperIntelligenceLab


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="superintelligence-labs-trading-") as tmp:
        base_dir = Path(tmp) / "lab"

        print("=== Session 1: buy -> mark-to-market -> sell -> PnL ===")
        lab1 = SuperIntelligenceLab(base_dir=base_dir, provider=MockProvider())
        evaluation1 = lab1.trading_evaluate("SAFE_MINT_1")
        print(f"mint     : {evaluation1['mint']}")
        print(f"decision : {evaluation1['decision']}")
        print(f"reason   : {'; '.join(evaluation1['reasons'])}")
        buy = lab1.trading_paper_trade("SAFE_MINT_1", 0.1)
        print(f"buy      : {buy['receipt']}")
        mtm = lab1.trading_mark_to_market()
        position = mtm["positions"]["SAFE_MINT_1"]
        print(
            f"mark     : {position['amount_tokens']} token @ "
            f"{position['mark_price_sol']} SOL = "
            f"{position['market_value_sol']} SOL, unrealized PnL "
            f"{mtm['unrealized_pnl_sol']:+.8f} SOL, equity {mtm['equity_sol']} SOL"
        )
        sell = lab1.trading_paper_sell("SAFE_MINT_1")
        print(f"sell     : {sell['receipt']}")
        print(
            f"PnL      : realized {sell['receipt']['realized_pnl_sol']:+.8f} SOL, "
            f"balance {sell['ledger_balance_sol']} SOL (paper, start 10.0)"
        )
        lab1.close()

        print()
        print("=== Session 2: new SDK object, DANGER_MINT_1 -> veto ===")
        lab2 = SuperIntelligenceLab(base_dir=base_dir, provider=MockProvider())
        evaluation2 = lab2.trading_evaluate("DANGER_MINT_1")
        failed = [c["name"] for c in evaluation2["checks"] if not c["ok"]]
        print(f"mint     : {evaluation2['mint']}")
        print(f"decision : {evaluation2['decision']}")
        print(f"failed   : {len(failed)}/{len(evaluation2['checks'])} checks: {', '.join(failed)}")
        blocked = lab2.trading_paper_trade("DANGER_MINT_1", 0.1)
        print(f"receipt  : {blocked['receipt']}")
        print(f"balance  : {blocked['ledger_balance_sol']} SOL (paper, unchanged by veto)")
        lab2.close()

        ok = (
            evaluation1["decision"] == "approve"
            and buy["success"]
            and mtm["unrealized_pnl_sol"] > 0
            and sell["success"]
            and sell["receipt"]["realized_pnl_sol"] > 0
            and evaluation2["decision"] == "veto"
            and not blocked["success"]
            and blocked["receipt"] is None
            and blocked["ledger_balance_sol"] == sell["ledger_balance_sol"]
        )
        print()
        print(f"trading demo (buy/MTM/sell/PnL + veto): {'OK' if ok else 'FAILED'}")
        return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

import pytest

from packages.verticals.trading.agents.ghost import GhostScanner
from packages.verticals.trading.agents.orion import OrionPaperExecutor
from packages.verticals.trading.agents.snake import Snake
from packages.verticals.trading.core.paper import PaperLedger


def _order(ledger, mint="SAFE_MINT_1", size=0.1):
    candidate = GhostScanner().get(mint)
    edge = Snake().evaluate(candidate, size)
    return OrionPaperExecutor(ledger).prepare(candidate, edge, size)


def test_orion_prepare_does_not_fill():
    ledger = PaperLedger()
    order = _order(ledger)
    assert order.mint == "SAFE_MINT_1"
    assert ledger.balance_sol() == 10.0
    assert ledger.fills() == []
    ledger.close()


def test_orion_execute_approved_paper_fill_receipt():
    ledger = PaperLedger()
    executor = OrionPaperExecutor(ledger)
    receipt = executor.execute(_order(ledger), approved=True)
    assert receipt["status"] == "filled"
    assert receipt["paper"] is True
    assert receipt["amount_tokens"] == pytest.approx(99.6006, abs=1e-4)  # net fee + half-slippage
    assert receipt["balance_sol"] == 9.9
    assert ledger.positions()["SAFE_MINT_1"] == pytest.approx(99.6006, abs=1e-4)
    ledger.close()


def test_orion_execute_refuses_without_approval():
    ledger = PaperLedger()
    executor = OrionPaperExecutor(ledger)
    with pytest.raises(PermissionError):
        executor.execute(_order(ledger), approved=False)
    assert ledger.fills() == []
    assert ledger.balance_sol() == 10.0
    ledger.close()


def test_paper_ledger_persists_across_objects(tmp_path):
    path = tmp_path / "trading_paper.db"
    first = PaperLedger(path)
    OrionPaperExecutor(first).execute(_order(first), approved=True)
    first.close()
    second = PaperLedger(path)
    assert second.balance_sol() == 9.9
    assert len(second.fills()) == 1
    second.close()


def test_paper_ledger_rejects_overspend_and_bad_size():
    ledger = PaperLedger(starting_balance_sol=0.05)
    with pytest.raises(ValueError):
        ledger.record_fill("SAFE_MINT_1", "SAFE1", 0.1, 0.001)
    with pytest.raises(ValueError):
        ledger.record_fill("SAFE_MINT_1", "SAFE1", 0, 0.001)
    ledger.close()

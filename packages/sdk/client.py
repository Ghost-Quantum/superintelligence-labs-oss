"""Minimal SDK client: one object, five verbs.

    lab = SuperIntelligenceLab(base_dir="~/.superintelligence-labs")
    lab.remember("goal", "build an agent framework")
    print(lab.run("echo hello labs"))
    print(lab.recall("hello"))
    print(lab.profile())
    lab.forget("goal")
    lab.close()

State lives under ``base_dir`` (``memory.db`` + ``profile.json``),
so a new client on the same directory recalls across sessions.
``provider=None`` uses ``LLM_API_KEY`` from the environment when
present and falls back to rule-based planning + deterministic
answers when it is not. Pass a ``MockProvider`` for offline use.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from packages.commerce import Marketplace
from packages.core import Agent, provider_from_env
from packages.memory import EpisodicMemory, ProfileStore
from packages.sdk.types import MemoryHit, Profile, RunResult
from packages.tools import build_default_registry
from packages.verticals.trading import PaperLedger, TradingOrchestrator
from packages.verticals.trading.core.policy import KillSwitch


class SuperIntelligenceLab:
    def __init__(
        self,
        base_dir: str | Path = ".superintelligence-labs",
        provider: Any = None,
        agent_name: str = "agent-1",
    ) -> None:
        self.base_dir = Path(base_dir).expanduser()
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self._memory = EpisodicMemory(self.base_dir / "memory.db")
        self._profile = ProfileStore(self.base_dir / "profile.json")
        self._agent = Agent(
            name=agent_name,
            registry=build_default_registry(),
            memory=self._memory,
            profile=self._profile,
            llm_provider=provider if provider is not None else provider_from_env(),
        )
        # Trading vertical: paper ledger persists in base_dir so
        # balance/positions survive across SDK sessions.
        self._trading_ledger = PaperLedger(self.base_dir / "trading_paper.db")
        # Kill switch: env TRADING_KILL_SWITCH or a KILL_SWITCH file
        # in base_dir engages it; buys veto, paper sells still allowed.
        self._trading = TradingOrchestrator(
            ledger=self._trading_ledger,
            kill_switch=KillSwitch(path=self.base_dir / "KILL_SWITCH"),
        )
        # Agent commerce: paper-credit marketplace persists in base_dir.
        self._commerce = Marketplace(self.base_dir / "commerce.db")

    def run(self, task: str) -> dict[str, Any]:
        """Run one task; returns a plain dict (see RunResult)."""
        result = self._agent.run(task)
        return RunResult(
            task=result.task,
            output=result.output,
            answer=result.answer,
            plan_source=result.plan_source,
            answer_source=result.answer_source,
            success=result.success,
        ).to_dict()

    def recall(self, query: str, top_k: int = 3) -> list[dict[str, Any]]:
        """Semantic recall over past episodes, best first."""
        hits = self._memory.semantic_recall(query, top_k=top_k)
        return [
            MemoryHit(
                task=hit.get("task", ""),
                result=hit.get("result", ""),
                score=float(hit.get("score", 0.0)),
                agent=hit.get("agent", ""),
            ).to_dict()
            for hit in hits
        ]

    def profile(self) -> dict[str, Any]:
        """Structured profile: facts / preferences / goals."""
        return Profile.from_dict(self._profile.get_profile()).to_dict()

    def remember(self, key: str, value: str, section: str = "facts") -> None:
        """Save a profile fact (secret-redacted before storing)."""
        self._profile.remember_fact(key, value, section=section)

    def forget(self, key: str, section: str | None = None) -> bool:
        """Remove a profile fact; True when something was removed."""
        return self._profile.forget_fact(key, section=section)

    # -- trading vertical (paper-only, fail-closed) ---------------------
    def trading_scan(self, mint: str) -> dict[str, Any]:
        """Token candidates matching ``mint``/query, safest first."""
        return {"query": mint, "candidates": self._trading.scan(mint)}

    def trading_evaluate(
        self, mint: str, size_sol: float = 0.1
    ) -> dict[str, Any]:
        """Ghost -> Snake -> Orion prepare -> Auditor. No fill."""
        result = self._trading.public_evaluate(mint, size_sol)
        result["ledger_balance_sol"] = self._trading_ledger.balance_sol()
        return result

    def trading_paper_trade(self, mint: str, size: float) -> dict[str, Any]:
        """Paper fill only when the Auditor approves; else veto."""
        return self._trading.paper_trade(mint, size)

    def trading_mark_to_market(
        self,
        prices_sol: dict[str, float] | None = None,
        live: bool = False,
    ) -> dict[str, Any]:
        """Paper equity: cash + positions at mark, realized/unrealized
        PnL. ``live=True`` marks at read-only live prices; failures
        leave positions unpriced instead of valuing them at 0."""
        return self._trading.mark_to_market(prices_sol, live=live)

    def trading_paper_sell(
        self,
        mint: str,
        amount_tokens: float | None = None,
        price_sol: float | None = None,
    ) -> dict[str, Any]:
        """Paper exit with realized PnL; sells whole position by default."""
        return self._trading.paper_sell(mint, amount_tokens, price_sol)

    # -- agent commerce (paper credits only) -------------------------
    def commerce_register_agent(self, name: str, owner: str,
                                capabilities: list[str] | None = None) -> dict[str, Any]:
        return self._commerce.register_agent(name, owner, capabilities)

    def commerce_grant_paper_credits(self, agent_id: str, amount: float) -> dict[str, Any]:
        return self._commerce.grant_paper_credits(agent_id, amount)

    def commerce_balance(self, agent_id: str) -> dict[str, Any]:
        return self._commerce.balance(agent_id)

    def commerce_list_service(self, provider_id: str, name: str,
                              description: str, price_credits: float,
                              risk_level: str = "SAFE") -> dict[str, Any]:
        return self._commerce.list_service(
            provider_id, name, description, price_credits, risk_level)

    def commerce_catalog(self) -> list[dict[str, Any]]:
        return self._commerce.catalog()

    def commerce_quote(self, buyer_id: str, service_id: str) -> dict[str, Any]:
        return self._commerce.quote(buyer_id, service_id)

    def commerce_fund_escrow(self, buyer_id: str, invoice_id: str) -> dict[str, Any]:
        return self._commerce.fund_escrow(buyer_id, invoice_id)

    def commerce_deliver(self, provider_id: str, invoice_id: str,
                         evidence: str) -> dict[str, Any]:
        return self._commerce.deliver(provider_id, invoice_id, evidence)

    def commerce_accept(self, buyer_id: str, invoice_id: str,
                        rating: int | None = None) -> dict[str, Any]:
        return self._commerce.accept(buyer_id, invoice_id, rating)

    def commerce_reputation(self, agent_id: str) -> dict[str, Any]:
        return self._commerce.reputation(agent_id)

    def commerce_audit_verify(self) -> dict[str, Any]:
        return self._commerce.audit_verify()

    def close(self) -> None:
        self._memory.close()
        self._trading_ledger.close()
        self._commerce.close()

    def __enter__(self) -> "SuperIntelligenceLab":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

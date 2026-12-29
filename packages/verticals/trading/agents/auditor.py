"""Auditor: fail-closed risk gate. Approve is earned; every doubt
is a veto with a stated reason. The Auditor never trades.

Every gate is recorded as a structured check (name/ok/detail), not
just the failures — adopted from the agentic-dollar-lab risk policy
pattern. Missing evidence is a failed check, never a pass.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from packages.verticals.trading.agents.ghost import TokenCandidate
from packages.verticals.trading.agents.snake import EdgeResult
from packages.verticals.trading.core.policy import KillSwitch, RiskPolicy


@dataclass
class Decision:
    mint: str
    approved: bool
    decision: str  # approve | veto
    reasons: list[str] = field(default_factory=list)
    score: float | None = None
    net_edge_bps: float | None = None
    checks: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class Auditor:
    def __init__(
        self,
        policy: RiskPolicy | None = None,
        kill_switch: KillSwitch | None = None,
    ) -> None:
        self.policy = policy or RiskPolicy()
        self.kill_switch = kill_switch or KillSwitch()

    def review(
        self,
        candidate: TokenCandidate | None,
        edge: EdgeResult | None,
        size_sol: float,
        daily_loss_sol: float = 0.0,
        mint: str = "",
        open_positions: int = 0,
        is_new_position: bool = True,
    ) -> Decision:
        policy = self.policy
        checks: list[dict[str, Any]] = []

        def check(name: str, ok: bool, detail: str) -> None:
            checks.append({"name": name, "ok": bool(ok), "detail": detail})

        kill = self.kill_switch.state()
        check(
            "kill_switch",
            not kill.engaged,
            f"kill switch engaged ({kill.source}: {kill.reason})"
            if kill.engaged
            else "kill switch clear",
        )
        if candidate is None:
            check(
                "candidate_known",
                False,
                f"unknown mint {mint!r}: no data, fail-closed veto",
            )
            return self._decision(mint, checks, score=None, edge=edge)
        check("candidate_known", True, f"candidate {candidate.mint} found")

        allowed_levels = policy.effective_allowed_risk_levels
        check(
            "risk_level",
            candidate.risk_level in allowed_levels,
            "risk_level DANGER: hard veto"
            if candidate.risk_level == "DANGER"
            else "risk_level WARNING vetoed (policy allow_warning=False)"
            if candidate.risk_level == "WARNING"
            and candidate.risk_level not in allowed_levels
            else f"risk_level {candidate.risk_level} not in allowed "
            f"{list(allowed_levels)}"
            if candidate.risk_level not in allowed_levels
            else f"risk_level {candidate.risk_level} allowed",
        )
        check(
            "min_score",
            candidate.score >= policy.min_score,
            f"score {candidate.score:g} below min_score {policy.min_score:g}"
            if candidate.score < policy.min_score
            else f"score {candidate.score:g} >= {policy.min_score:g}",
        )
        check(
            "mint_authority_revoked",
            candidate.mint_authority_revoked is True,
            "mint authority revoked"
            if candidate.mint_authority_revoked
            else "mint authority not revoked",
        )
        check(
            "freeze_authority_revoked",
            candidate.freeze_authority_revoked is True,
            "freeze authority revoked"
            if candidate.freeze_authority_revoked
            else "freeze authority not revoked",
        )
        check(
            "honeypot_clear",
            candidate.honeypot is False,
            "honeypot=False"
            if candidate.honeypot is False
            else f"honeypot={candidate.honeypot!r}; must be False (fail-closed)",
        )
        check(
            "min_age",
            candidate.age_seconds is not None
            and candidate.age_seconds >= policy.min_age_seconds,
            "age unknown: fail-closed veto"
            if candidate.age_seconds is None
            else f"age {candidate.age_seconds:g}s below min {policy.min_age_seconds:g}s"
            if candidate.age_seconds < policy.min_age_seconds
            else f"age {candidate.age_seconds:g}s >= {policy.min_age_seconds:g}s",
        )
        check(
            "max_top_holder",
            candidate.top_holder_pct <= policy.max_top_holder_pct,
            f"top holder {candidate.top_holder_pct:g}% above "
            f"max {policy.max_top_holder_pct:g}%"
            if candidate.top_holder_pct > policy.max_top_holder_pct
            else f"top holder {candidate.top_holder_pct:g}% within limit",
        )
        check(
            "max_top10_holders",
            candidate.top10_holder_pct is not None
            and candidate.top10_holder_pct <= policy.max_top10_holder_pct,
            "top10 holder pct unknown: fail-closed veto"
            if candidate.top10_holder_pct is None
            else f"top10 {candidate.top10_holder_pct:g}% above "
            f"max {policy.max_top10_holder_pct:g}%"
            if candidate.top10_holder_pct > policy.max_top10_holder_pct
            else f"top10 {candidate.top10_holder_pct:g}% within limit",
        )
        check(
            "min_liquidity",
            candidate.liquidity_sol >= policy.min_liquidity_sol,
            f"liquidity {candidate.liquidity_sol:g} SOL below "
            f"min {policy.min_liquidity_sol:g} SOL"
            if candidate.liquidity_sol < policy.min_liquidity_sol
            else f"liquidity {candidate.liquidity_sol:g} SOL ok",
        )
        check(
            "max_slippage",
            candidate.slippage_bps <= policy.max_slippage_bps,
            f"slippage {candidate.slippage_bps:g} bps above "
            f"max {policy.max_slippage_bps:g} bps"
            if candidate.slippage_bps > policy.max_slippage_bps
            else f"slippage {candidate.slippage_bps:g} bps within limit",
        )
        check(
            "quote_fresh",
            candidate.quote_age_ms is not None
            and candidate.quote_age_ms <= policy.max_quote_age_ms,
            "quote age unknown: fail-closed veto"
            if candidate.quote_age_ms is None
            else f"quote age {candidate.quote_age_ms:g}ms above "
            f"max {policy.max_quote_age_ms:g}ms"
            if candidate.quote_age_ms > policy.max_quote_age_ms
            else f"quote age {candidate.quote_age_ms:g}ms fresh",
        )
        check(
            "min_snapshots",
            candidate.snapshots is not None
            and candidate.snapshots >= policy.min_snapshots,
            "snapshots unknown: fail-closed veto"
            if candidate.snapshots is None
            else f"snapshots {candidate.snapshots} below min {policy.min_snapshots}"
            if candidate.snapshots < policy.min_snapshots
            else f"snapshots {candidate.snapshots} ok",
        )
        if edge is None:
            check("net_edge", False, "no edge calculation: fail-closed veto")
        else:
            check(
                "net_edge",
                edge.net_edge_bps >= policy.min_net_edge_bps
                and edge.gross_edge_bps <= policy.max_raw_edge_bps,
                f"gross edge {edge.gross_edge_bps:g} bps above sanity "
                f"ceiling {policy.max_raw_edge_bps:g} bps (bait?)"
                if edge.gross_edge_bps > policy.max_raw_edge_bps
                else f"net edge {edge.net_edge_bps:g} bps below "
                f"min {policy.min_net_edge_bps:g} bps after fee/slippage/buffer"
                if edge.net_edge_bps < policy.min_net_edge_bps
                else f"net edge {edge.net_edge_bps:g} bps ok",
            )
        check(
            "ticket_size",
            0 < size_sol <= policy.max_ticket_sol,
            "size_sol must be positive"
            if size_sol <= 0
            else f"size {size_sol:g} SOL above max_ticket_sol "
            f"{policy.max_ticket_sol:g} SOL"
            if size_sol > policy.max_ticket_sol
            else f"size {size_sol:g} SOL within ticket limit",
        )
        check(
            "daily_loss",
            not (
                policy.max_daily_loss_sol > 0
                and daily_loss_sol >= policy.max_daily_loss_sol
            ),
            f"daily loss {daily_loss_sol:g} SOL reached "
            f"max_daily_loss_sol {policy.max_daily_loss_sol:g} SOL"
            if policy.max_daily_loss_sol > 0
            and daily_loss_sol >= policy.max_daily_loss_sol
            else f"daily loss {daily_loss_sol:g} SOL within limit",
        )
        check(
            "max_open_positions",
            not (is_new_position and open_positions >= policy.max_open_positions),
            f"open positions {open_positions} >= max {policy.max_open_positions}"
            if is_new_position and open_positions >= policy.max_open_positions
            else f"open positions {open_positions} within limit",
        )
        return self._decision(candidate.mint, checks, candidate.score, edge)

    @staticmethod
    def _decision(
        mint: str,
        checks: list[dict[str, Any]],
        score: float | None,
        edge: EdgeResult | None,
    ) -> Decision:
        failed = [c for c in checks if not c["ok"]]
        approved = not failed
        reasons = (
            [f"{c['name']}: {c['detail']}" for c in failed]
            if failed
            else [
                f"all {len(checks)} risk checks passed "
                f"(score {score:g}, net edge {edge.net_edge_bps:g} bps)"
                if score is not None and edge is not None
                else "all risk checks passed"
            ]
        )
        return Decision(
            mint=mint,
            approved=approved,
            decision="approve" if approved else "veto",
            reasons=reasons,
            score=score,
            net_edge_bps=edge.net_edge_bps if edge else None,
            checks=checks,
        )

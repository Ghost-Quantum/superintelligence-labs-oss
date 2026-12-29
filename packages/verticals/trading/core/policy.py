"""Risk policy + kill switch for the trading vertical.

Paper-only, fail-closed. Patterns adopted after reviewing the
agentic-dollar-lab risk policy (kill switch, structured checks,
missing-data-is-a-veto); implementation is original to this repo.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

KILL_SWITCH_ENV = "TRADING_KILL_SWITCH"
_FALSE_VALUES = {"0", "false", "off", "no", "n", "disabled", "clear"}


@dataclass(frozen=True)
class KillSwitchState:
    engaged: bool
    reason: str | None = None
    source: str | None = None


class KillSwitch:
    """Environment + file kill switch. Either signal engages it:

    - ``TRADING_KILL_SWITCH`` env set to anything but 0/false/off/no
    - a file at ``path`` (content = free-form reason)

    Unreadable file state fails **closed** (engaged).
    """

    def __init__(
        self,
        path: str | Path | None = None,
        environ: Mapping[str, str] | None = None,
    ) -> None:
        self.path = Path(path) if path is not None else None
        self.environ = environ if environ is not None else os.environ

    def state(self) -> KillSwitchState:
        value = self.environ.get(KILL_SWITCH_ENV)
        if value is not None:
            text = str(value).strip()
            if text and text.lower() not in _FALSE_VALUES:
                return KillSwitchState(
                    engaged=True,
                    reason=f"environment {KILL_SWITCH_ENV}={text[:120]}",
                    source=f"env:{KILL_SWITCH_ENV}",
                )
        if self.path is None:
            return KillSwitchState(engaged=False)
        try:
            exists = self.path.exists()
        except OSError as exc:
            return KillSwitchState(
                engaged=True,
                reason=f"kill-switch path unreadable: {exc}",
                source="file-error",
            )
        if not exists:
            return KillSwitchState(engaged=False)
        try:
            reason = self.path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            return KillSwitchState(
                engaged=True,
                reason=f"kill-switch file unreadable: {exc}",
                source="file-error",
            )
        return KillSwitchState(
            engaged=True,
            reason=reason[:500] or "kill-switch file present",
            source="file",
        )

    def engaged(self) -> bool:
        return self.state().engaged


@dataclass(frozen=True)
class RiskPolicy:
    """Hard limits. The Auditor vetoes anything outside them.
    Missing evidence (age/honeypot/quote/top10 unknown) is a veto,
    never a benefit of the doubt."""

    max_ticket_sol: float = 0.5
    max_daily_loss_sol: float = 1.0
    min_score: float = 70.0
    min_net_edge_bps: float = 50.0
    buffer_bps: float = 25.0
    min_liquidity_sol: float = 50.0
    max_top_holder_pct: float = 40.0
    allowed_risk_levels: tuple[str, ...] = ("SAFE",)
    allow_warning: bool = False  # WARNING vetoed unless explicitly True
    # Adopted from the old desk's memecoin/policy gates:
    min_age_seconds: float = 3600.0
    max_top10_holder_pct: float = 25.0
    max_slippage_bps: float = 200.0
    max_quote_age_ms: float = 5000.0
    min_snapshots: int = 3
    max_open_positions: int = 3
    max_raw_edge_bps: float = 2000.0  # sanity ceiling: bait detector

    def __post_init__(self) -> None:
        if self.max_ticket_sol <= 0:
            raise ValueError("max_ticket_sol must be positive")
        if self.max_daily_loss_sol < 0:
            raise ValueError("max_daily_loss_sol must not be negative")
        if not 0 <= self.min_score <= 100:
            raise ValueError("min_score must be within 0..100")
        if self.buffer_bps < 0:
            raise ValueError("buffer_bps must not be negative")
        if self.max_open_positions <= 0:
            raise ValueError("max_open_positions must be positive")

    @property
    def effective_allowed_risk_levels(self) -> tuple[str, ...]:
        levels = list(self.allowed_risk_levels)
        if self.allow_warning and "WARNING" not in levels:
            levels.append("WARNING")
        # DANGER is never allowed, even if listed by mistake.
        return tuple(level for level in levels if level != "DANGER")

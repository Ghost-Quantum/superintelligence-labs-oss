"""Live read-only smoke test for the DexScreener http adapter.

One public GET (search "SOL" by default), timeout 10s, zero
signing/wallet/key. Never crashes: network failure prints SKIP
with the reason and exits 0. On success it shows how many
candidates came back, which evidence fields are filled vs unknown,
and confirms the Auditor still vetoes them (security fields are
unknown from this source — discovery is not approval).

    python3 -m scripts.smoke_dexscreener [query]
"""
from __future__ import annotations

import sys
from typing import Any

from packages.verticals.trading.agents.auditor import Auditor
from packages.verticals.trading.agents.dexscreener import DexScreenerAdapter
from packages.verticals.trading.agents.ghost import TokenCandidate
from packages.verticals.trading.agents.snake import Snake

EVIDENCE_FIELDS = (
    "age_seconds",
    "honeypot",
    "top10_holder_pct",
    "quote_age_ms",
    "snapshots",
    "mint_authority_revoked",
    "freeze_authority_revoked",
)


def run(query: str = "SOL", transport: Any = None) -> int:
    adapter = DexScreenerAdapter(transport=transport)
    try:
        raw_candidates = adapter.search(query)
    except Exception as exc:  # offline VM, DNS, HTTP, timeout...
        print(f"smoke_dexscreener: SKIP — live request failed: {exc}")
        print("adapter fallback (mock, source='fallback') remains the safe path")
        return 0
    candidates = [
        c
        for raw in raw_candidates
        if (c := TokenCandidate.from_dict(raw)) is not None
    ]
    print(f"smoke_dexscreener: OK — search {query!r} returned "
          f"{len(candidates)} candidate(s), source=dexscreener")
    if not candidates:
        print("no candidates parsed; nothing to evaluate")
        return 0
    first = candidates[0]
    filled, unknown = [], []
    for field_name in EVIDENCE_FIELDS:
        value = getattr(first, field_name)
        (filled if value is not None and value is not False else unknown).append(field_name)
    print(f"first candidate: {first.symbol} mint={first.mint}")
    print(f"  price_sol={first.price_sol} liquidity_sol={first.liquidity_sol} "
          f"age_seconds={first.age_seconds}")
    print(f"  evidence filled : {', '.join(filled) or '(none)'}")
    print(f"  evidence unknown: {', '.join(unknown) or '(none)'}")
    decision = Auditor().review(first, Snake().evaluate(first, 0.1), 0.1)
    print(f"  auditor decision: {decision.decision} "
          f"({len([c for c in decision.checks if not c['ok']])} checks failed)")
    for reason in decision.reasons[:6]:
        print(f"    - {reason}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    return run(args[0] if args else "SOL")


if __name__ == "__main__":
    raise SystemExit(main())

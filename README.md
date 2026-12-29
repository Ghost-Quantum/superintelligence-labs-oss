# Superintelligence Labs (Open Source Edition)

**Agents propose. Gates dispose.**

An AI agent framework built around one idea: agents can propose
anything, but fail-closed gates decide what actually runs. Missing
evidence means veto, with named reasons. DANGER means hard veto.
A kill switch stops buys while exits stay open.

## What's inside

- **Agent core** — ReAct loop (observe → plan → act → reflect),
  LLM planner with strict plan validation and deterministic
  rule-based fallback, answer synthesis with fallback
- **Memory** — SQLite episodic memory with semantic recall,
  structured profile, deterministic context builder; secrets are
  redacted before anything is stored or prompted
- **Tools** — `@tool` registry, sandboxed shell allowlist
- **SDK** — `SuperIntelligenceLab` client: run, recall, profile,
  trading, commerce
- **Trading vertical (paper only)** — Ghost scans, Snake prices
  net edge (both-leg fees), Orion prepares, Auditor decides with
  18 structured evidence checks; paper ledger with mark-to-market
  equity and realized/unrealized PnL; read-only DexScreener
  discovery (candidates still vetoed until evidence is proven)
- **Agent commerce (paper only)** — agent identity, service
  catalog, quotes, escrow, evidence-digest delivery, disputes,
  reputation from settled invoices, hash-chained audit trail
- **Nebius Token Factory provider** — direct API calls, see below

## Safety posture

Paper-only by design: zero signing, zero wallet, zero real money.
No earnings claims. Mock data is labeled simulation. This is not
financial advice.

## Setup

Requires Python 3.11+.

```bash
git clone https://github.com/Ghost-Quantum/superintelligence-labs-oss
cd superintelligence-labs-oss
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest        # fully offline
.venv/bin/python -m examples.demo
.venv/bin/python -m examples.trading_demo
.venv/bin/python -m examples.commerce_demo
```

## Nebius Token Factory

Hosted inference calls the Token Factory API **directly**
(`https://api.tokenfactory.nebius.com/v1/chat/completions`,
OpenAI-compatible, Bearer auth) — no third-party router.

```bash
cp .env.example .env   # set NEBIUS_API_KEY, optional NEBIUS_MODEL
.venv/bin/python -m scripts.smoke_nebius
```

Without a key the smoke script prints SKIP and exits 0. With a
key it runs one agent task (plan + synthesis) through direct
Token Factory requests and reports the plan/answer sources. Model
IDs carry the publisher prefix, e.g. `moonshotai/Kimi-K2.5`
(default; override with `NEBIUS_MODEL`). Keys come from the
environment only and are never logged.

In code:

```python
from packages.core.nebius import nebius_provider_from_env
provider = nebius_provider_from_env()  # None without a key -> fallback
```

## License

MIT — see [LICENSE](LICENSE).

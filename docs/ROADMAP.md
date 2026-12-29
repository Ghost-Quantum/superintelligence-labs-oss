# Roadmap

## Done — Phase 1 (bootstrap)

- [x] Monorepo skeleton: `packages/{core,memory,tools,verticals}`,
      `apps/api`, `docs`, `tests`
- [x] Core ReAct loop (observe -> plan -> act -> reflect), 1 agent
- [x] SQLite episodic memory + JSON profile
- [x] Tool registry with `@tool` decorator + dummy `echo` tool
- [x] Sandboxed shell tool (allowlist, no shell interpretation)
- [x] FastAPI skeleton (`/health`, `/agents/run`)

## Done — Phase 2 (LLM planner + semantic memory)

- [x] `LLMProvider` interface + `MockProvider` (deterministic, offline)
- [x] `OpenAICompatibleProvider` (urllib, `LLM_BASE_URL` /
      `LLM_API_KEY` / `LLM_MODEL`, timeout, max 2 retries, no
      secret in logs/errors)
- [x] Strict JSON plan validation (schema, known tools only,
      max 5 steps, dict args) with automatic rule-based fallback
- [x] Agent multi-step execution, 5-step / 5-tool-call guard,
      clean `success=False` instead of crashes
- [x] Semantic recall: bag-of-words TF embedding in SQLite +
      pure-Python cosine, keyword fallback, `MEMORY_EMBEDDING=off`
- [x] Structured profile (`facts` / `preferences` / `goals`),
      `remember_fact` / `get_profile` / `forget_fact`, redaction,
      Phase 1 flat API and files still work
- [x] Deterministic context builder (profile + top-k semantic
      recall + last-episode summary)
- [x] Two-session demo proving cross-session profile + recall
- [x] Test suite: 58 passed, fully offline

## Done — Phase 3 (answer synthesis + smoke test + SDK)

- [x] LLM answer synthesis after step execution (max ~120 words,
      same language as task, redacted prompt), deterministic
      combined-output fallback, `answer_source` recorded
- [x] `scripts/smoke_llm.py`: real LLM smoke test, 2 requests
      (plan + synthesis), 20s timeout, max 1 retry, clean skip
      (exit 0) without `LLM_API_KEY` / `LLM_BASE_URL` / `LLM_MODEL`
- [x] Minimal SDK: `SuperIntelligenceLab` with run / recall /
      profile / remember / forget, `RunResult` / `MemoryHit` /
      `Profile` types, two-session SDK demo
- [x] Test suite: 80 passed + 1 skipped, fully offline

## Done — Phase 4 (port vertical trading)

- [x] `packages/verticals/trading/`: Ghost (scan, mock data seam),
      Snake (net edge after fee/slippage/buffer), Orion (paper
      prepare/execute), Auditor (fail-closed veto/approve)
- [x] RiskPolicy (max ticket, max daily loss, min score, min net
      edge, liquidity, concentration) + SQLite paper ledger
- [x] Mock data: 5 tokens (2 SAFE, 2 WARNING, 1 DANGER)
- [x] Tools registered: `trading_scan`, `trading_risk_gate`,
      `trading_paper_execute` (deterministic, offline)
- [x] SDK trading methods with ledger persisted in `base_dir`
      (`trading_paper.db`), two-session trading demo
- [x] Test suite: 110 passed + 1 skipped, fully offline
- [x] Phase 4.1 upgrade from agentic-dollar-lab review (see
      docs/AGENTIC_DOLLAR_LAB_REVIEW.md): kill switch, 18 structured
      risk checks, evidence gates, both-leg fees, digest verify,
      paper sell with realized PnL — 121 passed + 1 skipped

## Done — Phase 5A (real data adapter + full paper ledger)

- [x] GhostScanner http adapter: DexScreener search/tokens,
      read-only, timeout 10s, max 2 retries, mock fallback marked
      source="fallback"; unknown evidence stays unknown (veto)
- [x] PaperLedger full: buy/sell, fee + half-slippage per leg,
      realized/unrealized PnL, mark-to-market equity, daily loss,
      SQLite persistence
- [x] Auditor: WARNING veto unless policy allow_warning=True;
      DANGER hard veto even if listed as allowed
- [x] 22 new offline tests (143 passed + 1 skipped), MTM demo

## Done — Phase 5B (live smoke + sanitize + pitch-ready)

- [x] DexScreener live read-only smoke verified from the VM
      (23 candidates; Auditor veto correct, evidence unknown)
- [x] Secret scan script (tree + history, values never printed);
      working tree clean; one fake test fixture in pre-sanitize
      history, sanitized at HEAD, no history rewrite without
      founder approval
- [x] Commercial export zip from HEAD, rescanned clean
- [x] FOUNDER_THESIS, ONE_PAGER, PITCH_DECK (12 slides), LICENSE,
      README pitch/safety pass

## Done — Phase 5C (history clean + enrichment + live MTM)

- [x] Git history cleaned via filter-branch redaction (31 milestone
      commits preserved, hashes rewritten); secret-scan fully clean
- [x] Enrichment adapter (RugCheck-style, read-only, fake-transport
      tested): holder concentration, authority, honeypot, safety
      score; unknown stays unknown, veto stands
- [x] Live MTM pricing via DexScreener (read-only); failure leaves
      positions unpriced, never valued at 0; SOL-quote-only mapping
      (bonding-curve liquidity=null recorded as unknown depth)
- [x] smoke_llm reads .env; live LLM smoke still SKIP (no key in
      repo env) — recorded gap
- [x] 162 passed + 1 skipped offline

## Done — Phase 6 (agent commerce, paper)

- [x] Agent identity + fingerprint, service catalog (DANGER cannot
      list), quote/invoice, paper-credit escrow, evidence delivery,
      accept/dispute/refund, reputation from settled invoices,
      rate limits, hash-chained audit trail
- [x] SDK commerce_* methods, two-agent demo, thesis doc
- [x] 177 passed + 1 skipped offline; zero signing/wallet/real money

## Next — Phase 5D (billing + multi-tenant + landing)

- [ ] Billing + multi-tenant hosted risk-gate API
- [ ] Landing page with honest demo (paper-only labeling)
- [ ] Live enrichment verification against a real report API
- [ ] Publish to GitHub with CI green (founder review gate)
- [ ] Demo video (SDK + trading demo, honest mock labeling)
- [ ] Neural embeddings behind the same `semantic_recall()` interface
- [ ] Streaming run events from the API (SSE or WebSocket)

## Later

- [ ] Multi-agent handoff through the orchestrator
- [ ] Persistent run history + replay
- [ ] Tool permission scopes per agent

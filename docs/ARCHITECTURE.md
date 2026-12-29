# Architecture

Modular monorepo. Core knows nothing concrete about memory or tools:
it talks to them through small duck-typed interfaces, so each package
can be tested, replaced, or extended on its own.

```text
                        +----------------------+
   task (str) --------> |     Orchestrator     |  packages/core/orchestrator.py
                        |  named agent routing |
                        +----------+-----------+
                                   |
                                   v
                        +----------------------+
                        |        Agent         |  packages/core/agent.py
                        |  ReAct loop:         |
                        |  observe -> plan ->  |
                        |  act -> synthesize ->|
                        |  reflect             |
                        |  max 5 steps / run   |
                        +--+--------+-------+--+
                           |        |       |
              +------------+        |       +-------------+
              v                     v                     v
   +-------------------+  +-------------------+  +-------------------+
   |     Planner       |  |  SafetyPolicy     |  |   ToolRegistry    |
   | plan_with_llm():  |  | step budget, tool |  |  @tool decorator  |
   |  LLM JSON plan,   |  | allowlist, secret |  |  echo, shell, ... |
   |  strict validate, |  | redaction         |  |  packages/tools/  |
   |  rule fallback    |  | packages/core/    |  +-------------------+
   | packages/core/    |  | safety.py         |
   | planner.py        |  +-------------------+
   +---------+---------+
             |
             v
   +-------------------+     +------------------------------+
   |   LLMProvider     |     | MockProvider (offline/tests) |
   | complete(messages,|---->| OpenAICompatibleProvider     |
   |  json_schema=None)|     |  LLM_BASE_URL/API_KEY/MODEL, |
   | packages/core/    |     |  urllib, timeout, max 2      |
   | llm.py            |     |  retries, no secret in logs  |
   +-------------------+     +------------------------------+

   observe / remember
              |
              v
   +-------------------+--------------------------------------+
   |  EpisodicMemory   | SQLite episodes + bag-of-words TF    |
   |                   | embedding (JSON), semantic_recall()  |
   |                   | cosine similarity, keyword fallback  |
   |  ProfileStore     | structured JSON: facts / preferences |
   |                   | / goals, atomic write, redacted      |
   |  build_context()  | profile + top-k semantic recall +    |
   |                   | last-episode summary, deterministic  |
   |  packages/memory/ |                                      |
   +-------------------+--------------------------------------+

   apps/api/            FastAPI skeleton: GET /health, POST /agents/run
   packages/verticals/  one subpackage per vertical, never wired
                        into core (see trading below)

   +-------------------+--------------------------------------+
   |  SDK              | SuperIntelligenceLab(base_dir,       |
   |  packages/sdk/    | provider): run / recall / profile /  |
   |                   | remember / forget; RunResult,        |
   |                   | MemoryHit, Profile dataclasses       |
   +-------------------+--------------------------------------+
   scripts/smoke_llm.py manual real-LLM smoke test (2 requests);
                        skips cleanly without LLM_* env, never
                        part of the offline pytest suite

   +-------------------+--------------------------------------+
   |  Vertical: trading| Ghost (scan, mock data seam) ->      |
   |  packages/        | Snake (net edge = gross - fee -      |
   |  verticals/       | slippage - buffer) -> Orion (paper   |
   |  trading/         | order prepare) -> Auditor (fail-     |
   |                   | closed veto/approve) -> paper fill   |
   |                   | only on approve. RiskPolicy limits:  |
   |                   | max ticket / daily loss / min score. |
   |                   | Paper ledger SQLite in SDK base_dir. |
   |                   | Tools: trading_scan / trading_risk_  |
   |                   | gate / trading_paper_execute.        |
   |                   | Ghost http adapter: DexScreener      |
   |                   | read-only, mock fallback marked.     |
   |                   | Ledger: MTM equity, realized/        |
   |                   | unrealized PnL, slippage per leg.    |
   |                   | No live trading, no signing, no keys.|
   +-------------------+--------------------------------------+
```

## Plan contract

An LLM plan is JSON, validated strictly before anything executes:

```json
{"steps": [{"action": "str", "tool": "str|null", "args": {}, "reason": "str"}]}
```

Unknown tools, more than 5 steps, non-object `args`, extra keys, or
invalid JSON all reject the plan. Any rejection — or no provider, or
a provider error — falls back automatically to the rule-based
planner. The result's `plan_source` records which path ran
(`llm`, `rule`, or `rule-fallback`).

## Answer synthesis

After the steps execute, `Agent.synthesize()` asks the LLM for the
final natural answer (max ~120 words, same language as the task,
prompt secret-redacted). `output` stays the deterministic combined
step output; `answer` is the synthesized text and `answer_source`
records `llm` or `fallback`. No provider, a provider failure, or an
empty reply falls back to `answer == output` — never a crash, and
synthesis is skipped entirely on a failed run.

## Design rules

- **Stdlib first.** Core, memory, and tools run on the standard
  library alone. FastAPI and pytest are optional extras.
- **Interfaces, not imports.** `Agent` accepts any `registry` with
  `call(name, **kwargs)`, any `memory` with `recall()` / `add()`,
  and any `llm_provider` with `complete(messages, json_schema=...)`.
- **Secrets never persist.** `redact()` runs before anything reaches
  a step record, a log line, the episodic store, or the profile.
  Provider errors scrub the API key even if the endpoint echoes it.
- **Offline by default.** No `LLM_API_KEY` means rule-based
  planning; tests and the demo use `MockProvider`, zero network.
- **Embeddings are lexical, honestly.** Bag-of-words TF + cosine is
  not a neural embedding. `semantic_recall()` is the seam where a
  real vector store plugs in without touching the agent.
  `MEMORY_EMBEDDING=off` disables vectors (keyword recall only).

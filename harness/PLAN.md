# Harness — a persona-aware coding agent runner

Give it a repository (Python, Java, Node — detected, not declared) and a task in plain English.
It profiles the repo, picks the personas the task needs, plans, runs them as separate agents,
verifies with the repo's own test tooling, and delivers a branch + a report. Nothing is trained;
the personas ship with the tool.

This document is the plan. No code has been written yet.

---

## 1. What "done" means

| Requirement | Target | Measured how |
|---|---|---|
| Language-agnostic intake | Detects Python / Java / Node repo and its build + test commands with no config file | `harness inspect <repo>` on 3 fixture repos prints correct `build_cmd`, `test_cmd`, `run_cmd` |
| Built-in personas | ≥ 8 personas, selected automatically from repo facts + task, no user setup | `harness plan <repo> "<task>"` prints the chosen personas and the evidence for each |
| Task delivery | Task completed on a git worktree, user's working tree untouched | `git -C <repo> status` clean after a run; `git worktree list` shows the run |
| Tests delivered with the change | New/changed behaviour has a test that **failed before** the fix and **passes after** | verifier re-runs the test against the pre-change tree and records both outcomes |
| No silent failure | A run that cannot verify exits non-zero and says which gate failed | `harness run` exit code + `run.json` |
| Cost visibility | Tokens and wall time per step, per persona, per run | `harness stats <run-id>` |
| Reversibility | `harness abort <run-id>` leaves no partial commit and no stray worktree | worktree removed, branch deleted, repo unchanged |
| Token efficiency | Fewer tokens per delivered task than a naive single-loop agent on the same fixtures | token ledger (§4.11): tokens/task, prompt-cache hit rate, read-to-token ratio |
| Model-agnostic | Any open model with adequate tool-calling runs to the same gates | conformance scorecard (§4.12) gates model admission per persona |
| Right model per job | Every work unit is routed to a provider+model with a recorded score vector | `routing.jsonl`: filters applied, utility scores, tie-break, outcome |
| Routing that learns | Next week's decisions use last week's gate results, not vendor claims | per-`(task_class, model)` success rate moves after each verified run |

Non-goals for v1: training or fine-tuning a model, a web UI, multi-user/server mode, editing
repos you did not point it at, autonomous `git push`.

---

## 2. The machine (verified 2026-11-20)

```
Ubuntu 24.04.2 LTS · kernel 7.0.0-43 (X11)
CPU   4 cores
RAM   15 GB (12 GB available)
Disk  56 GB free on /
Py    3.12.3 (.venv present)   Node 24.20 / npm 11.19   Java 21.0.13   gcc 13.3   git 2.43
```

| Need | Status |
|---|---|
| Python repos | ✅ ready |
| Node repos | ✅ ready |
| Java repos | ⚠️ JDK 21 present, **no mvn, no gradle** — works only through a repo's own `./mvnw` / `./gradlew`; otherwise install Maven (one `apt` line) |
| Containerised test isolation | ❌ no docker — use `git worktree` + temp dirs instead of containers |
| Test runner for *this* tool's own tests | ⚠️ `pytest` missing — use stdlib `unittest` so the tool has zero install friction |
| **Model access** | ❌ **blocked right now.** OmniRoute at `localhost:20128` is not listening (`/healthz` unreachable), and the Claude CLI on PATH is not logged in (`claude -p` → "Please run /login") |

**Blocker to clear before any code:** start OmniRoute (the `.venv` + `~/.config/jarvis/env` key are
already on this machine, so this is a `systemctl --user start` away), *or* set one provider key.
Everything else in this plan is unblocked. Which provider, and whether hardware is worth buying at
all, is worked out in `harness/DEPLOYMENT.md` — short version: no capex needed.

Capacity note: 4 cores / 15 GB comfortably runs **2–3 worker agents plus one test process**. Do not
parallelise builds; parallelise reading and reasoning.

---

## 3. Shape of the system

```
repo path or git URL
        │
        ▼
  ┌──────────────┐   deterministic, no LLM
  │ Repo profiler│──▶ facts.json  (languages, build/test/run cmds, module map, lint, test framework)
  └──────────────┘
        │
        ▼
  ┌──────────────┐   cheap model, one call
  │ Task triage  │──▶ TaskKind + risk + touched areas (file hints from grep)
  └──────────────┘
        │
        ▼
  ┌──────────────┐   rules first, LLM only on ties
  │ Persona      │──▶ [architect, java-backend, test-engineer]  ← composed, not a single prompt
  │ router       │
  └──────────────┘
        │
        ▼
  ┌──────────────┐
  │ Planner      │──▶ task DAG as JSON (steps, owner persona, files, done-when)
  └──────────────┘
        │
        ├──▶ worker agent (persona A) ─┐
        ├──▶ worker agent (persona B) ─┤   isolated contexts, shared task board
        │                              ▼
        │                      ┌───────────────┐
        └─────────────────────▶│ Verifier gate │  build → tests → diff-scope → lint
                               └───────────────┘
                                       │ pass
                                       ▼
                              commit + report.md + run.json
```

The three ideas that make this different from a chat loop:

1. **Personas are modules, not paragraphs.** Each one carries a tool allowlist, a model tier, an
   output contract, and a verification duty. A persona that cannot verify its own work is not
   allowed to hand off.
2. **The verifier is a gate, not a reviewer.** `done` is a boolean computed by running commands,
   not by asking a model whether it looks good.
3. **Fail-first test proof.** For a fix, the new test must fail on the pre-change tree. This is the
   single highest-leverage quality rule and it is cheap: `git stash`-free, because workers run in a
   worktree with a recorded base commit.

---

## 4. Components

### 4.1 Model gateway (`harness/llm.py`)

One OpenAI-compatible client, reusing the pattern already proven in `jarvis/brain.py`: a model
chain, per-attempt timeout, and rejection of unusable replies instead of hanging.

- Streaming + tool-calling support (the jarvis client is JSON-only and single-turn — extend, don't copy verbatim).
- Tiered routing: `cheap` for triage/routing/summaries, `strong` for planning and hard edits.
- Token budget per step and per run; the run aborts on budget exhaustion rather than silently degrading.
- Every request/response pair appended to `runs/<id>/trace.jsonl` (redacted: keys never logged).

### 4.2 Repo profiler (`harness/profile.py`)

Pure functions, no model. Walks the tree (respecting `.gitignore`), reads manifests, returns:

```json
{
  "root": "/path/repo", "commit": "<sha>", "branch": "main",
  "languages": [{"name": "python", "files": 61, "sloc": 4100}],
  "build_cmd": null,
  "test_cmd": "python -m pytest -q",
  "test_framework": "pytest",
  "lint_cmd": "ruff check .",
  "entrypoints": ["jarvis/__main__.py", "bin/jarvis"],
  "modules": [{"path": "jarvis/", "files": 19, "depends_on": []}],
  "docs": ["README.md", "docs/TDD.md"],
  "conventions": {"line_length": 100, "style_notes": "stdlib urllib, no requests"}
}
```

Detection matrix (all cheap, all testable):

| Signal | Python | Java | Node |
|---|---|---|---|
| Manifest | `pyproject.toml`, `setup.py`, `requirements*.txt` | `pom.xml`, `build.gradle(.kts)` | `package.json` |
| Runner | `pyproject [tool.pytest]` / `tests/` | `src/test/java` (JUnit) | `"test"` script |
| Command | `pytest -q` → `unittest` fallback | `./mvnw -q test` / `./gradlew test` | `npm test -- --run` |
| Wrapper rule | venv at `.venv` | `mvnw`/`gradlew` required unless Maven installed | `node_modules` present? |

`conventions` matters more than it looks: it is what stops the agents from importing `requests`
into a stdlib-only repo. Extract it from a sample of files (imports, quote style, type-hint usage),
not from a config file that may not exist.

### 4.3 Persona system (`harness/personas/`)

A persona is a small Python module, not a prompt string:

```python
PERSONA = Persona(
    id="java-backend",
    signals=[lang("java"), path("src/main/java"), task_kind("feature", "bugfix")],
    system=SYSTEM,                       # prompt pack from system.md
    tools=["read", "search", "edit", "run", "git_diff"],
    model="strong",
    model_hint="prefer a model that is good at typed languages",
    contract=EditContract(style="match surrounding code, JUnit 5, no new deps"),
    duty=Duty(must=["build", "targeted_tests"]),
)
```

Built-in set for v1:

| Persona | Selected when | Tools | Duty |
|---|---|---|---|
| `architect` | any task with > 3 files or a new module | read, search, plan | produce DAG + acceptance criteria; writes no code |
| `python-backend` | `.py` in the touched area | read, search, edit, run | import-clean, tests pass |
| `java-backend` | `.java` | read, search, edit, run | compile + targeted JUnit |
| `frontend` | `.tsx/.jsx/.css/.vue/.svelte` | read, search, edit, run | renders, no type errors |
| `test-engineer` | every task, appended | read, search, edit, run | fail-first proof + no weakened assertions |
| `debugger` | failing test / stack trace in the prompt | read, search, run, edit | reproduce, then minimal fix |
| `reviewer` | always last, before commit | read, search, diff | reject on scope creep, secrets, dead code, weakened tests |
| `docs` | README/docs path in scope, or public API changed | read, edit | doc matches code |

**Routing algorithm** (rules first — this is why it feels "built in"):

1. Hard signals from `facts.json` add candidates (`lang(java)` → `java-backend`).
2. Task triage adds candidates (`failing test` → `debugger`; `add`/`implement` → `architect` when
   the blast radius is large).
3. Always append `test-engineer`; append `reviewer` for anything that will be committed.
4. Cap at 4 personas (context and cost).
5. Only if scores tie does one cheap model call break the tie — and its answer is logged as
   `routing_tiebreak` so a human can audit why a persona appeared.
6. `--persona` overrides everything (the escape hatch that makes the automatic default tolerable).

### 4.4 Context builder (`harness/context.py`)

An agent that reads a whole repo dies at 61 files, let alone 600. Per step:

- Always: repo facts, the task, the plan step, the persona's contract, the last 3 observations.
- Retrieved: `rg` hits for symbols named in the task, the files those symbols live in (whole file
  if < 400 lines, else the enclosing function), plus the files the worker previously edited.
- Budgeted: hard cap per step (default 60k prompt tokens), oldest observations summarised first.
- Never: `.env*`, keys, lockfiles, binaries, `node_modules`, `.venv`.

Compaction rule: when a worker's context exceeds the cap, summarise its own history into
"decisions + files touched + open questions" and continue. The summary is what gets returned to the
orchestrator — subagents return **diffs and summaries, never transcripts**.

### 4.5 Tools + workspace jail (`harness/tools.py`, `harness/workspace.py`)

| Tool | Notes |
|---|---|
| `read(path, range)` | refuses `.env*`, refuses > 2 MB |
| `search(pattern, glob)` | `rg` subprocess, capped hits, returns path:line |
| `edit(path, old, new)` | exact-string only, fails loudly on no-match/multi-match — no fuzzy patching |
| `write(path, content)` | only for new files; never overwrites without an `edit`-style read first |
| `run(cmd, timeout)` | cwd pinned to worktree, `PATH` sanitised, output truncated to 8k |
| `git_diff(base)` | the review artefact |
| `todo()` | the worker's own step list, survives compaction |

Jail: every path resolved and asserted under the worktree root; symlink escape rejected. Command
denylist inherited from `jarvis/config.py` (`rm -rf /`, `mkfs`, `dd if=`, `shutdown`, …) plus
`git push`, `curl`, `pip install` unless explicitly allowed by the caller.

### 4.6 Agent loop (`harness/agent.py`)

`plan → act → observe → (self-check) → repeat`, with guards that stop the failure modes real runs hit:

- max 40 steps, max 3 identical tool calls, max 2 consecutive failures on the same tool.
- **no-progress detector**: if the diff hash is unchanged for 3 steps, force a strategy change
  (re-read the file, ask the planner, or hand off to `debugger`).
- **context overflow** → compaction, not truncation.
- **model refusal / unusable reply** → chain fallback (gateway handles it), then persona handoff.
- Each worker writes to its own branch off `base_commit`, in a `git worktree` under
  `~/.local/share/harness/runs/<id>/wt`. The user's checkout is never touched.

### 4.7 Orchestrator (`harness/orchestrator.py`)

- Planner emits a DAG: `{id, persona, goal, files, done_when, depends_on}`.
- Task board in SQLite (`runs/<id>/board.db`): `pending → running → verifying → done|failed`.
- Concurrency: independent tasks in parallel, max 2 on this machine (cores, not RAM, is the limit).
- Overlapping `files` ⇒ serialise, never merge two agents in one file concurrently.
- Failure policy: one retry with the verifier's output appended; then escalate to `architect` to
  re-plan the step; then fail the run with a report saying exactly where it stopped.
- **No agent-to-agent chat.** Agents talk through the task board. This is the difference between a
  system that converges and one that argues.

### 4.8 Verification gate (`harness/verify.py`)

Runs in the worktree; each gate is a command + a parser:

| Gate | Python | Java | Node |
|---|---|---|---|
| Build/import | `python -c "import <pkg>"` | `./mvnw -o -q compile` | `npx tsc --noEmit` if present |
| Targeted tests | `pytest <changed tests>` | `./mvnw -q -Dtest=X test` | `npm test -- <pattern>` |
| Full suite | `pytest -q` (capped 10 min) | `./mvnw -q test` | `npm test` |
| Fail-first proof | checkout `base_commit` in a second worktree, run the new test, must **fail** | same | same |
| Diff scope | changed files ⊆ plan's declared files (or planner is re-asked) | same | same |
| Assertion integrity | reject diffs that delete/`skip` existing assertions | same | same |
| Secrets scan | regex over the diff | same | same |

Parse results from machine-readable output (`pytest --junitxml`, JUnit XML, `--json`) — never by
grepping "1 failed" out of prettified text.

### 4.9 Delivery (`harness/deliver.py`)

One commit per task step, messages from the plan's `goal` (repo's own commit style detected from
`git log`). Then `report.md`: what changed and why, gates run with their real exit codes, files
touched, unresolved risks, suggested follow-ups. `git push` is opt-in and never automatic.

### 4.10 Observability + resume (`harness/store.py`)

`runs/<id>/`: `run.json` (status, personas, steps, tokens, cost), `trace.jsonl` (every model call),
`board.db`, `report.md`, `wt/`. `harness resume <id>` restarts from the last `pending` task with the
same worktree; `harness replay <id>` prints the decision trail without calling a model.

---

### 4.11 Token economics (`harness/budget.py`)

Quality has a ceiling set by the model. **Token cost has a floor set by the harness**, and they are
separable. Where an agent loop's tokens actually go, and the countermeasure for each:

| Sink | Why it happens | Countermeasure | Mechanism, not a promise |
|---|---|---|---|
| Whole files read "to be safe" | model cannot see the repo, guesses | grep → enclosing symbol → line window | typically 5–20× fewer chars per read than a full file |
| Full-file rewrite to change 3 lines | model's easiest output format | exact-string `edit` with no-match = hard error | output tokens scale with the *diff*, not the file |
| Raw test/compiler dumps | cheapest thing to paste | parse JUnit XML / `tsc --pretty false` / `pytest --junitxml`, feed only failing cases + ±10 lines | 8k dump → ~300 tokens |
| Full history resent every step | no caching discipline | fixed-prefix layout + prefix cache (§below) | the dominant lever at 10+ steps |
| Exploratory flailing | no plan, no state | task DAG + `todo()` + no-progress detector | kills repeated reads, the largest waste in weak-model runs |
| Subagent transcripts returned | convenient | summaries + diffs only | N workers cost O(summaries), not O(sum of loops) |
| One model for everything | simplicity | `cheap` tier for triage, routing, summarisation, grep-query writing | mechanical steps leave the strong model |
| "Let me also polish…" | model has no stop rule | tests pass + diff in scope ⇒ stop, by rule | removes unbounded tail turns |

**Prefix-cache discipline** (the single biggest constant-factor win with local/open serving):
prompt order is fixed — `system → persona → repo facts → conventions → task → volatile
observations`. No timestamps, run IDs, or per-step salt above the volatile line. With vLLM, SGLang
or OmniRoute prefix caching this makes the stable prefix ~free after the first step; we read
`usage.cached_tokens` (or the server's cache metrics) back and log it.

**Budget rules:** per-step prompt cap, per-run token cap, and the run aborts with a report rather
than silently degrading. Every model reply's `usage` is written to `run.json`.

**Honest caveat:** guards can *cost* tokens. A weak model that fails a gate three times burns more
than a strong model that passes once. Efficiency improves with model competence × harness
discipline — which is exactly why §4.12 exists and why we measure instead of claiming.

### 4.12 Model conformance + adapter (`harness/models.py`)

"Make any open model work" is not a prompt problem; it is an interface-contract problem. Two
pieces:

**Adapter** — per model family: chat template, native tool-call format vs JSON-schema-in-text,
stop tokens, parallel-tool-call support, context window, and whether reasoning traces may appear
inside tool arguments. A model that cannot emit valid tool JSON natively gets a constrained
format + a repair pass (validate, return the validation error, one retry), not free-form parsing.
The scorecard below is the prior that §4.13's router starts from, so the two sections are one
mechanism: score once, then route on the score and keep updating it from gate results.

**Conformance suite** — 20 deterministic probe tasks (read one symbol; make one exact edit; fix a
seeded failing test; add a test; refuse an out-of-scope edit). Scored on: tool-call validity rate,
edit exactness rate, instruction adherence across 15 turns, gate pass rate, tokens/task. The
scorecard is a **gate for admission**: a persona only routes to models above threshold, and the
scorecard is re-run when a model version changes. This is how an untested open model becomes a
known quantity instead of a surprise at step 30.

The failure modes it measures, each already countered by design:

| Open-model failure | Harness countermeasure |
|---|---|
| Edits a file it never read | tool-gated edit: `read` is a precondition, enforced in code |
| Invents an API | grep/dependency check before edit; import gate on build |
| Drifts from the contract at turn 25 | persona contract restated compactly each step; short loops |
| Declares success with failing tests | verifier gate; exit code is the verdict |
| Weakens a test to make it pass | assertion-integrity gate on the diff |
| Malformed tool call | schema validation + one repair retry + fallback model |

### 4.13 Decision layer — routing work to the right provider and model (`harness/routing.py`, `harness/providers.py`)

A single hardcoded `strong`/`cheap` split is not enough once there are several providers, several
open models, and a local box. But letting a model choose freely from a catalog of 40 is also wrong:
it is expensive, non-reproducible, and it picks by vibes. The design is **a policy engine that is
measured, then a small model only for the residue.**

#### The three-layer decision

```
work unit ──▶ [1] HARD FILTERS ──▶ shortlist ──▶ [2] UTILITY SCORE ──▶ [3] LLM TIE-BREAK ──▶ decision
                  deterministic        (≤5)        deterministic         only if ε-close       + reason
```

**Layer 1 — hard filters (no model, ~0 tokens).** Eligibility, not preference. Rejects on:
context window vs estimated prompt, missing native tool-calling, **data class** (a repo flagged
`no-egress` may only use local providers), remaining token budget, provider health and rate-limit
state, and required language competence (a model under threshold on Java never sees a `.java` step).

**Layer 2 — utility score (no model).** For each surviving candidate:

```
utility = w_q · capability(task_class, model, language)
        - w_c · projected_cost(est_in, est_out, cache_hit_rate)
        - w_l · projected_latency(est_in, decode_rate, prefill_rate)
        - w_r · retry_risk(model, task_class)
```

`capability` is **not** a leaderboard number. It is the model's own measured cell from §4.12's
conformance matrix plus its verified success rate on your runs. `retry_risk` is the observed
probability that this model fails a gate on this kind of step — the term that stops a cheap model
from being chosen for work it will fail three times.

Weights come from a run policy, because the right answer depends on intent:

| Policy | w_q | w_c | Highlights |
|---|---|---|---|
| `cheap` (default for batch work) | 0.4 | 1.0 | minimises ₹/delivered task |
| `balanced` | 1.0 | 0.5 | default for interactive use |
| `quality` | 2.5 | 0.1 | hard refactors; cost ignored |
| `offline` | 1.0 | 0.0 | local providers only; filters do the real work |
| `deadline` | 1.0 | 0.2 | latency term raised, long-context models penalised |

**Layer 3 — decision model (small, ≤200 tokens, only when needed).** Triggered when the top two
scores are within ε, or when the task class has < 5 historical observations (cold start). It
receives the **shortlist with score vectors**, not the catalog, and may only pick from it plus
"defer to highest score". Output is a single token of choice + a one-line reason. Cost: fractions of
a paisa, and it is logged as `routing_tiebreak` so a human can audit whether the tie-breaker ever
disagrees usefully. If it disagrees with the score more than ~15 % of the time on verified
outcomes, its weight goes to zero automatically.

#### Three details that decide whether this works

1. **Decide per work unit, not per tool call.** One decision per DAG step, made at planning time and
   cached. A per-turn router would cost more in router calls than it saves and would thrash.
2. **Stickiness for cache locality.** Switching model mid-step throws away the prefix cache, which
   §4.11 says is the dominant lever. Once a step starts on a model it finishes there unless it
   fails; re-routing happens only at step boundaries or on failure. The router's latency term must
   therefore be computed *with* expected cache hit rate, not from raw tok/s.
3. **Provider is separate from model.** The same weights on different hosts differ in price, latency
   and queue depth. `providers.py` owns host selection: health probe, rate-limit state, `cached_tokens`
   accounting, and an ordered fallback ladder (next host for the same model → next model in rank
   order, max 2 hops → escalate one tier → fail the step with the reason).

#### It learns from the gate, which is the only honest signal

After each verified step, the outcome is attributed back:

```
success = gate passed && no assertion weakened && diff in scope
cell(task_class, model).alpha += success ; .beta += (1 - success)
capability = alpha / (alpha + beta)        # Beta posterior mean, priors from the scorecard
```

Prior = the conformance scorecard. Evidence = your actual runs. So the first week routes by
conformance, and by week two it routes by what actually passed **in your repos** — which is the
thing no leaderboard can give you, and the real reason to own the harness.

Two guards: **5 % exploration** on low-risk steps only (keeps cells from starving and catches a model
that improved), and **never explore on a step classified high-risk** — no experiments on the diff you
will merge.

#### Worked example

> Step: *fix failing test in `Watcher.java`*, persona `java-backend`, high risk, est. 18k in / 1.2k out,
> policy `balanced`, repo `no-egress = false`.

Filters reject: 32k-context models (prompt won't fit with the file), local-only providers (allowed
here but `capability(java)` below floor), and anything with Java success rate under 0.6. Shortlist:
DeepSeek V4 Pro, Kimi K2.7 Code, Qwen3.7-Max. Scores land 0.81 / 0.79 / 0.74 — top two within
ε = 0.05, so the decision model is asked. It picks Kimi K2.7 (better repo-scale edit history). Both
choices are defensible, the reason is recorded, and a later gate result moves the cell either way.

---

## 5. Module layout

```
harness/
  __main__.py        CLI: inspect | plan | run | resume | abort | stats
  llm.py             gateway client, model chain, tiers, token accounting
  profile.py         repo facts (no model)
  triage.py          task classification
  personas/
    base.py          Persona dataclass, signals, contract, duty
    library.py       the 8 built-ins
    router.py        rules → candidates → tie-break
    *.md             prompt packs
  context.py         retrieval + budgets + compaction
  workspace.py       worktree lifecycle + path jail
  tools.py           the 7 tools
  agent.py           loop + guards
  orchestrator.py    DAG, board, concurrency, escalation
  verify.py          gates + parsers + fail-first
  deliver.py         commits + report
  store.py           run dirs, trace, resume
  budget.py          token ledger, caps, cache-hit accounting
  models.py          per-family adapters + conformance scorecard
  routing.py         decision layer: filters, utility scoring, tie-break, Beta updates
  providers.py       host selection, health, rate-limit state, fallback ladder
  policy.json        weight profiles: cheap | balanced | quality | offline | deadline
test/                unittest fixtures + 3 fixture repos (py, java, node)
```

Dependencies: **stdlib only** for v1 (`urllib`, `subprocess`, `sqlite3`, `json`, `argparse`).
`rg` as an external binary. This mirrors `jarvis/`'s zero-dependency stance and keeps the tool
runnable on any machine that has Python — no `pip install` before it can fix a repo.

---

## 6. Milestones

Each milestone has a demo that either works or does not. No milestone is "done" on the strength of
code existing.

| # | Milestone | Demo / proof | Effort |
|---|---|---|---|
| 0 | Gateway up, skeleton, run dirs, path jail | `harness inspect` on this repo; a "list the modules" task completes and logs tokens | ½ day |
| 1 | Profiler + detection matrix | `harness inspect` correct on Python repo + one Java + one Node fixture | 1–1.5 days |
| 2 | Single agent loop, 7 tools, guards | Seeds a bug into a fixture repo, agent finds and fixes it, targeted test passes | 2–3 days |
| 3 | Persona router + model/provider routing (§4.13) + planner DAG | `harness plan` explains every persona *and* model choice with its score vector; `run` executes a 3-step DAG | 2.5 days |
| 4 | Verifier gate + fail-first + delivery | End-to-end on 3 fixtures: fix + test + commit + report, gates' exit codes recorded | 2 days |
| 5 | Resume, stats, abort, `harness routes`, Java/Node polish | Kill a run mid-DAG, resume, abort cleanly; `routes` shows per-`(task_class, model)` success rates and where the router is exploring | 1 day |

**≈ 8–11 focused days** for a v1 that runs real tasks on a real repo, including the tests for the
harness itself. That is the honest number for one developer; it is not a weekend.

---

## 7. Position against Claude Code — by task class, not as one claim

"Better" is meaningless without a task class. The split is mechanical:

| Task class | Example | Outcome | Why |
|---|---|---|---|
| Mechanical, localized | rename, add a test, fix a seeded bug, bump a dep | **Win** | retrieval + exact edits + a gate beat a general agent here; fewer tokens, no rate limits |
| Scoped feature in a known repo | "add pagination to this endpoint" | **Win/tie** | repo conventions injected each step; deterministic verification |
| Multi-file refactor, clear spec | "split this module" | **Tie** | harness + strong open model is enough; weaker models need the planner |
| Ambiguous requirement | "make onboarding better" | **Lose** | requires judgement the model must supply; no harness fixes that |
| Novel algorithm / deep debugging | "why does this deadlock" | **Lose** | reasoning ceiling is the model's |
| Huge repo (>200k SLOC) | | **Lose** | retrieval recall, not scaffolding |

**The real asymmetry:** Claude Code is tuned for *quality on a strong model* and spends tokens
freely because it can. This harness is tuned for *cost and determinism on any model*. Those are
different optima, so "cheaper per delivered task" is a winnable claim; "smarter" is not.

**What genuinely can beat it:** your repo's conventions extracted and injected, not guessed; a
stricter gate (fail-first proof, assertion integrity); full offline operation against OmniRoute;
per-persona model scorecards; a recorded reason for every decision. **What cannot:** the model's
reasoning on problems it has not seen, and context recall on very large repos.

**Hard limits to accept:** no model training; 4 cores means 2 workers, so a 5-task DAG takes
wall-clock time; Java support depends on a repo wrapper or installing Maven; no docker means
"isolated" = separate worktree and sanitised env, not a container; and the efficiency win only
holds while the model clears the conformance threshold — below it, guard retries invert the saving.

---

## 8. Decisions to confirm before M0

1. **Model access:** bring OmniRoute up (fastest, key is already here) or point at one hosted
   provider? Everything downstream depends on the answer.
2. **Scope of v1 languages:** Python + Java + Node as planned, or Python-only first with Java as a
   second pass (cuts ~2 days and one fixture repo).
3. **Default delivery:** commit to a `harness/<slug>` branch in the user's repo, or copy the repo
   into `~/.local/share/harness/` and commit there? (Plan above assumes a branch + worktree, with
   the user's tree untouched.)

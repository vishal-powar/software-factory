# Code walkthrough: how the Software Factory works

A detailed tour of the code: what each piece does, how one run moves through it, and the design ideas behind it.
The handbook (`docs/handbook/`) says *how to use* the factory. This file says *how it works inside*.

Each section ends with a short **CCA-F angle**: the matching idea in Claude's tooling and how the exam may test it.

---

## 1. The big picture in one paragraph

You give the factory a problem statement (a Markdown file). A **plain Python state machine** (the Supervisor)
walks through 8 fixed phases. In some phases it calls **AI agents** (Requirements, Architect, Planner, Test Writer,
Builder, Reviewer, Change Request). Each agent is just *a prompt file + a model chain + a JSON schema*. The code,
not the AI, decides what happens next: it validates every AI answer, runs real tests, commits on green, reverts on
red, enforces time and token budgets, and records **every step as one line in an event log**. Every number on the
control screen is computed from that log.

```
 problem.md
     │
     ▼
 factory.py run ──► create_run()  ──► runs/<id>/ (spec.md, state.json, events.jsonl)
                         │
                         ▼
                  Supervisor.run()   (plain Python, not AI)
                         │
   intake → requirements → architecture → scaffold → plan → build → integration → deliver
              (AI)           (AI)          (code)     (AI)   (AI+code)   (code)      (code)
                         │
                         ▼
   workspaces/<id>/   = the generated app, its own git repo, one commit per finished task
   runs/<id>/docs/    = requirements.md, design.md, plan.md, review.md, SUMMARY.md
   runs/<id>/metrics.json = tokens, time, retries, interventions, tests (from events.jsonl)
```

**Core principle: "AI proposes, code disposes."** The model never gets the final word. Its JSON is validated, its
code is tested by a gate, its stack choice must exist in a catalog, and its budgets are capped by config.

**CCA-F angle:** this is the "deterministic orchestrator + LLM workers" pattern. The exam likes the rule: put
control flow, budgets and safety in code (hooks, gates, validation), and use the model only where judgment is
needed. A prompt that says "please don't loop forever" is not a guardrail; a counter in code is.

---

## 2. Folder map

| Folder / file | Role |
| --- | --- |
| `factory.py` | Command line: `run`, `resume`, `change`, `status`, `metrics`, `quota`, `models`, `doctor` |
| `core/supervisor.py` | The state machine: runs the 8 phases, handles pause/stop, writes the summary |
| `core/build_loop.py` | Scaffold, Build (per-task test-first loop) and Integration phases |
| `core/state.py` | `RunState` and `Task` models, saved atomically to `state.json` |
| `core/events.py` | The append-only event log (`events.jsonl`) |
| `core/metrics.py` | Turns events into numbers (tokens, time, loops, tests, reviews) |
| `core/guard.py` | Time/token budgets and loop detection (error hashing) |
| `core/blueprint.py` | The per-run "dynamic config" (stack, auth, budgets), validated with Pydantic |
| `core/review.py` | Code review: free regex rules on every attempt, one AI review per task |
| `core/changes.py` | Change requests that arrive mid-run |
| `core/repo.py` | "Existing repo" mode: clone and auto-detect an unknown codebase |
| `core/questions.py` | Questions to a human with a timeout (the run never hangs) |
| `core/quota.py` | Free-tier token budget left, read from local logs |
| `core/status.py` | The short status block for organizers |
| `core/settings.py` | `.env` loading, config loading, secret masking |
| `llm/gateway.py` | The single door to every model: fallback chain, 429 handling, token logging, mock mode |
| `llm/prompts/*.md` | One prompt template per agent |
| `llm/schemas/*.json` | One JSON schema per agent's output |
| `llm/mock/` | Canned replies so the whole pipeline runs with no keys and no network |
| `agents/base.py` | `run_agent()`: render prompt → call model → parse/validate JSON → retry with the error |
| `agents/planning.py` | Requirements, Architect, Planner agents + Markdown writers |
| `agents/test_writer.py` | Writes visible and held-back tests before the code exists |
| `agents/builder.py` | Drives the Aider CLI to edit code |
| `tools/runner.py` | Runs a stack's install/lint/build/test commands in the app's own venv |
| `tools/git.py`, `tools/junit.py`, `tools/docker.py`, `tools/localrun.py` | Git, test-report parsing, Docker and local health checks |
| `control/api.py`, `control/dashboard_api.py` | FastAPI control screen backend |
| `config/*.yaml` | Static settings: budgets, phases, models, agents |
| `stacks/` | App templates (`python-fastapi` is ready) with a `profile.yaml` of commands |
| `standards/` | Code rules (`rules.yaml`), UI patterns, agent playbooks |

---

## 3. Entry point: `factory.py`

`main()` does four things before any work:

1. `os.chdir(ROOT)` and `sys.path.insert(0, ROOT)`: every relative path (`runs/`, `config/`) now works no matter
   which folder you launched from.
2. `load_env()`: reads `.env` (see section 4).
3. Parses the sub-command with `argparse` sub-parsers.
4. `--mock` sets `FACTORY_MOCK_LLM=1` as an **environment variable**, not a Python flag. Why: the Control API
   starts runs as separate processes, and an env var is inherited by child processes automatically.

`cmd_run` is short on purpose:

```python
run_id = create_run(spec, overrides, mode=..., repo=..., options=...)   # make the run folder
status = Supervisor(run_id).run()                                          # do the work
return 0 if status == "done" else 1                                        # exit code for scripts/CI
```

Imports of heavy modules (`core.supervisor`) happen *inside* the command functions, so `factory.py doctor` stays fast
and works even if a dependency is broken.

Other commands:

| Command | What happens in code |
| --- | --- |
| `resume <id>` | `Supervisor(id).run()` again. It skips phases already in `state.phases_done` (section 6) |
| `change <id>` | Saves `runs/<id>/changes/cr-N.md`. If the `heartbeat` file was touched < 30 s ago, the run is alive and will pick it up; otherwise reopens a finished run and resumes it |
| `status` | `core/status.py` builds a text block from the event log |
| `quota` | `core/quota.py` sums tokens per model from local `events.jsonl` files (no model call) |
| `models` | Sends "Reply with the single word OK" to each model in each chain |
| `doctor` | Checks Python, git, Docker, Node, Aider, API keys, free disk. Never prints a key |

**CCA-F angle:** a CLI that returns a non-zero exit code on failure is what lets you run an agent in CI
(Claude Code's headless `-p` mode is used the same way). Env vars as the switch for child processes is the same
reason Claude Code settings and API keys are passed through the environment.

---

## 4. Settings and secret masking: `core/settings.py`

- **`ROOT`**: the factory folder, computed from this file's own location (`Path(__file__).resolve().parent.parent`).
- **`load_env()`**: a value already set in the real environment wins, *unless it is empty*. The docstring records the
  bug that caused this: a Control API started before the key existed passed `GROQ_API_KEY=""` to every run, so
  calls went out as `Bearer ` with no key.
- **`config(name)`**: loads `config/<name>.yaml`, cached with `@lru_cache`, so YAML is parsed once per process.
- **`mask(text)`**: replaces the value of every env var ending in `_KEY`, `_SECRET`, `_TOKEN`, `_PASSWORD` with `***`
  (longest first, so a key that contains another key is masked whole), plus any `Bearer <long token>`.
  `EventLog.emit()` passes every line through `mask()`, so **a key can never reach the log or the screen**, even if
  an error message contains it.

**CCA-F angle:** defence in depth for secrets. Don't rely on the model "not printing" a key; scrub at the single
choke point every output passes through. The exam frames this as output guardrails / data-leak prevention.

---

## 5. The event log: `core/events.py` (the heart of observability)

Every meaningful thing appends **one JSON line** to `runs/<id>/events.jsonl`:

```json
{"ts": "2026-12-10T13:00:00.831Z", "run": "r-...", "seq": 7, "phase": "requirements", "task": null,
 "type": "llm_call", "data": {"role": "requirements", "model": "groq:...", "prompt_tokens": 339,
 "completion_tokens": 200, "latency_ms": 812}}
```

How `EventLog` works:

- `__init__` reads the file once to find the last `seq`, so a resumed run continues numbering.
- `emit()` takes a `threading.Lock` (the heartbeat thread and the main thread may both write), increments `seq`,
  builds the dict, masks it, and appends one line. Append-only = a crash can lose at most the line being written.
- If `FACTORY_CONSOLE=1`, `_print()` shows a one-line human summary in the terminal (e.g. `task 2 gate PASS 8/8 tests`).
- `read_events()` skips lines that are not valid JSON, so a half-written last line never breaks the reader.

Main event types: `run_start/run_end`, `phase_start/phase_end`, `llm_call`, `fallback`, `rate_limit`, `retry`,
`station`, `test_result`, `commit`, `revert`, `stuck`, `task_done`, `task_partial`, `review`, `health`,
`change_request`, `change_applied`, `question`, `answer`, `human`, `budget`, `error`.

**Why this design matters:** the log is the *single source of truth*. Metrics, the status block, the dashboard
and the quota checker are all pure functions of this file. Adding a metric = emit a new event type + a few lines in
`metrics.py`. Numbers can't drift from reality because they are recomputed from what actually happened
(this is the idea behind **event sourcing**).

**CCA-F angle:** observability for agents = structured, per-step traces with tokens, latency, model and outcome.
Expect questions like "how would you find why an agent loops / what it costs per task?" The answer is a structured
trace per tool/model call, not reading free-text logs.

---

## 6. Run state and crash recovery: `core/state.py`

Two Pydantic models:

- **`Task`**: `id`, `title`, `criteria` (e.g. `["AC-1","AC-3"]`), `files`, `part` (backend/frontend),
  `status` (`waiting → building → testing → done | stuck | unverified | dropped`), `attempts`, `sha` (commit that
  delivered it), `changes`, `update_tests`.
- **`RunState`**: `run_id`, `mode` (new/feature), `status`, `phase`, `phases_done`, `tasks`, `current_task`,
  `green_sha` (last commit where everything passed), `baseline_tests`, and an `extra` dict for anything else.

**Atomic save:** `save()` writes `state.json.tmp` then `os.replace()` it over `state.json`. `os.replace` is atomic on
Windows and Linux, so a crash leaves either the old file or the new one, never half a file.

**Resume:** the Supervisor saves after every phase and every task. `resume` reloads `state.json`, skips phases in
`phases_done`, and inside Build skips tasks already `done/stuck/unverified/dropped`. That is the whole recovery
mechanism: **checkpoint after every step + idempotent skip of finished steps**.

**CCA-F angle:** long-running agents need durable state outside the context window. Claude's answer is the same:
write progress to files (a progress/plan file, git commits) so a new session or a crash can resume. The exam may
contrast "keep everything in the conversation" (fragile, expensive) with "checkpoint to disk" (robust).

---

## 7. The Supervisor: `core/supervisor.py`

### 7.1 Creating a run: `create_run()`

1. New id `r-YYYYMMDD-HHMMSS-xxxx` (UTC time + 4 random hex chars, so ids sort by time and don't collide).
2. Makes `runs/<id>/docs/`, writes `spec.md`.
3. Saves `overrides.json` (raw CLI blueprint keys) and `options.json` (start-form choices like `backend=python-fastapi`).
   Each one is logged as a `run_option` event, **not** a human intervention, because it was given with the problem.
4. `--repo` forces `mode="feature"` (change an existing codebase).
5. Saves a fresh `RunState`. The run is created but not started.

### 7.2 Running: `Supervisor.run()` and `_run()`

`run()` starts a **heartbeat thread** (daemon) that touches `runs/<id>/heartbeat` every 5 s and rewrites
`status.md` every minute. The Control API uses the heartbeat's age to know if the process is alive. The thread is
stopped and the file deleted in `finally`.

`_run()` is the state machine:

```python
for phase in config("factory")["phases"]:        # order comes from YAML, not code
    if phase in state.phases_done: continue      # resume
    check_control()                              # pause/stop from the control screen
    changes.apply_pending(self)                  # change requests that arrived
    if guard.out_of_time() and phase not in ("integration", "deliver"):
        ... skip, status = "timeout"             # still check the app and write the report
    state.phase = phase; save(); emit("phase_start")
    self.handlers[phase]()                       # dict of phase name -> method
    state.phases_done.append(phase); save(); emit("phase_end")
```

Exceptions: `StopRun` → status `stopped`; any other exception → status `failed` with the trace logged. Either way
it saves state, emits `run_end` and writes `metrics.json`. A run always ends with a report.

Note the **time rule**: when out of time, work phases are skipped, but `integration` and `deliver` still run (if the
app was scaffolded), so you always get a health check and a summary.

### 7.3 Talking to a running process: `check_control()`

The Control API never calls the Supervisor directly. It writes `runs/<id>/control.json` with
`{"command": "pause"|"stop"}`. The Supervisor checks this file between phases, tasks and attempts:

- `stop` → deletes the file, raises `StopRun`.
- `pause` → sets status `paused`, sleeps 2 s in a loop until the file is removed (resume).

This is **file-based inter-process communication**: simple, survives restarts of either side, needs no server.

### 7.4 The phases

| Phase | Method | AI? | What it produces |
| --- | --- | --- | --- |
| intake | `intake()` | no | Logs the spec. In repo mode: clones the repo onto branch `factory/<run>` and detects its parts (section 15) |
| requirements | `requirements()` | yes | `requirements.json` + `.md`: title, user stories, acceptance criteria `AC-1..n` |
| architecture | `architecture()` | yes | `blueprint.yaml` + `design.md` (data model, endpoints) |
| scaffold | `build_loop.scaffold` | no | Copies the stack template into `workspaces/<id>/<role>/`, installs, records baseline tests, first commit |
| plan | `plan()` | yes | Tasks in `state.json` + `plan.md`. Code checks every criterion is covered by some task |
| build | `build_loop.build_all` | yes | One commit per task (section 10) |
| integration | `build_loop.integration` | no | Final full test run, criteria coverage, held-back tests, Docker/local health check |
| deliver | `deliver()` | no | `SUMMARY.md` with scorecard, task table, change timeline, commits, assumptions |

Two code-level safety nets in `plan()`:

- If a task's `part` is not a real part of the blueprint, it is reassigned to an existing one.
- Any acceptance criterion not in any task is **added to the last task** (logged as a `retry` event). The model's
  plan can't silently drop a requirement.

`_scorecard()` builds a PASS/FAIL table for judges purely from metrics (health, tests, criteria with a test,
held-back tests, review blockers, interventions, tokens, time). No model call: the report can't hallucinate.

**CCA-F angle:** this is an orchestrator with explicit phases and gates between them (similar to
"prompt chaining with programmatic checks" in Anthropic's *Building effective agents*). The exam distinguishes
**workflows** (code decides the path, like here) from **autonomous agents** (the model decides the path). Know when
each fits: predictable, auditable work → workflow.

---

## 8. The model gateway: `llm/gateway.py`

`call_model(chain, messages, log=..., agent=..., json_mode=...)` is the **only** function that calls a model over
HTTP. Everything about reliability and cost lives here once.

### 8.1 Chains and fallback

`config/models.yaml` defines providers (Groq, OpenRouter, the event's shared endpoint, local Ollama) and **chains**:

```yaml
chains:
  planner: [groq:openai/gpt-oss-120b, groq:qwen/qwen3.8-27b, ollama:qwen2.5-coder:7b]
  coder:   [groq:qwen/qwen3.8-27b, groq:openai/gpt-oss-120b, groq:openai/gpt-oss-20b, ollama:...]
  review:  [groq:openai/gpt-oss-20b, ...]
```

The gateway tries entries left to right:

1. Skip (with a `fallback` event) if Ollama isn't running or the provider has no API key.
2. POST to `{base}/chat/completions` (all providers speak the OpenAI format, so one client fits all).
3. **HTTP 429**: read `retry-after`, wait (capped by `max_backoff_seconds`), log `rate_limit`, count a failure.
4. If JSON mode is rejected by that model, retry once without it.
5. Network/parse errors: exponential back-off `2**failures` seconds (max 10).
6. After `max_failures_per_model` failures → `fallback` event → next model.
7. All failed → `AllModelsFailed`.

Different agents use different chains on purpose: free tiers limit tokens **per model per day**, so spreading the
agents over models multiplies the daily budget.

### 8.2 Token accounting

Every successful call emits `llm_call` with `prompt_tokens`, `completion_tokens` (from the provider's `usage`
field), `latency_ms`, `role` and `model`. This single event feeds tokens-per-role, tokens-per-model, cost
estimate, quota and the per-task token cap.

### 8.3 Mock mode

With `FACTORY_MOCK_LLM=1`, `call_model` returns `llm/mock/<agent>.json` (or `llm/mock/<agent>/<task>.json`) and
still logs an `llm_call` with estimated tokens (`chars // 4`). The whole pipeline, including metrics and the
dashboard, can be tested offline. `tests/` relies on this.

### 8.4 `extract_json()`

Weak models wrap JSON in prose or fences. This takes the text from the first `{` to the last `}` and parses it.

**CCA-F angle:** retries with back-off, honouring `retry-after`, and model fallback are standard production
resilience. On Claude you'd also use prompt caching for repeated large context and pick the model per task
(Haiku for cheap review, Sonnet/Opus for planning/coding), which is exactly the "chain per agent" idea here.
Know that 429 = rate limit (back off) and 529 = overloaded on the Anthropic API.

---

## 9. Agents: `agents/base.py` and friends

### 9.1 An agent is configuration, not a class

`config/agents.yaml`:

```yaml
planner:
  prompt: planner.md          # llm/prompts/planner.md
  model_chain: planner        # chain in models.yaml
  temperature: 0.1
  output_schema: plan.json    # llm/schemas/plan.json
  max_retries: 2
```

Changing a model, prompt or retry count is a config edit, no code change.

### 9.2 `run_agent()`: the structured-output loop

```
render prompt (replace {spec}, {requirements}, ... with values; dicts become pretty JSON)
messages = [user: prompt]
repeat up to max_retries + 1 times:
    text = call_model(chain, messages, json_mode=True)
    obj  = extract_json(text)
    problems = validate(obj, schema)        # required keys, basic types, minItems
    if no problems: return obj
    emit("retry", why="invalid JSON: ...")
    messages += [assistant: text, user: "Your reply was invalid: <problems>. Reply again with ONLY the JSON object."]
raise AgentFailed
```

The key idea: **the validation error goes back to the model** as the next user turn, so it can correct itself.
That is cheaper and more reliable than retrying the same prompt blindly.

`validate()` is a tiny JSON-schema subset on purpose (required keys, types, `minItems`): enough to catch weak-model
mistakes without a heavy dependency.

### 9.3 The planning agents: `agents/planning.py`

- **`requirements(spec)`** → `{title, summary, stories, criteria:[{id,text}], ui, non_functional, assumptions}`.
- **`architect(spec, reqs)`** gets the **stack catalog** and the list of UI patterns in its prompt, so it chooses
  from a menu instead of inventing a stack.
- **`planner(reqs, blueprint)`** gets `provided` (what the template already has, from `profile.yaml`) and
  `max_tasks` (default 6). Prompt rules: as few tasks as possible, every task has a criterion, no separate
  "setup/model" tasks. Fewer tasks = fewer build cycles = fewer tokens.
- `requirements_md`, `design_md`, `plan_md` turn the JSON into readable Markdown for people and judges.

### 9.4 The Test Writer: `agents/test_writer.py`

Writes tests **before** the code exists, in two sets:

- **visible** tests go into the app's `tests/` folder; the Builder works against them;
- **held-back** tests go to `runs/<id>/held_back/` and are **never shown to the Builder**. They run once at the end
  as a stand-in for the judges' hidden tests.

Every test is named `test_ac_<n>_...` after its acceptance criterion. That naming is the traceability link used
later for "criteria covered" and for retiring tests of replaced criteria. `_safe()` rejects absolute paths and `..`
so a model can't write outside the project (path-traversal guard).

### 9.5 The Builder: `agents/builder.py`

The Builder doesn't call the gateway. It runs **Aider** (an open-source coding CLI) as a subprocess:

```
aider --model groq/<model> --message "<instruction>" --yes-always --no-auto-commits
      --edit-format diff --map-tokens 1024 [--read docs] <task files + test files>
```

- `instruction()` builds the message: task title, its criteria, stack conventions, rules ("do NOT edit tests,
  no TODOs"), and on a retry the **failure feedback** from the gate.
- `--no-auto-commits`: **the factory owns git**, Aider only edits files.
- `aider_model()` translates `groq:x` → `groq/x`, `ollama:x` → `ollama_chat/x`, anything else → `openai/x` with
  `OPENAI_API_BASE` set (any OpenAI-compatible endpoint).
- Tokens: Aider prints `Tokens: 2.3k sent, 410 received`; `_tokens()` parses that and emits a normal `llm_call`,
  so the Builder's cost shows up like every other agent's.
- Fallback rule (fixed 11 Dec): move to the next model **only on API errors**. If a model applied an edit, stop,
  even if the edit is wrong. Otherwise a second model would stack its change on top of the first one's. The test
  gate decides correctness, not the builder.
- Mock mode copies canned files from `llm/mock/builder/<task id>/`.

**CCA-F angle:** structured output with schema validation and "send the error back" retry is a core exam topic.
On Claude the stronger form is **tool use with an `input_schema`** (or structured outputs), so the model fills a
typed tool call instead of free text you parse. Held-back tests map to **evals with a held-out set**: never tune
the agent on the data you measure it with.

---

## 10. The build loop: `core/build_loop.py` (the most important file)

### 10.1 Scaffold (new app)

1. `workspaces/<id>/` gets `git init` and a `.gitignore`.
2. For each blueprint part, copy `stacks/<stack>/template/` to `workspaces/<id>/<role>/` and replace
   `{{app_name}}` in text files.
3. **Baseline:** install, lint, build, test the untouched template. It must be green before any AI touches it.
   Passing tests are stored in `state.baseline_tests` as `"backend:tests/test_health.py::test_health"`.
4. Commit `chore: scaffold ...` and set `green_sha`.

Starting from a known-good template is a big reliability win: the AI only adds features, it never has to get
project setup, Docker, error format or test fixtures right.

### 10.2 `build_all()`

For each task, in order (the list can grow while looping, because change requests insert tasks):

- apply pending change requests; skip finished tasks; honour pause/stop;
- stop starting tasks when `time_left < reserve_minutes` (6 min kept for integration + report);
- stop when the run token budget (`run_tokens`, 400k) is spent;
- skip tasks whose part has no template;
- otherwise `build_one(task)`.

### 10.3 `build_one()`: one task, test-first

```
[write-tests]  Test Writer → visible tests in the app + held-back tests in the run folder
               new tests must lint and import (checked; 1 rewrite with the errors; still broken → dropped)
               run them once: they should FAIL now (they test code that doesn't exist yet)
               commit "test: <title> (AC-..)"          → task_base = this commit
attempt 1..N (N = max_attempts, default 3):
  [build]      Aider edits code (with last attempt's failure feedback)
               _protect_tests(): restore every test file to task_base (the builder can't weaken tests)
  [test]       _gate(): fix → lint → build → full test suite
               pass  → [review] → [commit] "feat: <title> (task N)" → done
               fail  → record error hash; revert to task_base; feedback = short failure summary; next attempt
               same error twice (loop) or task token cap hit → stop early
out of attempts:
  only the task's new tests fail, nothing else broke → commit "feat(partial)", status "unverified"
  anything else (regressions, lint/build broken)    → revert to green_sha, status "stuck", next task
```

### 10.4 The gate: `_gate()`

1. `fix`: deterministic auto-fixes first (`ruff check --fix`), free, no tokens.
2. `lint`, `build` (`compileall`), `test` (pytest with a JUnit XML report).
3. Compare per-test results (from JUnit) with the **baseline**:
   - **regressions** = tests that passed before and fail now;
   - **failing** = any failing test, minus tests that already failed before the factory started (repo mode),
     minus tests of criteria retired by a change request.
4. `ok = lint ok and build ok and suite ran and no regressions and no failing`.
5. Builds a **short feedback text**: lint errors, build errors, regression names, failing test names plus only the key
   error lines (`failing_summary()`), all trimmed. Short feedback = fewer tokens on the retry and less noise for
   a weak model.

After a green commit, the baseline is refreshed to include the task's new tests, so the *next* task can't break them.

### 10.5 Anti-cheating: `_protect_tests()`

A model told "make the tests pass" may edit the tests instead of the code (reward hacking). After every Builder run:

- the task's own test files are checked out again from `task_base`;
- in a new app the whole `tests/` folder is restored;
- in an existing repo, every changed file matching `TEST_LIKE` (`tests/`, `test_*.py`, `*.spec.ts`, `*Test.java`, ...)
  that existed at `task_base` is restored, except files a change request explicitly allowed (`update_tests`).

The prompt also says "do NOT edit tests", but the **code-level restore is the real guarantee**.

### 10.6 Review step: `_review()`

Runs only after the gate passes (section 11). Rule **blockers** send the task back to the Builder *without*
reverting (the tests already pass; just fix the finding). On the last attempt nothing blocks; findings are reported.

### 10.7 Revert and the "always green" invariant

`git.revert_to(sha)` = `git reset --hard sha` + `git clean -fd`. Because the factory commits only green states and
reverts every failed attempt, `workspaces/<id>` **always** sits on a commit where lint, build and tests pass
(or on an explicitly marked `feat(partial)` commit). You can stop the run at any moment and have a working app.

### 10.8 Integration

For each part:

1. Final full test run. Tests of retired criteria are removed from the count. **Criteria coverage** = criteria
   with at least one passing test whose name contains `test_ac_<n>_`.
2. **Held-back tests**: copied next to the real tests, run once, deleted. Never committed, never seen by the builder.
3. **Runtime proof**: if there's a Dockerfile and Docker runs → `docker build`, `docker run` on a free port, poll
   `/health` until 200 (60 s). Otherwise `localrun.start_and_check()` starts the app from its venv and polls
   `/health`. The result is a `health` event with the URL.

**CCA-F angle:** this is the "evaluator–optimizer" loop with an **objective evaluator** (tests), plus
checkpoint/rollback. Exam-style lesson: when an agent misbehaves, fix it with a **code-level gate** (restore test
files, compare against baseline, cap attempts, detect repeated errors), not only by adding a sentence to the prompt.
In Claude Code the equivalent tools are **hooks** (e.g. a PreToolUse hook that blocks edits to `tests/`) and
**permission rules**.

---

## 11. The reviewer: `core/review.py`

Cheapest checks first:

1. **Rule checks (free, every passing attempt).** `standards/rules.yaml` lists rules like:
   - `SF-SEC-01` no secrets in code (blocker, regex),
   - `SF-QA-01` no `.only` / `skip` tests (blocker, regex),
   - `SF-CLEAN-01` no TODO/FIXME (major), `SF-ERR-01` no bare `except:` (major), ...
   The regex runs **only on lines the task added** (`git diff base --unified=0`, parsed by `added_lines()`), only in
   files matching `applies_to`. `git add --intent-to-add .` makes new files appear in the diff. Max 5 hits per rule.
2. **AI review (one call per task, small model).** Gets the rules of `type: reviewer` that apply to the changed
   files, the criteria, the task title and the diff (trimmed to `max_diff_chars`). Mode in `factory.yaml`
   (`quality.review.ai`): `off`, `advisory` (default: report only) or `blocking`.

Why AI review is advisory by default: an AI's opinion shouldn't throw away code that passes every test. Findings
go to `docs/review.md` and the scorecard.

**CCA-F angle:** layered guardrails ordered by cost: deterministic checks first, LLM-as-judge last and only on the
final diff. The exam may ask how to keep review cost down or reduce false positives from an LLM judge.

---

## 12. Budgets and loop detection: `core/guard.py`

`config/factory.yaml` budgets:

| Budget | Default | Enforced where |
| --- | --- | --- |
| `run_minutes` | 110 | Supervisor skips work phases; `build_all` stops starting tasks |
| `reserve_minutes` | 6 | No new task/attempt in the last 6 minutes |
| `task_attempts` | 3 | `build_one` attempt loop |
| `run_tokens` | 400,000 | `build_all` checks `tokens_used()` before each task |
| `task_tokens` | 35,000 | `build_one` stops retrying one task |
| `max_tasks` | 6 | Passed to the Planner prompt |
| `same_error_limit` | 2 | Loop detection |

The blueprint may **lower** budgets, never raise them (`blueprint.resolve()` takes `min()` with factory.yaml).
Start options `minutes=` and `deadline=16:20` shorten the deadline too.

**Loop detection:** `error_hash(text)` normalises the error (numbers → `N`, paths → `PATH`, whitespace collapsed,
last 2000 chars) and takes a short SHA-1. The same normalised error twice in one task = the model is going in
circles → stop retrying. Normalising matters: without it, a changing line number or temp path would make every
error look "new".

**CCA-F angle:** agents need hard stop conditions: max iterations, token/time budgets, and repeated-failure
detection. In the Claude Agent SDK this is `max_turns` and your own budget checks; the exam treats "no stop
condition" as a design flaw.

---

## 13. The blueprint: `core/blueprint.py`

The blueprint is the per-run "dynamic config" (`runs/<id>/blueprint.yaml`): `app_name`, `mode`, `app_type`,
`parts` (role + stack + db), `auth`, `deploy`, `budgets`, `assumptions`.

Safety rules, all enforced by Pydantic:

1. **Choices, not free text.** `Part.stack` must exist in `stacks/catalog.yaml`; `role`, `db`, `auth` are `Literal`s;
   `app_name` must match `^[a-z][a-z0-9-]{1,40}$`; unknown `app_type` falls back to `generic`.
2. **Precedence:** overrides > start options > AI answer > defaults. `resolve()` merges, validates, and if the AI's
   answer is invalid, falls back to `defaults()` (still applying overrides). Problems are logged as `retry` events.
3. **Every guess is recorded** in `assumptions` (e.g. "Chosen by the user at start: backend=python-fastapi").
4. **Frozen** once saved: later phases only read it.

**CCA-F angle:** constrain the model's output space with enums/schemas and validate in code, with a safe default when
validation fails. Same idea as `enum` in a Claude tool's `input_schema`.

---

## 14. Change requests: `core/changes.py`

Requirements may change mid-run ("a change request lands at 3:30"). Ways in: the dashboard button,
`factory.py change <id>`, or a file dropped into `change-requests/` (renamed `*.done` once ingested).

`apply_pending(sup)` is called between phases, tasks and attempts. The strategy minimises tokens:

| When | What happens |
| --- | --- |
| Before requirements exist | Text is appended to `spec.md`. No model call |
| Before the plan exists | One model call: new criteria only; the planner plans everything later |
| After planning | **One** `change_request` agent call for all pending changes → an edit plan of `ops` |

The code then **checks every op against real task states**:

- `drop` only works on a `waiting` task (saves its whole build cycle); otherwise ignored with a note;
- `amend` works on a waiting task, or on the task being built (applied between attempts; its tests are rewritten);
- `amend` on a finished task becomes `add` a new "Change: ..." task;
- new tasks are inserted **right after the current task** (the change is what judges check);
- replaced criteria get `superseded_by`; their `test_ac_<n>_` tests are **retired** (not counted, not regressions);
- every new criterion must end up in some task, otherwise the code adds it to one.

A change after the run finished calls `reopen_if_finished()`: removes `build/integration/deliver` from
`phases_done`, so `resume` redoes just those.

**CCA-F angle:** the model proposes an edit plan; deterministic code validates it against the current state before
applying it. That's the safe pattern for any agent that mutates state (approve/validate before execute).

---

## 15. Existing-repo mode: `core/repo.py`

`factory.py run --spec problem.md --repo <folder or git URL>` changes a codebase the factory didn't write.
All detection is **deterministic, no model call**:

1. `prepare()` clones into `workspaces/<run>/` on branch `factory/<run>`. The original is never touched.
2. `detect()` finds parts by manifest (`package.json`, `pyproject.toml`, `pom.xml`, `go.mod`, ...), classifies
   frontend/backend by dependencies (react/vue/angular vs express/fastify/nest), and writes a **profile** with the
   same keys as `stacks/<stack>/profile.yaml` (install/lint/build/test/run commands, test dir, example test).
3. `summary()` / `context_for_agents()` give the agents a tree, the commands, the README start and contributor rule
   files (`AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md`, ...).

Fairness rules (in `scaffold_existing`): lint only files the factory changed (`{changed}` placeholder); a check
that already fails before any change is switched off and logged; tests that already fail never block the gate.
With start option `push=yes`, `deliver` pushes the branch.

**CCA-F angle:** "brownfield" agent work = discover conventions first (read `CLAUDE.md`/`AGENTS.md`, find the test
command), establish a baseline, and only judge the agent on what it changed. Claude Code's `CLAUDE.md` memory is
exactly the "contributor rules" input here.

---

## 16. Running commands safely: `tools/runner.py`

`run_step(part_dir, profile, "test")` → `StepResult(ok, output, passed, total, tests)`.

- Commands come from the stack's `profile.yaml`; placeholders are filled: `{python}` = the **app's own venv**
  (created on first use, so generated apps never share packages with the factory), `{files}`, `{changed_py}`.
- Env: `CI=1`, `NO_COLOR=1`, `FORCE_COLOR=0`, and ANSI codes are stripped, because colour codes waste tokens when
  output is sent back to a model.
- Per-step timeouts (install 900 s, test 600 s, ...).
- Test steps: old JUnit files are deleted first, then results are parsed per test (`tools/junit.py`), giving
  `{"tests/test_todos.py::test_ac_1_create": True, ...}`. Per-test results are what make regression detection
  possible. If a test tool has no per-test report (`results: exit`), the whole suite counts as one test.
- `trim()` keeps the **end** of long output (errors are at the end).

---

## 17. Smaller pieces

- **`core/questions.py`**: the factory can ask a person a question (`questions.jsonl` + `question` event). It polls
  `answers.jsonl` until a timeout, then returns `None` and the caller records an assumption. A run never hangs on
  a human. An answer counts as a **human intervention**.
- **`core/metrics.py`**: one pass over events builds tokens by role/model, phase durations, retries, repeated
  errors (`error_hash` seen ≥ 2 times), tests, review counts, change timeline, and
  `human_interventions = count(human) + count(answer)`. Start options and change requests are counted separately,
  because they are input, not intervention. `equivalent_cost_usd` prices tokens with a reference table even though
  free models cost $0.
- **`core/quota.py`**: reads the last 2 days of local `events.jsonl` files, sums tokens per model for "last 24 h"
  and "since midnight UTC" (Groq doesn't say which window it uses, so both are shown), compares with `limits` in
  `models.yaml`, and estimates runs left.
- **`core/status.py`**: the short organizer status block (task, station, tests, commits, cost, stuck, time).
- **`tools/git.py`**: every git call sets author, `core.autocrlf=false` and `GIT_TERMINAL_PROMPT=0` (never waits for
  a password prompt). Commit messages follow Conventional Commits (`chore:`, `test:`, `feat:`, `feat(partial):`).
- **`tools/docker.py` / `tools/localrun.py`**: build, run on a free port (`socket.bind(("127.0.0.1", 0))`), poll
  `/health`, collect logs. Local mode keeps the app running and stores its PID so the next run can stop it.

---

## 18. Control screen: `control/api.py` and `control/dashboard_api.py`

- `uvicorn control.api:app --port 8080`. Serves the theme from `ui/themes/<theme>/` at `/` and the JSON API.
- **Process isolation:** the API never imports and runs the Supervisor in its own process. `_spawn()` starts
  `python factory.py resume <id>` as a **separate process** (output to `runs/<id>/process.log`). The screen survives a
  crashed run; a run survives a closed screen.
- It talks to runs only through the run folder: reads `state.json`, `events.jsonl`, `docs/`; writes
  `control.json` (pause/stop), `answers.jsonl`, `changes/cr-N.md`.
- `GET /runs/{id}/events` is a **Server-Sent Events** stream: every second it re-reads the log and pushes events with
  `seq` greater than the last one sent, ending at `run_end`.
- `dashboard_api.py` is an **adapter**: it translates the factory's event names into the shapes the dashboard UI
  expects (`test_result → gate`, `fallback → llm_error`, ...), so the UI and the factory can change independently.
- Pause/resume/restart from the screen are logged as `human` events (interventions). Stop is logged by the Supervisor.

**CCA-F angle:** human-in-the-loop controls (pause, stop, answer a question) and a live trace view are part of
production agent design. Note the honesty rule: every human action is counted.

---

## 19. Config files at a glance

| File | Holds |
| --- | --- |
| `config/factory.yaml` | paths, budgets, phase order, quality/review mode, defaults, price table, control screen |
| `config/models.yaml` | providers (base URL, key env var), chains per role, free-tier limits, gateway retry settings |
| `config/agents.yaml` | per agent: prompt file, model chain, temperature, output schema, retries |
| `stacks/catalog.yaml` | the stacks the Architect may choose (`ready` vs `planned`) |
| `stacks/<stack>/profile.yaml` | how to install, lint, fix, test, build, run that stack; what the template provides |
| `standards/rules.yaml` | code rules for the Reviewer (regex / script / reviewer) |

---

## 20. One run, step by step (`--mock`, todo spec)

1. `python factory.py run --spec practice/specs/todo.md --mock` → env `FACTORY_MOCK_LLM=1`, `FACTORY_CONSOLE=1`.
2. `create_run` → `runs/r-.../spec.md`, `state.json` (status `created`).
3. `Supervisor.run()` → heartbeat thread starts → `run_start`.
4. **intake**: logs the spec.
5. **requirements**: `run_agent("requirements")` → mock JSON → `requirements.json/.md` with AC-1..AC-n.
6. **architecture**: architect JSON → `resolve()` validates against the catalog → `blueprint.yaml` (python-fastapi,
   sqlite, auth mock) + `design.md`.
7. **scaffold**: template copied to `workspaces/r-.../backend/`, venv created, `pip install`, baseline tests pass,
   commit `chore: scaffold`.
8. **plan**: planner JSON → tasks saved; uncovered criteria added to the last task; `plan.md`.
9. **build**, for each task: test writer → `tests/test_task_1.py` committed (`test:`) → mock builder copies
   `llm/mock/builder/1/app/...` → tests restored → gate (ruff fix, ruff, compileall, pytest) → review rules →
   commit `feat: ... (task 1)`.
10. **integration**: full test run, coverage of `test_ac_<n>_`, held-back tests, Docker or local `/health`.
11. **deliver**: `metrics.json`, `status.md`, `SUMMARY.md` with scorecard.
12. `run_end` → CLI prints `finished: done` and exits 0.

Open `runs/<id>/events.jsonl` next to this list to see each step as an event.

---

## 21. Findings while reading the code

Things worth knowing (or fixing). None of them breaks the normal path; they're listed so they don't surprise you.

1. **Duplicate event `seq` across processes.** `EventLog` keeps `seq` in memory per process, and the lock is a
   `threading.Lock` (in-process only). When the Control API emits an event (e.g. `human` on pause) while the factory
   process is running, both processes number from their own counter, so two lines can share a `seq`. The SSE stream
   sends only events with `seq > last sent`, so one of the two can be skipped on the live screen. The file itself
   still has both lines, so metrics stay correct.
2. **The Architect's `budgets.minutes` may not shorten the run.** `build_all()` builds a `Guard` from the blueprint's
   minutes but then sets `guard.deadline = sup.guard.deadline`. So the deadline comes from `factory.yaml` and the
   `minutes`/`deadline` start options (`_apply_time_options`), not from a lower value the Architect wrote.
   `max_attempts` from the blueprint does apply.
3. **"Retries" metric includes non-retry notes.** `plan()` and `architecture()` emit `retry` events for "criteria added
   to the last task" and "blueprint invalid". These count in `loops.retries` on the dashboard although no model
   call was repeated.
4. **Second docstring in `build_task()` is dead text.** In `agents/builder.py` the function has two string literals;
   only the first is the docstring, so the "Returns (ran_ok, output)" note doesn't show in `help()`.
5. **Stale doc references.** `core/events.py` points to `docs/handbook/04-events.md` (real name:
   `04-events-and-metrics.md`); `agents/test_writer.py` and `config/factory.yaml` point to `05-quality.md`, which
   doesn't exist. The README also repeats "See `CHANGELOG.md`." twice in the status line.
6. **`tokens_used()` re-reads the whole event log** each time it's called (before every task and after every failed
   attempt). Fine for runs of a few thousand lines; worth caching if logs get large.

---

## 22. Concept index

| Concept | Where in code | One-line meaning |
| --- | --- | --- |
| Deterministic orchestrator | `core/supervisor.py` | Code decides the path; AI fills in steps |
| Event sourcing / structured trace | `core/events.py`, `core/metrics.py` | Append-only log; all numbers derived from it |
| Checkpoint + resume | `core/state.py` | Atomic save after every step; skip finished steps |
| Model fallback chain | `llm/gateway.py` | Try models in order; back off on 429 |
| Structured output + repair loop | `agents/base.py` | Validate JSON, send the error back, retry |
| Constrained choices | `core/blueprint.py` | Enums/catalog instead of free text; safe defaults |
| Test-first (TDD) for agents | `core/build_loop.py` | Tests written and committed before the code |
| Held-out evaluation | Test Writer `held_back` | Hidden tests measure overfitting |
| Anti reward hacking | `_protect_tests()` | Builder can't change tests; restored by git |
| Objective gate + rollback | `_gate()`, `git.revert_to` | Only green commits survive |
| Regression detection | baseline + JUnit per-test | Compare test-by-test against last green |
| Loop detection | `core/guard.py` `error_hash` | Normalised error seen twice = stop |
| Budgets | `factory.yaml` budgets | Time, tokens per run/task, attempts, tasks |
| Cheapest checks first | `core/review.py` | Regex rules before LLM review |
| Human in the loop, never blocking | `core/questions.py`, `control.json` | Ask with timeout; pause/stop via file |
| Secret masking | `core/settings.mask` | Scrub at the one output choke point |
| Process isolation + file IPC | `control/api.py` | Screen and run are separate processes |
| Mock mode | `FACTORY_MOCK_LLM` | Whole pipeline testable with no keys |


## 19. Added on contest eve (11-12 Dec): where to find it

| What | Where |
|---|---|
| Organizers' layer: `config/contest.yaml`, `organizers/rules.yaml`, `organizers/skills/*.md` on top of ours | `core/settings.py: config()`, `core/review.py: load_rules()`, `agents/base.py: playbook()`, `core/repo.py: ui_skills()` |
| Test doctor (a wrong new test is corrected, never deleted) | `core/build_loop.py: _test_doctor()`, `llm/prompts/test_doctor.md` |
| Ask a person when stuck (opt-in) | `core/build_loop.py: _ask_human()`, `factory.human_help` in `config/factory.yaml` |
| What the test writer sees (project tests, earlier factory tests, current code, pattern files) | `core/build_loop.py: _related_tests()` |
| Read-only pattern files for the builder | `core/repo.py: reference_files()`, passed as Aider `--read` files |
| jest-dom matchers rewritten when the library is missing | `core/guards.py: plain_matchers()` |
| Empty model answers move to the next model in the same try | `agents/builder.py` (the `empty` check) |
| Criteria coverage: any naming style; "keeps working" criteria | `core/build_loop.py: names_criterion()`, `keep_working_criteria()` |
| Change requests: part-relative test paths, "also support" keeps defaults, task titles | `core/changes.py: _part_paths()`, `llm/prompts/change_request.md` |
| Test ids: forward slashes, JUnit classes to files | `tools/junit.py: parse_junit()`, `map_class_ids()` |
| Jest `--config`/ESM flags, pnpm/yarn safety | `core/repo.py: _node()` |
| API explorer (routes from code + Try it) | `core/api_routes.py`, `control/explorer.html`, `control/dashboard_api.py: /api/app/endpoints`, `/api/app/call` |
| GitHub compare link after the push | `core/supervisor.py` (deliver, `compare_url`) |
| Readable side panel | `ui/themes/default/dashboard.js: retryHtml()`, `testList()`, `diffFiles()`, `taskStory()` |

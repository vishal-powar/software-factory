# Hand-off: 14 Dec 2026 session (post-contest-fixes), kept up to date since

For the next person (or the next Claude session) picking up the Software Factory. Read `CLAUDE.md` first for the
rules: `main` is frozen, work on `post-contest-fixes`, no employer name anywhere, keys only in `.env`, and the
checks in `CLAUDE.md` ("Checks").

**The work follows the plan in section 8 (agreed 25 Dec).** Take the next open task there, finish it with its check,
commit, and mark it done in the plan's table. Sections 1-7 are the history that led to it; section 9 records every
real check.

---

## 1. What this session did

### Overnight list (13–14 Dec, all done and pushed)
- Existing repos: a UI library's own agent docs (llms.txt, AGENTS.md) go to the builder (`core/ui_libs.py`),
  capped at ~1,500 tokens (`BUDGET = 6000` chars).
- Factory UI design system (`standards/design-system/`), frontend starters for React, Vue, Angular, vanilla
  (`stacks/`), UI library per run (`quality.ui_library`), design brief after the plan (`core/design.py`), UI checks
  in integration (`core/ui_checks.py`; the browser part needs Playwright).
- Control screen Settings panel: run, quality, agents, providers and keys (stored in `.env`, shown as last 4),
  models and chains (`config/local.yaml`).
- Hints from a person go to the right place (`core/hints.py`); the model check at run start orders by speed.
- Factory Floor add-on and Sunset UI support removed from the repo (kept in `C:\work\factory-floor-addon` and
  `C:\work\sunset-ui-addon`, each with INTEGRATE.md).
- The rerun of the final set up in `C:\work\rerun-final` (see section 3).

### Daytime requests (14 Dec)
- "Run app" starts the run's database and "Stop app" stops it (`control/dashboard_api.py: _run_db, _stop_app`).
- Settings > Git & GitHub: this machine's `gh` login is shown, browser sign-in (`gh auth login --web`), or a token
  in `.env`; identity and a repo access test (`core/git_settings.py`).
- Runs push only when chosen: `defaults.push: false`; the start form shows "No" first.
- GitHub issues poller off by default (`addons.issues: false`); a switch on the start form, or
  `--option issues=yes`.

### Rerun fixes (14 Dec): four reruns of the contest final on the Groq free tier
| Commit | What |
| --- | --- |
| 08d7b81 | Files a change needs (registry found by imports), "too large" parsed over two lines, contract routes never "missing", dependencies checked at plan time (hard / soft / dropped), "existing tests keep passing" is not a task, `(pnpm ...)` parsed, an earlier run's database freed from port 5432 |
| 4e59dcf | App port read from its log (API_PORT=4000), invented quoted texts kept as "example wording", fresh check retries once and keeps its output |
| 9b91c54 | Groq limits counted as Groq counts them (input vs ITPM, input+reply vs TPM), big file -> new file + registry, last size level drops the test files and the playbook, one size check before the tests, split only when the criteria are the reason, stop at the first "no model fits", fresh check on the long temp path (Vite and Windows 8.3 names) |
| 6814658 | A refusal teaches the estimate ratio only about the request we estimated (cap 1.5x), big asked-for files come as an outline (`repo.outline`), the builder is told not to ask for files, the planner hooks new code in where the criteria say |

---

## 2. Why the reruns fail where the contest final worked

Same repo, same file sizes. On 12 Dec every builder call went to the judges' shared model (`event:z-ai/glm-5.3-flash`,
14 calls, prompts up to 20,000 tokens, no per-minute limit). That model was removed from the config on 13 Dec
(fb6010f). Since then the builder is Groq's free tier only: about 7,000 input / 8,000 total tokens per request,
the same on every key. A request bigger than that never fits: waiting (pacing), more keys (daily limits) and
timeouts do not help, only a smaller request or a bigger model.

Budget of one builder request on the free tier: Aider's own prompt ~1,500 + our instruction ~1,300-1,600 + reply
2,000 (qwen) / 3,000 (gpt-oss) leaves ~2,500-3,000 tokens (~10-12 KB) for code files and tests.

The dependable fix is a builder model with a larger per-request limit (an OpenRouter key under Settings > Models &
chains, or Groq's paid tier). The code layers make the free tier workable, not comfortable.

---

## 3. The reruns

`C:\work\rerun-final`: the contest repo at the author's last commit `f7874ba`, no remote (nothing can be pushed),
`RERUN.md`, `problem-statement.md`, `compare.py` (git-excluded). Start it from the control screen ("Repo folder"
= that folder, Push = No) or the CLI. Compare runs with
`C:\work\sf-clean\.venv\Scripts\python C:\work\rerun-final\compare.py <old run> <new run>` from `C:\work\sf-clean`.

Kept run folders (`runs/`, `workspaces/`, and their Docker volumes): the final `r-20261212-121233-fc61`, and the
reruns `r-20261214-073548-e06b`, `r-20261214-083704-48ae`, `r-20261214-091215-ebdf`.

| Run | Result | Main cause |
| --- | --- | --- |
| fc61 (final, 12 Dec) | 3 done, 1 partial, 1 stuck | judges' model, no limit |
| 041f (removed) | 0 of 6; tasks 2-6 skipped | Aider added files mid-call (12.5K), dependency chain, port 5432 held |
| e06b | 1 of 11 | every task held a 9.5-11 KB file; splitting made 5 tasks into 11 |
| 48ae | 0 of 5 | one refusal taught a wrong 1.94x ratio; every task judged too big |
| ebdf (last) | 0 of 5 | see section 4 |

---

## 4. The last run (r-20261214-091215-ebdf): issues found, not fixed

What worked: plan in new files (`src/routes/autoPlan.ts` + `app.ts`; the tab in `VoyageDetailPage.tsx` as AC-1
asks), dependency check, contract routes overruled in the Test Judge, pacing, the stop at the first refusal, app
health on 4000, the fresh check (backend 32/32, frontend 9/9), no regressions. 16 model calls, 75K tokens.
Task 1 made the first real code edits of any rerun.

What failed, by cause:

1. **New files are never given to Aider (most important).** `agents/builder.py: build_task` passes only
   `existing = [f for f in files if (part_dir / f).exists()]`. The new `src/routes/autoPlan.ts` was not in the
   chat, so the model ("I need to modify apps/api/src/routes/voyages.ts to add the new routes") asked for
   `voyages.ts` and `schema.ts`. This undoes the "new code in a new file" strategy.
   Fix: pass the task's new files to Aider too (it creates a missing file it is given) and name them in the
   instruction ("create src/routes/autoPlan.ts").
2. **Requests still grow mid-call.** Despite the "do not ask for files" rule, the model asked; `--yes-always` made
   Aider add the files and resend: 20,319 and 8,533 tokens refused (attempts 1 and 2). The stop at the first
   refusal worked. Fix options: run Aider without auto-adding asked files (answer "no" to "Add file to the chat?":
   check Aider 0.86's options, or drop `--yes-always` and feed "n" on stdin), and/or put the outline of a big file
   in a read-only file passed with `--read` from the first attempt.
3. **The builder never saw the project's database patterns.** At shrink level 1+ the reference files are dropped
   ("0 reference file(s)"), and `schema.ts` came only as an outline (column names, no types). Attempts 3 and 4
   wrote Drizzle code that does not compile: `db.query.X(...)` called as a function (TS2349) and `eq()` with the
   wrong argument types. Fix: keep one small pattern file (a sibling route that queries the database, e.g.
   `routes/activity.ts`) at every level, and put column types in the schema outline (`id: serial`,
   `voyageId: integer`).
4. **The check before the tests and the builder disagree on size.** Task 2's check passed (with the 20% margin),
   then the builder said "no model fits" at ~7,348 tokens with the reply. The builder's last-level prompt is more
   than 20% bigger than what `smallest_prompt` counts. Likely: the UI library card (`ui_libs.card`, added to
   `conv_call` only at build time), the "tests not shown" note, and the estimate ratio calibrated upward by task
   1's calls. Fix: build both from one function so they count exactly the same text; log both numbers.
5. **Dependencies made one failure skip three tasks.** Tasks 3 and 4 hard-depend on task 2 (they share
   `AutoPlanTab.tsx`, which task 2 creates): correct by the rule, but nothing of the frontend was built. Consider
   letting a task that creates the shared file run anyway when the earlier task failed only for size.
6. **The factory asked a person for a hint** (question 7f2bc9a7) and the answer ("try minimizing the request token
   size, if still fails skip the task for now") counts as a human intervention. The hint cannot be acted on by
   the builder; `core/hints.py` could route "smaller request" / "skip" hints to the size levels and to "stuck".

Minor: an `llm_call` with 0 prompt and 0 completion tokens on attempt 2 (a call that failed before sending);
the test writer still writes "weak" type-only assertions the judge keeps with a note.

---

## 5. Next steps (in order)

**Status on 22 Dec** (branch `post-contest-fixes`, not pushed):
- Step 1 done: issue 1 (new files in the chat, named in the instruction) and issue 2 (big files hidden from
  Aider's add-file step with `--aiderignore`; Aider 0.86 filters its addable files through it), commit 87d9a97.
- Step 2 done: issue 4 (one message and one conventions function for the check and the builder; the UI library
  card no longer replaces the outlines and the design brief), ac15d4b; issue 3 (a pattern file up to 3 KB at
  shrink levels 1-2; typed schema outline), e3e5832.
- Step 3: `python factory.py sizecheck <run>` added (f991847). On run ebdf it says NO FIT for task 2
  (`VoyageDetailPage.tsx`, 9.5 KB, nothing registers the pages folder), which the old scratch check missed. The
  mock run on the real repo is still to do.
- Step 5, first part done: tests write runs to a temp folder (`tests/conftest.py`), 63decdb. It found a bug: the
  builder wrote Aider's settings into `runs/` without creating the folder (a fresh clone has none).
- Still open: step 3's mock run, step 4 (a bigger builder model), issues 5 and 6, the parked cleanup; a big
  frontend page (task 2's case) has no way in yet besides a bigger model.

1. Fix issue 1 (new files to Aider) and issue 2 (no mid-call adding). These two caused most of the last run's
   failures. Test with a mock of Aider's output, then the size check (below).
2. Fix issue 4 (one shared size function) and issue 3 (a pattern file at every level; typed schema outline).
3. Before the next real run, check without tokens:
   - the size check: `scratchpad`-style script that loads a run's plan and prints each task's smallest prompt
     against every model's limit (the one used on 14 Dec lives in the session scratchpad; worth turning into
     `factory.py sizecheck <run>`), at estimate ratios 1.0 and 1.15;
   - a mock run on the real repo:
     `FACTORY_MOCK_LLM=1 python factory.py run --mock --mode feature --repo C:/work/rerun-final --spec C:/work/rerun-final/problem-statement.md --option push=no --option issues=no`.
4. Strongly consider a builder model with a larger per-request limit for this repo (Settings > Models & chains).
   With one, none of the size layers needs to act, as on contest day.
5. Small leftovers: some tests write into the real `runs/` folder (point it at a temp folder in tests); the
   "parked contest cleanup" (rename or remove contest-only files and wording) stays last.
6. Update `CLAUDE.md`: test count (266 pass, 2 skipped on 14 Dec), the rerun history, and these next steps.

---

## 5b. Root cause and the generic plan (22 Dec)

**Root cause.** The builder assumed the model's request always holds the whole file to edit plus all the context.
Nothing planned that space: there was no budget and no other way to edit when a file does not fit. One request
holds Aider's own instructions (~1,800 tokens), the factory's context, every file to edit in full (Aider's edits
quote the file, so the whole file is sent), and the reply. On a ~8K-token model about 2,500-3,000 tokens are left for
files. Each rerun showed one symptom of that, and each fix used numbers tuned on this repo and this model (6,000-byte
"big file", 3,000-byte pattern file, four fixed shrink levels). Those numbers are wrong for a 4K or a 128K model, and
a file that must be edited and cannot fit (rerun ebdf task 2) had no way in at all.

**Plan (generic: any repo, any model):**
1. Budget from the model: each builder model's input room comes from its limits (input per minute, tokens per
   minute minus the reply, context window minus the reply, and what the API itself said). Every size decision uses
   that budget; no byte thresholds.
2. Fill by priority instead of fixed levels: required first (the task, its criteria and notes, the files to
   edit), then optional parts, best first, each only while it fits: project conventions, API contract, failure
   details, test files, the migration file, a pattern file, outlines, UI card, design brief, playbook, longer
   feedback, other reference files, repo map.
3. A ladder of ways to edit when the required part does not fit: the whole file; new code in a new file and its
   registry; a region edit (the model sees the file's skeleton with line numbers, picks the lines it needs, and
   answers with search/replace blocks the factory applies; the request holds a slice, never the file); stuck, with
   the reason in numbers.
4. Tests on made-up repos at made-up limits (4K, 8K, 32K, none), not on the contest repo.

**Done on 22 Dec** (8c98dfb, 8b5ccbe): steps 1-4 above. On rerun ebdf, `sizecheck` now gives every task a way in
(task 2 fits whole on qwen at ~4,200 tokens: conventions and UI card kept; API contract, design brief, repo map left
out). Not done yet: cutting the API contract down to the lines a task calls (today it is all or nothing); the region
edit builds its prompt for the model with the most room, so a smaller model in the chain is not a fallback there;
no real run has used the region edit yet.

**Checks on 23 Dec, before any rerun** (86199aa, cefa425):
- The API contract per task (`contract.for_task`), ahead of general conventions.
- Mock run on the contest repo (no tokens): all tasks done, final check 32/32 and 9/9, both apps up.
- Task 2 of rerun ebdf built with real Groq models on a throwaway clone (no remote), ~60K tokens in all. It found
  and fixed: a cut reply re-sent unchanged to the model's other keys (reply size now learned per model); a refused
  total teaching a watered-down undercount (only the prompt is compared now); reasoning settings keyed on "gpt-oss"
  in the name (now models.yaml `reply`/`params`); cut replies logged as 0/0 tokens; the aiderignore file inside the
  project; a region-edit skeleton that hid deep code, prose replies, and one-shot asking (now edit rounds with NEED).
- Last results: whole file, gpt-oss-120b added the import and `<AutoPlanTab voyageId={v.id} />` to the page and
  created the tab file; region edit at a forced 4K limit, qwen asked for more lines, then placed the tab in the
  layout and created the tab file, but did not add the import (the compile check and fixer would catch it). Neither
  result went through the gate: the gate needs the run's installed workspace.
- Next: one full rerun with `python factory.py sizecheck <run>` once the plan exists.

## 6. Useful facts learned today
- Aider prints paths from the git root (`apps/api/src/...`); a part's files are relative to its folder.
- Aider wraps long lines: "Limit 7000, \nRequested 12569".
- The real Aider output does not show "Add file to the chat?" (only `.aider.chat.history.md` does); a finished
  "Tokens: ... sent" line before a refusal means the refused request was a later, grown one.
- Our chars/4 estimate was ~15% under what Aider sent.
- Windows `TEMP` may be an 8.3 short path (e.g. `C:\Users\JOHNSM~1\...`); `Path(...).resolve()` gives the long one.
- The contest API ignores `PORT` and reads `API_PORT` (4000); the factory now reads the port from the app's log.
- `docker ps --format` templates must be passed as an argument list on Windows, not through the shell.

---

## 7. Rerun 309a (23 Dec): every request fit, the context was wrong

Run `r-20261223-103026-309a` (kept), Groq free tier, stopped by hand after task 3. The plan-phase size report said
FITS for all 5 tasks and no request was refused: the size work of 22-23 Dec held. The tasks failed on what the
prompts held, not on their size.

| Task | Result | What happened |
| --- | --- | --- |
| 1 backend: generate plan | stuck after 3 tries | The prompt fit by leaving out the schema outline, the tests, and on the retry even the API contract and the failure details. qwen answered "I need to inspect the database schema and the test file" and stopped; gpt-oss wrote stubs ("we don't have details"). Try 3: gpt-oss spent its reply on reasoning (0 answer tokens), its reply room grew, no model had room left, so stuck; the region edit was never tried. |
| 2 backend: approve plan | partial | AC-8 was in task 1 and task 2, and task 2 did not depend on task 1. Its test approves a plan that was never generated (the contract says 409). Region edit: qwen asked for `schema.ts` in 50-line pieces up to line ~1,000; gpt-oss wrote the route after its SEARCH/REPLACE block, so a no-op block was applied and the route was never added (404). |
| 3 frontend: Auto Plan tab | build error | The region edit saw part of `VoyageDetailPage.tsx` and closed JSX tags in the wrong place. The gate caught it and reverted; nothing let the model fix it within the attempt. |

Root causes (generic):
1. Wrong priorities inside the budget: the files to edit are required and sent whole, while what the model needs to
   write correct code (data outline, tests, failure, contract) is optional and dropped first.
2. A size dead end ends in "stuck" instead of the next way to edit (the region edit).
3. Region edits are not checked before the gate (no-op blocks, syntax errors, unbounded NEED).
4. Plan and tests can contradict each other (one criterion in two tasks, a missing dependency, a test against the
   contract).
Small: the question sent to a person showed `Key error: });` (the wrong output line).

Across all runs: request size (A) is solved; context quality (B), builder mechanics (C), planning (D), tests (E)
and recovery (F) are open or partly done. Keys from more accounts multiply volume (tokens and requests per day,
parallel lanes), never the size of one request; no run so far hit a daily cap.

---

## 8. The plan (agreed 25 Dec)

**Goal:** a factory that completes tasks on free models. The fixed phases and the test workflow stay the backbone;
the builder becomes a loop of small steps (each request well under the smallest model's room, so free-tier keys
become parallel lanes); later the next step after a result is chosen among allowed moves. A bigger model stays an
optional lane, not the foundation.

**Rules for every task below:**
- One task = one commit (or a few small ones), on `post-contest-fixes`. Mark it done in the table with the commit.
- Never step down: new behaviour that changes how tasks are built goes behind a setting, off by default, until it
  beats the old one on the same real checks. Old tests keep passing.
- No numbers tuned to one repo or one model: sizes come from the model's limits (`guards.room`), tests use made-up
  repos at made-up limits (4K, 8K, 32K, none).
- Checks, cheapest first (none of T/Q/F uses tokens):
  - **T**: a new test for the change (mock model, made-up limits).
  - **Q**: quick lane `python -m pytest -q -m "not slow"` (~2 min), after every task.
  - **F**: full suite + `practice --mock` 7/7, at the end of each phase, before a push.
  - **R**: one task of a saved run rebuilt with real models (`factory.py smoke`, P0.1), a few thousand tokens.
  - **Run**: a full rerun of the contest final, started by a person (Push = No, `C:\work\rerun-final`).
- Push only when the person says so.

### Phase 0: measure (before changing the builder)

| ID | Task | Done when | Status |
| --- | --- | --- | --- |
| P0.1 | `python factory.py smoke <run> <task> [--model M] [--mode M]`: rebuild one task of a saved run on a throwaway clone of its workspace (remote removed, push off), through the gate, print the result, tokens and diff. Replaces the scratch `smoke_task.py`. | T (mock model) + Q; R on 309a task 1 prints a result | done (`core/smoke.py`); it borrows the run's own workspace on a side branch and restores it, no clone; `--mode` comes with P3.4 |
| P0.2 | Baseline: 309a tasks 1-3 with today's builder through `smoke`; record result, tokens, calls in section 9. | Table filled | done: 0 of 3, 32.3K tokens |
| P0.3 | Bigger-model rerun (person): add a key with a large request limit, `python factory.py models`, full rerun. Answers whether request size is the main issue. Record in section 9. | Run recorded | open (person) |

### Phase 1: the four fixes and routing (days)

| ID | Task | Done when | Status |
| --- | --- | --- | --- |
| P1.0 | The API contract takes its types from the project: the contract step gets the data model the code declares (`core/test_context.py: data_model`: ORM schemas, TypeScript interfaces, Python models, `CREATE TABLE`; P1.1 reuses it), a request carries what the person picked, and no prompt uses the contest repo as its example. Added 25 Dec after the P0.2 baseline. | T; Q; R: the 309a contract from three models | done: ids right in 17 of 17 replies |
| P1.1 | Required context first: the task's contract part, the failure details (on a retry), the task's test lines (its `it(...)` blocks) and the data outline of the tables it touches become required, and the signatures of the project files the task's files import (agreed for frontend tasks; extended to backend after a check, section 9); the files to edit go in whole only if they fit after that, otherwise the region edit. | T at 4K/8K/32K: the failure and tests are never left out while a file is sent whole; Q; R 309a task 1 | built behind `agents.builder.context_first`, **off**: 0 of 3, as the old builder; compare again after P1.3 |
| P1.2 | No "stuck" on a size dead end: when every model is ruled out by size within an attempt, fall back to the region edit in the same attempt. A reply with reasoning but no answer is "thinking used the reply", not "prompt too large". | T; Q | done, on by default: a size limit met in an attempt leads to the region edit; Groq's output limit is its own kind (section 9) |
| P1.3 | Region edit checks itself each round: a no-op block or code outside blocks, a syntax/type error in the changed files (the stack's own check, changed files only), NEED capped to the room left and files outside the task given as outlines; each goes back to the model in the next round. Also continues a cut reply. | T (made-up repo, scripted replies); Q; R 309a tasks 2 and 3 | built behind `agents.builder.region_checks`, **off**: 0 of 3 done, but tasks 2 and 3 now compile (section 9) |
| P1.4 | Plan checks without a model: one criterion in one task per part; a soft dependency when a task's criteria use an endpoint the contract gives to another task. Logged as guard lines. | T; Q | done, on by default (`core/sizing.py: one_task_each, soft_deps`): both 309a contradictions are found in its saved plan (section 9) |
| P1.5 | The test judge gets the task's contract part; a test that contradicts it (e.g. approve without a plan where the contract says 409) is sent back. | T (mock judge reply); Q | done, on with `quality.test_review: ai`: a 409 the test runs into is found 4 of 4 times, no false alarm in 10 (section 9) |
| P1.6 | The question to a person shows the assertion or error line, not the last output line. | T; Q | done (`tools/junit.py: key_error`; section 9) |
| P1.7 | Most complete prompt first: among models that can take a call, the one that gets the fullest prompt goes first (builder and gateway); chain order breaks ties. Groq keeps the calls it can take whole, a bigger model gets the ones Groq could take only trimmed. | T; Q; F; then a Run | built behind `agents.builder.fullest_first`, **off**: needs a run with a bigger model (P0.3) to compare (section 9) |

### Phase 2: ideas from the team's AI-SDLC kit (in the plan and test steps)

| ID | Task | Done when | Status |
| --- | --- | --- | --- |
| P2.1 | Criteria coverage: find why the 12 Dec scorecard counted 1 of 12 criteria covered; tests carry their criterion ID (TC/AC) so coverage is counted from names. | T; Q; the final's report recount explained | open |
| P2.2 | Definition of Ready before a task builds, one guard: its dependencies done, its contract part present (if it has an API), its tests written. A task that is not ready waits or is re-planned, with the reason logged. | T; Q | open |
| P2.3 | Traceability in the trail: `factory-logs/traceability.md`, criterion -> tests -> task -> commit, written from the event log. | T; Q | open |
| P2.4 | `python factory.py retro <run>`: no model; reads events and saved replies and lists what blocked the models ("asked for file X", "stub", "reply cut", no-op edits), as input for the next fixes. | T on a saved run; Q | open |
| P2.5 | (Later, optional) Contract -> generated types for TypeScript parts, so frontend tasks call typed functions. | decided after P3 | open |

### Phase 3: the tool-loop builder (1-2 weeks, behind `agents.builder.mode: loop`, default `aider`)

| ID | Task | Done when | Status |
| --- | --- | --- | --- |
| P3.1 | Design note `docs/builder-loop.md`: the actions (outline, read lines, search, edit block, run the task's tests, done), the layout of one request (task + contract part + working note + current view + last result), its budget from `guards.room`, the working note rewritten each step, stop rules (steps, tokens, time). Agreed with the person before code. | note agreed | open |
| P3.2 | Tools layer: pure functions on the workspace, reusing `region_edit.apply_blocks`, `repo.outline` and the gate's test runner. | T; Q | open |
| P3.3 | Loop engine with a scripted mock model: parses actions, keeps every request within the room (4K and 8K made-up limits), updates the working note, stops cleanly. | T; Q | open |
| P3.4 | Wire into `build_task` behind the setting; the gate, review and commit stay as they are. | practice --mock 7/7 in loop mode; F | open |
| P3.5 | Lanes: each step goes to the model/key with room now (reuse `order_by_room`, keys, daily quota). | T; Q | open |
| P3.6 | Real check: 309a tasks 1-3 in loop mode against the P0.2 baseline; record in section 9. | R table filled | open |
| P3.7 | Full free-tier rerun in loop mode; make it the default only if it beats the baseline. | Run recorded, decision noted | open |

### Phase 4: the next step chosen from the result

| ID | Task | Done when | Status |
| --- | --- | --- | --- |
| P4.1 | One function `next_move(task, result)` holding today's rules after a gate result (retry, test doctor, fixer, another model, re-plan/split, wait for a dependency, skip, stuck); no behaviour change. Old handoff issues 5 (one failure skipping dependants) and 6 (hints) are handled here. | T: every current path gives the same move; Q; F | open |
| P4.2 | A small model call chooses among the allowed moves with a short reason, rules as fallback, loop limits; behind a setting, off by default. | T (mock); Q; F; a Run compared | open |

Parked, last: the contest cleanup (rename or remove contest-only files and wording).

---

## 9. Results of real checks (filled in as the plan goes)

| Date | Check | Builder / models | Result | Tokens | Notes |
| --- | --- | --- | --- | --- | --- |
| 23 Dec | Run 309a (tasks 1-3) | Aider, Groq free | 0 done, 1 partial, 1 stuck, 1 build error | 144K | section 7 |
| 25 Dec | `smoke 309a 1` (P0.1 check, P0.2), 1 attempt | Aider, Groq free (qwen) | stuck: lint/build failed, 32/34 tests | 7.8K, 1 call | schema, tests, playbook left out of the prompt again; same cause as section 7 |
| 25 Dec | `smoke 309a 2` (P0.2), 1 attempt | Aider, Groq free (qwen; fixer gpt-oss-20b) | stuck: build failed on one type error, 32/33 tests, none failing | 17.0K, 3 calls | a numeric id passed to a new function written for a string; the first reply (8.8K) was cut at its limit; the fixer's advice was wrong |
| 25 Dec | `smoke 309a 3` (P0.2), 1 attempt | Aider, Groq free (qwen) | stuck: build failed, 9/10 tests | 7.5K, 1 call | called `api.post`, which the project's API client does not have (it was never shown); order ids typed as strings, as the contract says |
| 25 Dec | P1.0: the 309a contract asked again, 17 calls | gpt-oss-120b, qwen, gpt-oss-20b, Groq free | id types right in 17 of 17 (before: all text); the chosen orders are in the request in 12 of 12 with the new rule, 4 of 5 without it | 67.6K | order and voyage ids number, tank ids string, as in the database |
| 25 Dec | `smoke 309a-p10 3` (P1.0), 1 attempt | Aider, Groq free (qwen) | stuck: build failed, 9/10 tests; build errors 6 -> 1, none about ids | 7.3K, 1 call | the same contract and tests as the baseline, only the id types corrected; the error left is a wrong import from the API client, which the builder is never shown (finding 3) |
| 25 Dec | `smoke 309a-p10 1` (P1.1 first try), 1 attempt | context_first, region edit (qwen) | no code written, wrongly marked partial | 5.1K, 1 call | the model asked for the schema and helpers with empty blocks; led to signatures for backend tasks and "nothing applied is no edit" |
| 25 Dec | `smoke 309a-p10 1`, `2`, `3` (P1.1), 1 attempt each | context_first, region edit (qwen) | 0 of 3: build failed (32/34 tests); no code written; build failed (9/10) | 19.2K, 3 calls | replies of 1 and 3 ended exactly at the 2,000-token limit |
| 25 Dec | `smoke 309a-p10 1`, `2` (comparison), 1 attempt each | old builder (qwen; fixer gpt-oss-20b) | 0 of 2: build failed (32/34); build failed (32/33) | 24.5K, 4 calls | id type mix-ups in both, with the corrected contract |
| 25 Dec | `smoke 309a-p10 1`, `2`, `3` (P1.3 first version) | context_first + region_checks (qwen, gpt-oss-120b) | 0 of 3: no code kept; build failed; build failed (9/10) | 77.0K, 15 calls | errors not sent, page sliced after the new file, 3 rounds too few: all fixed |
| 25 Dec | the same (P1.3 second version) | the same | 0 of 3: no code kept; "done" 33/33 but hollow (see below); partial, compiles (9/10) | 52.6K, 10 calls | led to the data types sent with the errors, and more room after a cut first block |
| 25 Dec | the same (P1.3 final) | the same | 0 of 3: task 1 broke the app, reverted; task 2 compiles, its test fails; task 3 partial, compiles (9/10) | 88.4K, 18 calls | task 2 was reported "done": a fault of `smoke`, fixed |

**Baseline (P0.2): 0 of 3 tasks done, 32.3K tokens, 5 calls, one attempt each.** P3.6 compares with this: same
command, same tasks. Logs of tasks 2 and 3: `runs/r-20261223-103026-309a-smoke-2-125622` and `...-smoke-3-125805`
(on the team's machine only).

What the baseline showed:
1. None of these builder prompts held the data model, and all three tasks broke the build on a number/string id mix-up
   (task 1 in the rerun, tries 2 and 3). This is P1.1.
2. The API contract has the wrong id types: `string`, while the project's order and voyage ids are integers. The
   contract model gets routes, plan, criteria and file names, never the data model, and the example in
   `llm/prompts/contract.md` is this very feature with `orderIds: string[]`: the reply repeats it. P1.1 alone does not
   fix this: the builder would get the right types next to a contract that says "use exactly these fields".
   Fixed by P1.0. A saved run keeps its old contract: for the checks from P1.1 on use
   `runs/r-20261223-103026-309a-p10`, a copy of 309a with only the id types of its contract corrected.
3. A frontend task is not shown what its files import (API client, types), so it guesses their shape.
4. The fixer gets the first 2,500 characters of each changed file, not the lines around the error: for task 2 it
   advised on a line it could not see.

**What the P1.1 comparison showed (one attempt per task, so chance plays a part):** context_first did not beat the old
builder (0 of 3 each), so it stays off.
1. The reply is now the limit: in tasks 1 and 3 it stopped at 2,000 tokens, the edits after it were lost and the half
   change went to the gate (task 3: only unused imports left, no wrong import or id type). The region edit sees a cut
   reply only when it holds no complete block. It should keep the complete blocks and ask for the rest (P1.3).
2. Task 2: the model again asked for files with empty blocks, although told that none can be shown. P1.3 sends such a
   reply back in the next round.
3. Task 1: the data model lists only tables the task's text names; the code also needed products, tanks and orders, and
   guessed their id types and a field.
4. Groq refused three requests on an output limit for qwen (1,000 output tokens a minute), which `guards.py` does not
   know: it was read as a limit on the whole request.

**What the P1.3 checks showed (one attempt per task):** no task is done, so both settings stay off. Compile errors are no
longer what stops tasks 2 and 3; the tokens against one old attempt: task 1 about 6x (two
tries), task 2 1.6x, task 3 2x.
1. A pass can be hollow: told only which names were wrong, the model deleted the revenue and the safety check, and the
   test (an empty voyage, revenue 0) passed. The errors now come with the data types they name and "never remove".
   The reviewer did object, but findings do not block the last attempt.
2. Task 2's test approves a voyage without a plan and expects 200; the code refuses with 409. That is the
   contradiction P1.5 is for. The code also joins one table twice, which no test runs.
3. Task 3's one failing test looks wrong itself: its voyage lacks most fields, and it uses `toContain` with a
   pattern, which can never match. The test doctor tried and its correction was rejected.
4. Task 1 is too large for one model of this size: two endpoints and a planner. qwen's replies were cut twice, then
   gpt-oss-120b broke the route file. The last round is not checked, so the gate got a file that does not compile.
5. Groq's output limit is still read as a limit on the whole request: that model and key is then left out (P1.2).
6. `smoke` ignored the rebuilt task's own failing test when the saved run listed it as known failing (task 2). Fixed;
   no earlier row changes, because those attempts failed for other reasons too.

**What the P1.5 checks showed (real judge, gpt-oss-20b, on 309a's own tests; no build):**
1. The judge had the contract already. It could not use it: the planned routes were not among the app's routes, so its
   one verdict per test was "route not defined", which code overruled to "ok". It now gets the planned routes.
2. Asked for a verdict, it saw task 2's contradiction (approve without a plan, 200 expected, contract 409) in 1 of 3
   tries; asked for the status the contract gives, 0 of 5: the test's title told it that a plan existed. Asked to copy
   the line that creates what the call needs, 10 of 10 (6 while trying the question, 4 with the final code). That is
   the new `test_state` call: only for backend tasks whose contract part has a 409, ~1.4K tokens.
3. The rewrite needs the contract's other calls: without them the test writer invented a route in 2 of 2 tries, with
   them it used the planned one in 3 of 3. Still weak: 2 of these 3 expect 400 where the contract says 409 in a second
   test, and they guess ids of the test data. A check for a wrong error status would also reject fair tests (a 403 or
   404 needs no plan), so there is none.
4. Task 3's test that could never pass was the factory's own doing: `toHaveTextContent(/x/)` was rewritten to
   `toContain(/x/)`. It is `toMatch` now. Its voyage without most fields is still the test writer's.
5. Not checked: a whole task from writing its tests to the build. `smoke` reuses the saved tests, so 309a's saved bad
   tests stay as they are there.

**What the P1.2 checks showed (25 Dec, real Groq):**
1. Groq's output limit does not hold steadily: in the 309a runs qwen replies of over 1,000 tokens passed 26 times and
   were refused 7 times under "Limit 1000". It says nothing about the prompt, so that model and key now go last in the
   chain for a minute and no size is learned. In four long replies in a row Groq refused one this way ("Requested
   1890"); the next key answered, both keys kept their full room, and the refused key had answered a call before it.
2. A reply that was all thinking (gpt-oss-20b given 60 tokens) is no answer now: the gateway goes to the next model with
   1.5x the reply. 60, 90 and 135 tokens were all too few for that question, and the error says so.
3. `smoke 309a-p10 1 --attempts 2` (both new builder settings off, 6 calls, 30.3K tokens): the dead end came up by
   itself. In attempt 2 gpt-oss-120b's reply was cut, its reply room grew, no model could take the prompt, and the
   region edit took over in the same attempt (309a ended "stuck" there). The task still failed: attempt 1 left 2 tests
   failing, and the region edit's only block changed nothing (P1.3's checks, off here, are for that). Groq refused qwen
   on its output limit twice in this run, and no size limit was learned from it.
4. Not checked: these fixes together with `context_first` and `region_checks` on.

**What the P1.4 checks showed (25 Dec, on the four saved plans that have an API contract; no model, no build):**
1. 309a: AC-8 (approve) goes out of the generate task, because the contract gives its endpoint to task 2; AC-2 and AC-5
   stay only in the later of two screen tasks (task 3 had 5 criteria, over the planner's 3; now 3). ebdf: one double
   criterion. The other two plans had none.
2. The rule in the plan's words (a criterion uses another task's endpoint) did not find 309a's missing link: AC-8 names
   only its own endpoint. So a 409 of the task's own endpoint counts too: "no plan to approve" links it to
   `POST .../auto-plan`. The approve task's prompts now hold that endpoint. In e06b and ebdf five screen tasks got the
   link to the endpoint their button calls.
3. A task never loses its only criterion (it would get no tests): the double stays, with a guard line.
4. Not found: a state error the contract writes as 400 or 404 (48ae: "400 Plan not found or not generated"). When the
   earlier task fails, the later one is still built; its test can then fail for that reason alone (a notice says so).

**What the P1.6 check showed (25 Dec, saved runs, no model):** all 4 questions asked so far showed a useless line
(`});`, `Error: Transform failed with 1 error:`, `}`, `});`): the last line of the failure text is the test's source. The
question now takes the first compile error with its place, else the first assertion, else any error. Of the 37 saved
failures that hold an error, 35 now show it; the other 2 hold only a UI library's hint, not the error.

**A compiler's first errors reach the retry (25 Dec, on by default, `tools/runner.py: first_errors`):** the gate kept the
LAST 1,200 characters of lint and build output, and in 17 of 29 saved build failures the start was cut off, with the
first error's file and line. It now starts at the first error and shortens the details under each error until the places
fit. Real `tsc` on four typical errors in the 309a workspace (5.7K characters): the old text held 0 of 4 places, the new
one 4 of 4, and 2 of 4 within the 900 characters a small model's prompt always gets. The steps' own output keeps 20,000
characters instead of 4,000, so the region edit's checks and the "only lines we added" lint filter see more errors too.
Not checked: whether a build succeeds more often (needs a run). Test and install output is still cut from the end.

**What the P1.7 check showed (25 Dec, first attempt of the 10 saved tasks of 309a and ebdf; no model called; the bigger
model is a made-up one of 128K, last in the chain):**
1. With today's Groq chain the first model is the same in every case, on or off: the setting costs nothing there.
2. With the bigger model added, Groq keeps the 5 tasks it can take whole and the bigger model gets the 5 that Groq would
   have trimmed (2 to 4 parts left out). With the chain's order alone, Groq builds all 10.
3. With `context_first` on, Groq keeps 1 of 10: 5 fit only the bigger model, 4 more would lose one part on Groq. A free
   bigger model with few requests a day may run out then; the chain goes on with Groq.
4. The gateway needs no change: its requests have one size, so a model either takes the whole request or is skipped.
5. Fixed on the way, always on: each model's room this minute is judged by its own prompt. The largest prompt counted for
   all, so one bigger model in the chain would have made every used Groq key look busy.
6. End of phase 1: quick lane 399 passed, 2 skipped; the 11 slow tests passed; `practice --mock` 7/7.

Proposed, not agreed yet:
- A major review finding about a missing criterion also blocks on the last attempt (P1.3 checks, 1).
- The data model also lists the tables the task's files import (3).
- P1.6 also gives the fixer the lines around each error (finding 4).

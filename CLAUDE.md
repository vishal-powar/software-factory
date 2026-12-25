# Software Factory: working notes for Claude Code

Read this first. It is the hand-over from the contest (12 Dec 2026) so a new session can carry on.

**Current work: the plan in `handoff.md` section 8 (agreed 25 Dec).** Take the next open task, finish it with its
check, commit, and mark it done in the plan's table; record every real-model check in `handoff.md` section 9.
Plan rules: one task = one commit; new build behaviour behind a setting (off by default) until it beats the old one
on the same real checks; sizes from the model's limits, never tuned to one repo; push only when the team says so.

## What this repo is

A Python "software factory": it takes a problem statement (and optionally an existing repo), plans, writes tests
first, builds with Aider, checks every task with gates, and pushes each green task. Public, MIT licensed.

- Phases: intake, requirements, architecture, scaffold, plan, build, integration, deliver (`core/supervisor.py`).
- Build loop per task: write tests -> build (Aider) -> gate (tests, lint, typecheck, regressions) -> review
  (a second model) -> commit/push (`core/build_loop.py`, `agents/builder.py`).
- `runs/<id>/events.jsonl` is the source of truth for a run; `runs/<id>/process.log` is the readable log.
- Models: `llm/gateway.py` (planner, test writer, reviewer, ...) and `agents/builder.py` (Aider) walk a chain of
  models from `config/models.yaml`; `config/contest.yaml` is merged on top of `factory.yaml`, `agents.yaml`,
  `models.yaml` (lists replaced whole). Keys only in `.env`.
- Existing-repo mode: clone, detect the stack (`core/repo.py`), database via Docker Compose (`core/database.py`),
  baseline tests, fair gate (only changed lines linted, tests failing before are ignored), test doctor, guards
  (`core/guards.py`), change requests (`core/changes.py`), trail files (`core/trail.py`: FACTORY.md, factory-logs/).
- Control screen: `python -m uvicorn control.api:app --port 8080`. CLI: `python factory.py --help`
  (doctor, models, quota, practice --mock, change, sizecheck, smoke, ...). `python factory.py smoke <run> <task>`
  rebuilds one task of a saved run with real models through the gate (push off; the run's workspace is borrowed on
  a side branch and restored; its events go to a copy of the run folder).

## Branch rules (important)

- `main` is frozen: it is what the contest judges evaluate. Never push, merge or open PRs into `main` until the
  team says judging is over.
- Work on `post-contest-fixes` (or branches from it). Commit there; the team tests from this branch.
- No company name of the team's employer anywhere in this repo (code, docs, prompts, commit messages, git emails).
  Git identity: `vishal-powar <vrphead@outlook.com>`.
- Keep teammates' branches as they are; never force-push.

## Security rules

- Never print, paste or commit keys. They live only in `.env` (git-ignored). Do not open `.env`.
- The private UI-library registry token lives only in `~/.npmrc`, never in the project.
- A practice run on the contest repo must not be able to push: use a local clone with its remote removed
  (`git remote remove origin`) and Push = No.

## Checks

```
python -m pytest -q -m "not slow"                     # quick lane, ~2 min: after each change (401 tests)
python -m pytest -q                                   # full suite, ~17 min: once before a push (412 on 25 Dec: 410 pass, 2 skipped)
FACTORY_MOCK_LLM=1 python factory.py practice --mock  # 7/7 PASS: once before a push
```

None of these calls a model: they use no API tokens. The 11 tests marked `slow` each run a whole mock factory run
(Docker, app start) and take ~95% of the suite's time; the quick lane leaves them out. Run one check at a time:
several at once share Docker and take far longer.

## What happened in the final run (12 Dec) and what is already fixed

Contest repo: a pnpm workspace (Fastify 5, Drizzle, Postgres 17, React 19, Vite 7, Vitest 4, a private UI library).

Fixed on `main` before the deadline:
- Windows line endings: git runs with `core.autocrlf=input` (`tools/git.py`, `core/repo.py`).
- Planner makes small tasks (`llm/prompts/planner.md`).
- Migration hint: a schema change gets the migrations folder and "add the next migration" (`agents/builder.py`).
- Room ordering keeps a model without a per-minute limit in its chain place (`core/guards.py`).
- Fit-aware routing (first part): after a "Request too large ... Limit N, Requested M" the builder skips models the
  prompt cannot fit; qwen3.8-27b has `itpm: 7000` (`core/guards.py: fits/note_too_large`).
- Issues poller off for the contest (`addons:` in config).

Fixed on `post-contest-fixes` (commit 7c183df):
1. The test writer gets the project's test helpers (`_test_helpers` in `core/build_loop.py`). Root cause: the API
   is under `/api` and `test/helpers.ts` adds the prefix and the token; the factory's tests used raw URLs -> 404.
2. Test-first imports: a new test importing a file the task will create is not "broken" (`_expected_missing`).
   Root cause: all new UI tests were dropped, then tasks passed on the old tests alone.
3. No "done" without a code change or new tests.
4. A partial commit becomes the checkpoint (`state.green_sha`), so a later revert never undoes pushed work.
5. Push conflict in trail files: rebase with `-X theirs` (this run's commits win), abort cleanly otherwise.

## Open improvements: status on 14 Dec

The twelve items from the 12 Dec final ("Factory improvements after the 12 Dec final") are all done on
`post-contest-fixes`, except a rehearsal on a repo as big as the real one:

1. Fail fast on "too large": Aider is stopped at the first rejection (c30e388).
2. Shrink the prompt when no model fits: three levels, repo map down to 0 (a355f9c).
3. The same fit check in `llm/gateway.py` (e19cc1e).
4. New tests checked against the app before the build: raw URLs, missing routes (86c7131, e672f98 Test Judge).
5. Test doctor sees the helpers and runs on all-404 (1cf1fe6).
6. Keep the best attempt (58ecfd3).
7. Fixer for compile/lint-only failures (28d5e12).
8. Another builder model after the same failure twice (28d5e12).
9. A person's hint: "the test is wrong" goes to the test doctor first, "use model X" puts X first in the builder's
   chain (or a notice says it is not in the chain); `core/hints.py`.
10. Model check at run start (08c36e8): all models at once, dead ones skipped all run, slow ones (over
    `models.slow_seconds`, or 3x slower than the fastest) go last. A tiny prompt, not a builder-sized one: the fit of
    each prompt is checked per call, and a builder-sized prompt per model would eat a free tier's minute.
11. The run's database container is stopped at the end (f5b3b45).
12. Rehearsal on a repo as big as the real one: four reruns of the 12 Dec final on the Groq free tier (14 Dec),
    all short of the contest result, because the judges' unlimited builder model is gone and this repo's files do
    not fit Groq's ~8K-token request. What went wrong and what was fixed: `handoff.md`. Its issues 1-4 were fixed
    on 22 Dec; before another real run, use `python factory.py sizecheck <run>` and a mock run on the repo.

Added on 13-14 Dec (beyond the list):
- Look and feel: four frontend starters (React, Vue, Angular, vanilla; `stacks/`), the Factory UI design system
  (`standards/design-system/`, plain CSS, light/dark), UI library per run (`quality.ui_library`: factory, tailwind,
  bootstrap, shadcn; set up by code in `core/ui_setup.py`, falls back to Factory UI on any failure), a design brief
  after the plan (`core/design.py`, `docs/design.md`), UI checks in integration (`core/ui_checks.py`; the browser part
  needs Playwright, not installed by default).
- Existing repos: a UI library's own agent docs (llms.txt, AGENTS.md) go to the builder (`core/ui_libs.py`).
- Control screen Settings (gear beside the theme switch): run, quality, agents, providers & keys (stored in `.env`,
  shown as last 4 only), models & chains (`config/local.yaml`, git-ignored; `core/local_models.py`).
- Removed and kept outside the repo: the Factory Floor add-on (`C:\work\factory-floor-addon`) and Sunset UI support
  (`C:\work\sunset-ui-addon`), each with INTEGRATE.md. The only add-on left is the GitHub issues poller
  (`addons.issues`): off by default since 14 Dec (it comments on every open issue); per run, the start form's
  "GitHub issues as change requests" or `--option issues=yes`.

Added on 22 Dec (handoff.md issues 1-4 and next steps):
- Builder: the task's new files go in the chat; big files not in the chat are hidden from Aider's "add file"
  through an `--aiderignore` file, so a request cannot grow mid-call; a small pattern file (a sibling, up to 3 KB)
  stays at the middle shrink levels; schema outlines carry column types.
- One size count: the check before the tests and the builder use the same message (`builder.message`) and the
  same conventions (`build_loop._call_conventions`).
- `python factory.py sizecheck <run>`: each open task's smallest prompt against the builder's models, no tokens.
- Tests write runs and workspaces to a temp folder (`tests/conftest.py`, `FACTORY_RUNS_DIR`/`FACTORY_WORKSPACES_DIR`).
- Size is planned from the model, not tuned to a repo (handoff.md 5b): `guards.room(entry, reply)` is a model's
  input room per request (itpm, tpm minus reply, `context` minus reply, limits the API stated);
  `builder.plan_prompt` fills each model's request by priority (required part first: task, criteria, notes, files
  to edit); when the files to edit fit no model whole, `agents/region_edit.py` edits them by the line ranges the
  model picks from a skeleton. Tests at made-up limits: `tests/test_budget.py`.

23-25 Dec:
- Plan phase logs each task's size (FITS / REGION / NO FIT); quick test lane (`-m "not slow"`).
- Phase 1 of the plan is built (25 Dec). Off by default until a real run shows they help, all under `agents.builder`:
  `context_first`, `region_checks`, `fullest_first`. The other parts are on. Results: `handoff.md` section 9.
- Rerun 309a (23 Dec, Groq free): every request fit, tasks failed on what the prompts left out (schema, tests,
  failure), a size dead end ended in "stuck", region edits were unchecked, plan/test contradictions
  (`handoff.md` section 7). Keys from more accounts add volume, never a bigger request.
- The plan (`handoff.md` section 8): phase 0 measure (`factory.py smoke`, baseline, a bigger-model rerun), phase 1
  the four fixes and "most complete prompt first" routing, phase 2 ideas from the team's AI-SDLC kit (criterion IDs
  in tests, Definition of Ready, traceability, `factory.py retro`), phase 3 a tool-loop builder of small requests
  (behind `agents.builder.mode: loop`), phase 4 the next step chosen among allowed moves.

## Useful facts

- Groq free tier: per model per key ~8K tokens/min (qwen3.8-27b: 7K input/min), ~200K tokens/day. Extra keys add
  speed and daily allowance, not per-call capacity.
- (Gone after the contest; removed from the config on 13 Dec.) The judges' shared model was set up as provider `event` (`EVENT_BASE_URL`, `EVENT_API_KEY`); it changed during
  the day (qwen3-coder-next, then z-ai/glm-5.3-flash) and its speed changed with load.
- `config/contest.yaml` at hand-over: builder `event:z-ai/glm-5.3-flash` first, planner and review on Groq first,
  three Groq keys (`groq`, `groq2`, `groq3`), timeout 300 s, repo map 512.
- Reading a run: `runs/<id>/events.jsonl` (types: llm_call, fallback, test_result, retry, revert, task_done,
  task_partial, stuck, push, question, answer).

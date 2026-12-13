# Software Factory: working notes for Claude Code

Read this first. It is the hand-over from the contest (12 Dec 2026) so a new session can carry on.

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
  (doctor, models, quota, practice --mock, change, ...).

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

## Checks before every commit

```
python -m pytest -q                                   # ~5 min, all must pass (138 at hand-over)
FACTORY_MOCK_LLM=1 python factory.py practice --mock  # 7/7 PASS, no tokens used
```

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

## Open improvements (do these next, in order)

Full reasoning and evidence: the team's doc "Factory improvements after the 12 Dec final".

1. Fail fast on "too large": Aider retries ~70 s before giving up; make the first rejection cost ~1 s.
2. Shrink the prompt when no model fits (repo map 768 -> 256, drop the reference file, only the task's files)
   before falling back to an unlimited model.
3. The same fit check in `llm/gateway.py` (planner, test writer, reviewer).
4. Check new tests against the existing code before building: setup calls must succeed; a 404/401 on them means
   the test is wrong (rewrite the test). Detect the base path existing tests use (e.g. `/api`) and fix raw URLs.
5. Test doctor sees the helpers too, and runs as soon as every call in a new test returns 404.
6. Keep the best attempt instead of reverting to the task start (tries reached 32/34 and were thrown away).
7. Fixer for compile/syntax-only failures: send only the error lines and the file (`llm/prompts/fixer.md` exists).
8. Switch to a different builder model after the same failure twice.
9. A person's hint about a wrong test goes to the test doctor, not only to the builder; hints like "use model X"
   need an explicit action.
10. Model preflight at startup: one builder-sized prompt per model; order chains by fit and speed.
11. Stop the run's database container at the end of a run (port 5432 stayed taken between runs).
12. Rehearse on a repo as big as the real one (prompt-size problems only show there).

## Useful facts

- Groq free tier: per model per key ~8K tokens/min (qwen3.8-27b: 7K input/min), ~200K tokens/day. Extra keys add
  speed and daily allowance, not per-call capacity.
- (Gone after the contest; removed from the config on 13 Dec.) The judges' shared model was set up as provider `event` (`EVENT_BASE_URL`, `EVENT_API_KEY`); it changed during
  the day (qwen3-coder-next, then z-ai/glm-5.3-flash) and its speed changed with load.
- `config/contest.yaml` at hand-over: builder `event:z-ai/glm-5.3-flash` first, planner and review on Groq first,
  three Groq keys (`groq`, `groq2`, `groq3`), timeout 300 s, repo map 512.
- Reading a run: `runs/<id>/events.jsonl` (types: llm_call, fallback, test_result, retry, revert, task_done,
  task_partial, stuck, push, question, answer).

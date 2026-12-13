# 07 · Scaffold, build loop and integration (core/build_loop.py)

## Scaffold
1. Copies `stacks/<stack>/template/` to `workspaces/<run-id>/<role>/` for every part in the blueprint, fills `{{app_name}}`.
   A frontend then gets the run's UI library, set up by code (`core/ui_setup.py`): `factory` (the Factory UI design
   system in `src/ui/`, default), `tailwind` or `bootstrap` (on top of Factory UI), or `shadcn` (React only). One
   choice per run (`quality.ui_library` or the start option); if it cannot be set up the template goes back to plain
   Factory UI. Frontend templates: `react-vite-ts`, `vue-vite-ts`, `angular` (Angular 21, Vitest), `vanilla-vite`.
2. `git init` at `workspaces/<run-id>/` (one repo for all parts).
3. Per part: install (own `.venv`), lint, build, tests → **baseline** event. The template must be green.
4. Commit `chore: scaffold ...`. This is the first **green commit**.

## Build loop, per task (dashboard stations in brackets)
| Step | What happens | Event |
| --- | --- | --- |
| [write-tests] | Test writer writes visible tests to `tests/test_task_<n>.py` and held-back tests to `runs/<id>/held_back/`. Visible tests must fail before the build. Commit `test: ...` | `tests_written` |
| [build] | Builder = Aider with the `coder` chain; gets the task, its criteria, `stacks/<stack>/conventions.md` and (from attempt 2) a short failure summary | `llm_call` (Aider tokens) |
| (guard) | Any change the Builder made under `tests/` is thrown away | |
| [test] | `fix` (ruff --fix, free) → lint → build → full test suite. Pass = lint ok, build ok, no regressions, no failing tests | `test_result` |
| fail | Revert to the task's start; retry with the failure summary. Same error twice = loop → stop early | `retry`, `revert` |
| [review] | M2: Reviewer agent. M1: auto-approved | `review` |
| [commit] | `feat: <title> (task n)`; baseline now includes the new tests | `commit`, `task_done` |

After the last attempt: if only the task's own new tests fail → commit as `feat(partial)` and mark **unverified**;
otherwise revert to the last green commit and mark **stuck**. The run always continues with the next task.

## Integration
1. Final full test run; **criteria coverage** = criteria with at least one passing test named `test_ac_<n>_...`.
2. **Held-back tests** copied in, run once, removed (never committed). Their pass rate forecasts the hidden tests.
3. **Docker**: build the image, start it on a free port, wait for `/health` → `health` event with the URL. The
   container keeps running so the app can be opened from the dashboard. **Without Docker**, `tools/localrun.py`
   starts the app from its own environment (`run_local` in the profile) and checks `/health` the same way.

## Mock mode
`--mock` uses `llm/mock/test_writer/<task>.json` and `llm/mock/builder/<task>/` (a correct todo API), so the whole
loop runs and can be demonstrated without keys. A real run uses Aider with free models.

## Where to change things
- Attempts per task, loop limit: `config/factory.yaml` → `budgets`.
- What the Builder is told: `agents/builder.py: instruction()` and `stacks/<stack>/conventions.md`.
- Gate rules: `core/build_loop.py: _gate()`.
- Commands per stack: `stacks/<stack>/profile.yaml` (`install`, `fix`, `lint`, `test`, `test_one`, `build`, `port`, `health`).

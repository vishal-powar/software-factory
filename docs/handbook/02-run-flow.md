# 02 · How a run flows (core/supervisor.py)

`factory.py run` creates `runs/<run-id>/` (spec, overrides, state) and starts the **Supervisor**, which runs
these phases in order (list in `config/factory.yaml`):

| Phase | Writes | Status |
| --- | --- | --- |
| intake | `spec.md` | M0 done |
| requirements | `docs/requirements.md` + `.json` (criteria AC-1…, UI spec) | M0 done |
| architecture | `blueprint.yaml`, `docs/design.md` | M0 done |
| scaffold | templates → `workspaces/<run-id>/<role>/`, install, baseline, first commit | M1 done |
| plan | `docs/plan.md` + tasks in `state.json` | M0 done |
| build | per task: tests → code (Aider) → gate → retry → commit (Reviewer in M2) | M1 done |
| integration | final tests, criteria coverage, held-back tests, Docker health (compose, e2e, screenshots in M3) | M1 done |
| deliver | `docs/SUMMARY.md` (tasks, tests, commits), `metrics.json` (PR + merge in M3) | M1 done |

**Resume:** after every phase the state is saved. `factory.py resume <id>` skips finished phases.
**Pause/stop:** the Control API writes `runs/<id>/control.json`; the Supervisor checks it between phases and tasks.
**Budgets:** `core/guard.py` stops the run when `run_minutes` is used up and detects repeated errors.

To add a phase: add its name to `phases` in `config/factory.yaml` and a method of the same name to `Supervisor`,
registered in `self.handlers`.

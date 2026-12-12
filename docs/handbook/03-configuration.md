# 03 · Configuration

| File | What to change there |
| --- | --- |
| `config/factory.yaml` | budgets, phase order, quality thresholds, defaults (stack, auth), price table |
| `config/models.yaml` | providers and **fallback chains** (`planner`, `coder`, `review`); tried left to right |
| `config/agents.yaml` | per agent: prompt file, chain, temperature, output schema, retries |
| `stacks/catalog.yaml` | the templates the Architect may choose (`id`, `kind`, `tags`, `status`) |
| `standards/rules.yaml` | code rules: id, severity, files, how checked (script / regex / reviewer) |
| `standards/skills/*.md` | knowledge given to agents (e.g. `skills/ui/react.md`) |
| `standards/ui-patterns/*.md` | reference layouts per app type (calculator, todo, …) |
| `runs/<id>/blueprint.yaml` | per run, written by the Architect; **don't edit by hand during a run** |

**Blueprint rules (core/blueprint.py):** stack must be a catalog id; invalid answers fall back to defaults;
precedence is overrides → spec → AI → defaults; budgets can be lowered, never raised; guesses go in `assumptions`.

**Run options (start form / `--option`)** are part of the run's input, given together with the problem
statement, so they are **not** human interventions (the organizers count config edits *after* the problem is
given as interventions). Fields: app name, backend, frontend, database, login, time budget, tries per task;
"Auto" lets the Architect decide. They are saved to `runs/<id>/options.json`, logged as `run_option` events,
applied by `core/blueprint.py: apply_options()` on top of the Architect's answer, and written into the
blueprint's `assumptions` ("Chosen by the user at start: ..."). CLI: `--option backend=python-fastapi --option auth=mock`.

**The organizers' layer (contest day):** `config/contest.yaml` is merged on top of `factory.yaml`, `agents.yaml` and
`models.yaml` (only what changes); `organizers/rules.yaml` adds to our rules; `organizers/skills/all.md`,
`<agent>.md` and `frontend.md` are added after our playbooks. Our own files stay untouched. Templates that still
start with `<!--` are ignored. `python factory.py doctor` shows what is active. Full guide: `docs/CONTEST-DAY.md`.

**Ask a person when stuck (off by default):** `factory: human_help: {mode: on_stuck}`. Before a task ends partial,
once per task (at most 2 per run), the screen shows a question; an answer (counted as an intervention) becomes a
hint for one more try; no answer within `wait_seconds` (180) and the run carries on.

**Time:** the start form's **Deadline** (a clock time) is the safe choice on contest day: a change request that
reopens a finished run keeps the same end time. A **time budget** (minutes) restarts from the reopen.

**Changing models on contest day:** edit the chains in `config/models.yaml`, then run `python factory.py models`.
It sends a one-word request to every model and prints OK / the error, so you know the chain works before a demo.

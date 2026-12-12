# Token rules

Our own rules for spending free-tier tokens well. On Groq, each model allows 8K tokens per minute
and 200K per day, so **tokens are also time**: a 190K-token run needs at least ~12 minutes just to
stay under the per-minute limit. Every rule below saves both.

Principle: **the model writes only what is unique to this problem.** Everything predictable comes
from templates or free tools.

| # | Rule | Where it lives |
|---|------|----------------|
| T1 | **Template first.** Login, UI shell, Docker files, health check, error handling and smoke tests are ready-made template code. The model never writes them. | `stacks/<stack>/template/` (M2/M3) |
| T2 | **Free checks before paid checks.** Lint, build, tests and `rules.yaml` checks run as tools. The LLM reviewer runs once per task, on the diff, on a small model. | gate in `core/build_loop.py`; reviewer (M2) |
| T3 | **Small context.** The builder gets only the task's files and the test file, plus a short conventions card (under 1K characters). Big docs go in as a short cheat sheet, only for tasks that need them. | `agents/builder.py`, `stacks/<stack>/conventions.md` |
| T4 | **Few, big tasks.** At most `max_tasks` (6), usually 2–5; never plan what the template provides. | `config/factory.yaml` budgets, `llm/prompts/planner.md` |
| T5 | **Hard budgets.** `task_tokens` caps one task's retries; `run_tokens` stops new tasks; the same error twice stops retrying; retry feedback is trimmed to the key error lines (max 1.5K chars). | `config/factory.yaml`, `core/guard.py` |
| T6 | **Spread the load.** Each model has its own daily budget, so chains use several models. | `config/models.yaml` |
| T7 | **No wasted calls.** Never ask a second model after the first one's edit was applied; skip models whose key or server is missing. | `agents/builder.py` |
| T8 | **Measure.** Every model call is an `llm_call` event; `factory.py quota` shows what is left; the summary's scorecard shows tokens per done task. | `core/metrics.py`, `core/quota.py` |

When a rule changes, update this file and the CHANGELOG.

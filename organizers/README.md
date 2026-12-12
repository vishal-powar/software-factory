# The organizers' layer (contest day)

Everything the organizers give us goes **here** (and in `config/contest.yaml` + `.env`), never into our own files.
It is loaded **on top of** the factory's own rules, skills and config, which keep running unchanged:

| What they give | Put it in | Loaded by | Effect |
|---|---|---|---|
| Code standards as text (a doc, a list, a slide) | `organizers/skills/all.md` | every agent (after our constitution + playbook) | agents follow them |
| Guidelines for one role | `organizers/skills/<agent>.md` (builder, test_writer, requirements, planner, reviewer, change_request) | that agent | |
| UI/design guidelines | `organizers/skills/frontend.md` | frontend tasks (after our UI cards) | |
| Checkable rules (a pattern that must not appear) | `organizers/rules.yaml` | the Reviewer's free rule checks | blockers send the code back |
| Models, budgets, agent settings | `config/contest.yaml` | `config()`, merged on top of factory/agents/models.yaml | |
| API keys | `.env` | the gateway and Aider | never committed, masked in logs |

Our constitution's rule 1 (the existing code and its tests are the truth) still wins on a conflict.
A rule in `organizers/rules.yaml` with the same `id` as one of ours replaces ours; all others are added.
Files that still start with `<!--` (the templates) are ignored.

Check what is active: `python factory.py doctor` (section "organizers"). Full morning guide: `docs/CONTEST-DAY.md`.

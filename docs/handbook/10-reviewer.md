# 10 · Reviewer and code standards

Code: `core/review.py` · rules: `standards/rules.yaml` · config: `quality.review` in `config/factory.yaml`.

Cheapest checks first (token rule T2):

| Layer | When | Cost | Blocks? |
|---|---|---|---|
| **Rule checks** (`regex` / `script` rules) | every attempt that passes the tests | free | **blockers** fail the attempt: the builder gets the findings and fixes them **in place** (no revert: the tests already pass) |
| **AI review** (`reviewer` rules + "does it do what the criteria ask") | once per task, on the final diff, small model (`review` chain), max 6000 chars of diff | ~2-4K tokens | `ai: off` (default since 11 Dec: it never changes the app, costs ~4K tokens a task); `advisory` reports only; `blocking` lets AI blockers fail the attempt |

On the **last attempt nothing blocks any more**: findings are reported, the work is kept.

Rule checks only look at **lines the task added** (new files included), so old problems in an existing codebase
never fail us. `skip_tests: true` leaves test files out (e.g. `print` in tests is fine); `exclude:` globs too.

## Rules shipped (edit them on contest morning)

| Id | Rule | Severity | Check |
|---|---|---|---|
| SF-SEC-01 | no secrets / keys | blocker | regex |
| SF-SEC-02 | no eval, shell=True, raw HTML | major | regex |
| SF-QA-01 | no focused or skipped tests | blocker | regex |
| SF-CLEAN-01 | no TODO / FIXME / not implemented | major | regex |
| SF-CLEAN-02 | no debug output in app code | minor | regex |
| SF-ERR-01 | no swallowed errors | major | regex |
| SF-API-03 | JSON errors with code + message + right status | major | AI |
| SF-DESIGN-01 | follow the existing structure, no duplicates | major | AI |

Adding a standard the organizers announce = one entry in `standards/rules.yaml`, e.g.

```yaml
- id: ORG-01
  rule: No `any` type in TypeScript
  severity: major
  applies_to: ["**/*.ts", "**/*.tsx"]
  skip_tests: true
  check: {type: regex, pattern: ":\\s*any\\b"}
```

## Where it shows

`docs/review.md` (findings per task), the scorecard rows **Code standards** and **AI review**, and the
dashboard's task drawer (review per attempt).

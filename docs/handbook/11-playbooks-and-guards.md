# 11 · Playbooks, guards and the practice check

Why: fixing every failure in a prompt after it happened does not end. Failures come in classes; each class gets
either a line in a **playbook** (what agents should do) or a **guard** (a check without a model that stops it).

## Playbooks (`standards/skills/agents/`)

- `constitution.md`: 7 rules for every agent (existing code and tests are the truth; never invent; tests are the
  spec; smallest change; follow the codebase; decide, don't ask; exact output format).
- One playbook per role (requirements, planner, test writer, builder, change analyst, reviewer): goal, checklist,
  **known failure modes from our own runs**. Sent as the system message of every agent call (`agents/base.py:
  playbook()`); the builder gets its playbook in the Aider instructions. ~1.2K characters per call.

## Guards (`core/guards.py`, no tokens)

| Guard | Stops | How |
|---|---|---|
| invented text | requirements that pin texts nobody asked for (they contradict the app) | after the Requirements Analyst, in an existing repo: a quoted text found neither in the problem nor in the codebase becomes "a suitable text (exact wording is free)" |
| pacing | Groq rejecting a request (tokens per minute) and Aider losing ~70 s | before every model call, wait until the call fits the model's last-minute budget (`limits.<model>.tpm` in models.yaml) |
| existing wins | a task stuck because a new test contradicts the app's own test | when the app's own tests regress twice, one more attempt with "existing tests win; a new test may fail"; the task can then be delivered as partial |
| test doctor | a wrong new test burning every try | when only the task's own new tests keep failing, one model call checks test vs. criterion; if the TEST is wrong it is corrected (never deleted) and the gate reruns (`core/build_loop.py: _test_doctor`) |
| plain matchers | `toBeChecked` etc. in a project without jest-dom ("Invalid Chai property") | rewritten into plain assertions before the build, 0 tokens |
| criteria routing | an API criterion in the frontend task (or the reverse) | criteria are moved to the part their words point at (`route_criteria`) |
| model by room | waiting for a rate-limited model while another has room | models ordered by free tokens this minute (`order_by_room`) |
| empty answers | a try spent on a model that answered nothing ("hit a token limit", 0 output) | the next model is used within the same try |

Every guard that fires is logged (`guard` event), shown live, and listed in `SUMMARY.md` under **Guards**.

## The practice check

```
python factory.py practice            # real models, ~50K tokens: shop repo + feature + change request
python factory.py practice --mock     # 0 tokens: todo problem on the FastAPI template
```

Runs unattended and prints PASS/FAIL: app starts, tests pass, criteria covered, held-back tests, no stuck task,
change request delivered, no interventions. Run it after changing prompts, playbooks or guards.

## When a rehearsal fails

1. Read the run (`runs/<id>/events.jsonl`, `SUMMARY.md`).
2. Name the failure class. Checkable without a model -> a guard. Otherwise -> one line in the right playbook's
   "Known failure modes".
3. `python factory.py practice --mock`, then one real practice run.

# Agent playbooks

Every agent gets the **constitution** plus **its own playbook** as a system message (agents/base.py: `playbook()`;
the builder gets them in its rules card). Small on purpose (each under ~1K characters): they go with every call.

Ideas borrowed from open-source factories: a shared constitution (GitHub spec-kit), one standard procedure per role
(MetaGPT), project knowledge first (OpenHands microagents, Aider conventions), guardrails in the tools, not only in
the prompt (SWE-agent; ours are in `core/guards.py`).

When a rehearsal shows a new failure: add one line to the right playbook's "Known failure modes" (and, if it can be
checked without a model, a rule in `core/guards.py`). Do not grow the prompts.

| File | Agent |
|---|---|
| constitution.md | all |
| requirements.md | Requirements Analyst |
| planner.md | Planner |
| test_writer.md | Test Writer |
| builder.md | Builder (Aider) |
| change_request.md | Change Analyst |
| reviewer.md | Reviewer (when on) |

# 00 · Overview: what the factory is and how it is built

The factory is a Python program that takes a **problem statement** and returns a **running, tested app**
(milestones M1–M3), using only free AI models. It has five layers:

| Layer | Folder | AI? | Job |
| --- | --- | --- | --- |
| Control | `control/` | No | API (and screen) to start, watch, answer, stop |
| Orchestration | `core/` | No | Supervisor state machine, event log, metrics, budgets, questions |
| Agents | `agents/`, `llm/prompts/` | Yes | Requirements, Architect, Planner, Test writer, Builder, Fixer, Reviewer |
| Tools | `llm/gateway.py`, `tools/` | Calls AI / no | Model gateway, test/lint/build runners, Docker, git |
| Knowledge | `config/`, `stacks/`, `standards/` | No | Settings, templates, code rules and skills |

The one idea: **AI proposes, code decides.** Agents only produce text (requirements, plans, code edits);
plain code runs the tests, checks the container, counts tokens and decides pass or fail.

Read next: 01-setup-windows.md, then 02-run-flow.md.

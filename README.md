# Software Factory

Turns a problem statement into a running, tested, Dockerised app using **free AI models only**,
with a control screen that shows tokens, time, human interventions and loops.

Status: contest-ready (12 Dec 2026). New apps from a template, or features on an **existing codebase** (Python,
Node/TypeScript, React/Vite, Angular, Java, Go, .NET), with change requests mid-run. History: `CHANGELOG.md`.

- Contest day, step by step: [docs/CONTEST-DAY.md](docs/CONTEST-DAY.md)
- How it works inside, file by file: [docs/CODE-WALKTHROUGH.md](docs/CODE-WALKTHROUGH.md)
- Topic pages: [docs/handbook/](docs/handbook/) · practice rehearsals: [practice/REHEARSAL.md](practice/REHEARSAL.md)

## Start in 3 commands (Windows PowerShell)

```powershell
.\setup.ps1                                   # installs everything, creates .env, runs the doctor
python factory.py run --spec practice\specs\todo.md --mock   # a run with canned model replies
uvicorn control.api:app --port 8080           # control screen at http://localhost:8080/ , API page at /docs
```

macOS/Linux/WSL: `sh setup.sh`, then the same commands with `/`.

## Commands

| Command | What it does |
| --- | --- |
| `python factory.py run --spec FILE [--mock] [--override key=value]` | Start a run. FILE: `.md`, `.txt` or a typed `.pdf`. `--mock` = no keys, no network |
| `python factory.py change RUN_ID --text "..." \| --file FILE` | Give a run a change request (FILE may be a `.pdf`) |
| `python factory.py resume RUN_ID` | Continue a stopped or crashed run from its last saved step |
| `python factory.py metrics RUN_ID` | Print tokens, time, interventions, loops, tests |
| `python factory.py doctor` | Check this machine: Python, git, Docker, Node, Aider, keys, disk; the organizers' layer |
| `python factory.py models` | Send one word to every model in the chains: OK or the error |
| `python factory.py quota` | Tokens left today per key and model |
| `python factory.py practice [--mock]` | Unattended practice run with PASS/FAIL checks (`--mock`: 0 tokens) |
| `pytest -q` | Run the factory's own tests |

## Where things are

| Folder | Holds | Handbook |
| --- | --- | --- |
| `config/` | factory, models, agents settings | 03-configuration.md |
| `core/` | Supervisor, state, events, metrics, guard, blueprint | 02-run-flow.md, 04-events-and-metrics.md |
| `llm/` | gateway, prompts, output schemas, mock replies | 05-models-and-agents.md |
| `agents/` | the AI agents | 05-models-and-agents.md |
| `stacks/` | app templates (catalog + one folder per stack) | 03-configuration.md |
| `standards/` | code rules, agent playbooks, UI skills and patterns | 03-configuration.md |
| `control/` | Control API, the screen's API, the API explorer page | 06-control-api.md |
| `ui/` | the control screen (themes) | ui/README.md |
| `tools/` | running commands, git, test reports, starting apps | 07-build-loop.md |
| `organizers/` + `config/contest.yaml` | the organizers' rules, skills and models, added on top of ours | CONTEST-DAY.md |
| `practice/` | practice codebases, problems, change requests | practice/REHEARSAL.md |
| `runs/<id>/` | everything a run produced | 04-events-and-metrics.md |
| `workspaces/<id>/` | the app being built (a git checkout on branch `factory/<id>`) | 08-existing-repo.md |

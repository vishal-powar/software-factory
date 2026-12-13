# Software Factory

Turns a problem statement into a running, tested, Dockerised app using **free AI models only**,
with a control screen that shows tokens, time, human interventions and loops.

Status: contest-ready (12 Dec 2026). New apps from a template, or features on an **existing codebase** (Python,
Node/TypeScript, React/Vite, Angular, Java, Go, .NET), with change requests mid-run. History: `CHANGELOG.md`.

- Contest day, step by step: [docs/CONTEST-DAY.md](docs/CONTEST-DAY.md)
- How it works inside, file by file: [docs/CODE-WALKTHROUGH.md](docs/CODE-WALKTHROUGH.md)
- Topic pages: [docs/handbook/](docs/handbook/) · practice rehearsals: [practice/REHEARSAL.md](practice/REHEARSAL.md)

## 1. Get it running

**You need:** Python 3.12 or newer, git, Node 22+ with pnpm 10, Docker (for apps with a database), and the GitHub
CLI signed in (`gh auth status`). For the browser check: `pip install playwright` and
`python -m playwright install chromium`.

Windows PowerShell:

```powershell
.\setup.ps1                 # creates .venv and .env, installs everything, runs the doctor
.\.venv\Scripts\Activate.ps1
python factory.py doctor    # every line should be OK
python factory.py models    # one test call to each model in the chains: OK or the error
```

macOS/Linux/WSL: `sh setup.sh`, then the same commands with `/`.

Fill in `.env` (it is never committed, and every secret is masked in the logs):

| Variable | What it is for |
| --- | --- |
| `GROQ_API_KEY`, `OPENROUTER_API_KEY` | the models (free tiers) |
| `GITHUB_TOKEN` (optional) | clone/push a private repo and read its issues; without it the factory uses `gh auth token` |
| `GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL` | the name on the factory's commits |
| `FLOOR_URL`, `FLOOR_TOKEN` (optional) | send live progress to a Factory Floor screen: `http://SERVER:8787` (or the full `/v1/events` URL) and the team token |

Private npm registry tokens go only in your user `~/.npmrc`, never in `.env` or a project.

Check the install without spending tokens:

```powershell
python factory.py run --spec practice\specs\todo.md --mock   # a run with canned model replies
```

## 2. Start a job

**From the control screen** (recommended):

```powershell
python -m uvicorn control.api:app --port 8080   # control screen at http://localhost:8080/ , API page at /docs
```

Open http://localhost:8080 and press **Start run**. Fill in:
- **Repo**: an existing codebase to change (a git URL or a folder), or leave it empty for a new app;
- **Problem**: paste the problem statement (Markdown, text, or upload a typed PDF);
- **Deadline** and **Push** (push the result to the repo when it is done).

**From the command line:**

```powershell
python factory.py run --spec problem.md --repo https://github.com/<owner>/<repo>.git --option minutes=60
```

Each job gets a run id (`r-YYYYMMDD-HHMMSS-xxxx`). Everything it produces is in `runs/<run-id>/`; the code it
works on is in `workspaces/<run-id>/`.

## 3. Follow it through each stage

The factory runs these stages in order (`config/factory.yaml`, `phases`). The control screen shows the current
stage, the task being built, tests, tokens per model, time, and every human intervention.

| Stage | What happens | Look at |
| --- | --- | --- |
| intake | reads the problem; with a repo, clones it, detects its stack and runs its tests as a baseline | `runs/<id>/spec.md` |
| requirements | writes numbered acceptance criteria (AC-1, AC-2, ...) | `runs/<id>/docs/requirements.md` |
| architecture | picks the stack and parts (api, web, database) | `runs/<id>/docs/design.md` |
| scaffold | sets up the workspace, installs dependencies, first commit | `workspaces/<id>/` |
| plan | splits the work into small tasks, each tied to criteria | `runs/<id>/docs/plan.md` |
| build | per task: write tests first, write the code, run the gate (all tests, lint, typecheck, AI review); retry on failure; commit when green | the task list on the screen |
| integration | full test run as if from a fresh clone, starts the app, browser click-through with screenshots | `factory-logs/screenshots/` in the workspace |
| deliver | summary report, metrics, push | `runs/<id>/docs/SUMMARY.md`, `metrics.json` |

In a terminal you can follow the same thing with `python factory.py status` (latest run) or
`python factory.py metrics <run-id>`. Every event is one line in `runs/<id>/events.jsonl`.

**While it runs:**
- **Questions:** when the problem is unclear the factory asks on the control screen. If nobody answers in time
  it writes down its assumption and goes on. Answers count as human interventions.
- **Change requests:** the **Change request** button, `python factory.py change <run-id> --text "..."`, or a file
  dropped in `change-requests/`. Open GitHub issues on the run's repo are picked up the same way (every 90 s);
  the factory comments on the issue when it starts and when it is done.
- **Pause / Stop** on the control screen. A stopped or crashed run continues with
  `python factory.py resume <run-id>`.
- **Factory Floor:** with `FLOOR_URL` set, the factory sends its stages (`pipeline`) at the start, a heartbeat
  every minute (stage, status, what it is doing, tasks done, tests, human interventions, tokens per model), an
  extra message at once when the stage or status changes or a person steps in, and `done` at the end, also after
  a crash or stop.

## 4. Commands

| Command | What it does |
| --- | --- |
| `python factory.py run --spec FILE [--mock] [--override key=value]` | Start a run. FILE: `.md`, `.txt` or a typed `.pdf`. `--mock` = no keys, no network |
| `python factory.py change RUN_ID --text "..." \| --file FILE` | Give a run a change request (FILE may be a `.pdf`) |
| `python factory.py resume RUN_ID` | Continue a stopped or crashed run from its last saved step |
| `python factory.py status [RUN_ID]` | Status report of a run (default: the latest) |
| `python factory.py metrics RUN_ID` | Print tokens, time, interventions, loops, tests |
| `python factory.py doctor` | Check this machine: Python, git, Docker, Node, Aider, keys, disk; the organizers' layer |
| `python factory.py models` | Send one word to every model in the chains: OK or the error |
| `python factory.py quota` | Tokens left today per key and model |
| `python factory.py practice [--mock]` | Unattended practice run with PASS/FAIL checks (`--mock`: 0 tokens) |
| `pytest -q` | Run the factory's own tests |

## 5. Check the factory itself

```powershell
pytest -q                          # the factory's own tests
python factory.py practice --mock  # a full practice job with PASS/FAIL checks, 0 tokens
```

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

## License

MIT, see [LICENSE](LICENSE).

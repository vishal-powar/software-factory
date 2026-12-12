# Contest day: configuring the factory by hand (10:00-14:30)

**Rule of thumb:** our own files stay as they are; everything from the organizers goes into the **organizers'
layer**, which is loaded on top: `config/contest.yaml`, `organizers/skills/*.md`, `organizers/rules.yaml`, and
keys in `.env`. Finish all of it **before 14:30 (the reveal)**: "no touching the code after the reveal".

Start: `git pull`, activate the venv (`.\.venv\Scripts\Activate.ps1`), start Rancher Desktop.

---

## 1. Models (the kickoff at 10:00 says which)

Make the file once: `copy config\contest.example.yaml config\contest.yaml`, then keep only what you need.

| They give | Do |
|---|---|
| **An OpenAI-compatible endpoint** (URL + key; e.g. vLLM, LiteLLM proxy, Together, a company gateway) | `.env`: `EVENT_BASE_URL=https://.../v1` and `EVENT_API_KEY=...`. `config/contest.yaml`: under `models: chains:` put `event:<model-name>` first in `planner`, `coder` and `review` (example file shows it). |
| **Groq keys + model names** | `.env`: `GROQ_API_KEY=...`. `config/contest.yaml`: the chains with `groq:<model-name>` (exact names from their list / console.groq.com). |
| **OpenRouter free models** | `.env`: `OPENROUTER_API_KEY=...`. Chains with `openrouter:<model>:free`. Note: 50 requests a day without credits. |
| **Ollama on a shared machine** | `.env`: `OLLAMA_BASE_URL=http://<host>:11434`. Chains with `ollama:<model>`. |
| **A list of allowed models only** | Keep only allowed ones in the chains (e.g. remove `gpt-oss` if "no GPT" includes it). |
| **Rate limits** (tokens per minute) | `config/contest.yaml` → `models: limits: <provider:model>: {tpm: N}` (used for pacing). |

Which model where: the **biggest** model first in `planner` (requirements, plan, tests, change requests); the best
**coding** model first in `coder` (the builder); a small fast one in `review`. Two or three models per chain.

**Check:** `python factory.py models` (each must say OK), `python factory.py doctor`.

## 2. Code standards / rules

| They give | Do |
|---|---|
| **A document or list of standards** (naming, structure, error handling, ...) | Paste the text into `organizers/skills/all.md` (delete the `<!--` line). Every agent follows it, after our constitution. |
| **Standards for code reviews only** | `organizers/skills/reviewer.md` (+ set `factory: quality: review: ai: advisory` in contest.yaml if they want an AI review). |
| **Checkable rules** ("no console.log", "no `any`", "no hard-coded URLs") | `organizers/rules.yaml`, one entry each (example in the file). `severity: blocker` makes the builder fix it. |
| **A lint config** (.eslintrc, ruff, prettier) | Nothing: it is in their repo, and the gate uses the repo's own lint on the lines we change. |
| **Skills in SKILL.md form** (Claude-style skill files) | Paste the body (not the frontmatter) into `organizers/skills/all.md`, or into `<agent>.md` if it is for one role. Keep it short: it goes with every call. |
| **UI / design rules** | `organizers/skills/frontend.md` (frontend tasks only). |

**Check:** `python factory.py doctor` → section "organizers" lists the active skills, rule count, contest.yaml.

## 3. Reporting protocol

| They give | Do |
|---|---|
| **A status format** (like the slide) | `core/status.py` builds it (code change, allowed before 14:30). Send it to Claude, or edit the line list in `status_text()`. |
| **Fields for the final report** | `core/supervisor.py` → `deliver()` / `_scorecard()`; or add a section by hand to the report afterwards. |
| **Where to submit** (PR, branch, form) | Push = Yes pushes branch `factory/<run>` to your fork; open the PR by hand after 16:30 if asked. |

## 4. Run settings (on the Start form, not in files)

- **Repo:** your fork's URL (`gh repo fork <org>/<repo> --clone=false`, or fork on github.com).
- **Problem:** paste exactly, or **Attach PDF** if it came as a PDF (check the text it puts in the box). **Deadline:** `16:20`. **Push:** Yes. **Time budget:** leave empty (or `110`).
  The deadline is a clock time, so a change request that reopens a finished run still stops by 16:20; a time budget
  would start counting again from the reopen. If both are set, the earlier one wins.
- Budgets/tries for all runs: `config/contest.yaml` → `factory: budgets:` (e.g. `task_attempts: 4`).
- "Ask a person when stuck": `factory: human_help: {mode: on_stuck}` only if interventions are not penalised.

## 4b. A problem WITHOUT a repo (from scratch)

Give the factory a blank starter as the repo (`starters/README.md`): `starters\web-react` (frontend only, the
default), `starters\web-vanilla` (plain HTML/CSS/JS), `starters\web-vue` (Vue), `starters\web-angular` (Angular), `starters\api-node` (Node backend), `starters\fullstack-node` (React + Node), `starters\api-fastapi` (backend
only) or `starters\fullstack` (both). Repo field = the starter's full path, e.g.
`C:\work\AI-SF\software-factory-workspace\starters\web-react`; Push = No. The run then takes the same tested path
as an existing codebase; the starter folder itself is never changed.

## 5. Final checks (14:00, ~10 min)

```powershell
python factory.py doctor        # all OK; organizers section as expected
python factory.py models        # every model in the chains answers
python factory.py quota         # enough left on the keys you will use
python factory.py practice --mock   # all PASS (0 tokens): the factory still works with your config
```

Restart the dashboard after changing files (Ctrl+C, `python -m uvicorn control.api:app --port 8080`, Ctrl+F5).
A running run never picks up changes; the next one does.

## 6. A real practice run with their models (10:30-14:00)

Three practice codebases, each with a problem and a change request (steps in `practice/REHEARSAL.md`):

| Rehearsal | Codebase | What it exercises |
|---|---|---|
| 1 | `practice/repos/shop` (Express + React) | two parts, a change that hides/filters existing UI behaviour |
| 2 | `practice/repos/library` (Python FastAPI) | one part at the repo root, conflict rules, a tightened rule mid-run |
| 3 | `practice/repos/events` (Express + TypeScript) | types and `tsc`, a change that renames a field and reshapes a response |

Pick the one closest to the stack the organizers announce. Send the change request while a task is building.

## 7. Showing the result

- **Run app**, then the **backend API** button: FastAPI apps open their own `/docs`; other backends open the
  factory's API explorer (routes read from the code, each with a Try it box).
- `SUMMARY.md` / the report page: the scorecard, and a GitHub link with every change the factory made.

## 8. Questions for the 10:00 kickoff

Model names/endpoint and limits · does `gpt-oss` count as "GPT" · do config edits after the reveal count ·
reporting format · code standards · how the change request arrives · branch/PR expected for submission.

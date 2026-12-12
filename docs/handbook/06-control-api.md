# 06 · Control API (control/api.py)

Run: `uvicorn control.api:app --port 8080`, interactive docs at `/docs`. Contract: `control/openapi.json`.
Mock mode for building the screen: `CONTROL_MOCK=1` serves `practice/sample-runs/`.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | /health/providers | which providers have keys (never the key) |
| GET | /runs | list runs with status, tokens, time, interventions |
| POST | /runs | `{spec, mode, repo, overrides, start, mock_llm}` → `{run_id}`; starts the run as a separate process |
| GET | /runs/{id} | state + blueprint |
| POST | /runs/{id}/pause, /resume, /stop, /restart, /start | control (all but start count as interventions) |
| GET | /runs/{id}/metrics | all metrics |
| GET | /runs/{id}/events?since=N | live Server-Sent Events stream |
| GET | /runs/{id}/docs/{name} | requirements.md, design.md, plan.md, SUMMARY.md, … |
| GET | /runs/{id}/questions · POST /runs/{id}/answers | questions to a person and answers |

The API starts runs with `python factory.py resume <id>` in a separate process, so the screen and the run
can crash or restart independently.

## The control screen (dashboard) and how to swap it

Open **http://localhost:8080/** for the control screen and **http://localhost:8080/docs** for the API page.
Both are served by the same `uvicorn control.api:app` process.

| Piece | File | Owner |
| --- | --- | --- |
| Screen (HTML, CSS, JS, no build step) | `ui/themes/default/index.html`, `dashboard.js`, `dashboard.css`, `theme.css` (rules: `ui/README.md`) | control-screen teammate |
| Screen's JSON API (`/api/...`) | `control/dashboard_api.py` | core |
| Factory API (`/runs/...`) | `control/api.py` | core |

The screen reads `/api/config`, `/api/state`, `/api/events?since=N`, `/api/metrics`, `/api/task/{id}`, `/api/runs`
every 2 seconds and posts to `/api/start` (`{problem, repo?}`), `/api/stop`, `/api/restart`, `/api/answer` (`{text}`).
`dashboard_api.py` translates our run folder into those shapes (event translation table at the top of the file).

**Swap the screen (a customisation to show the judges):** put another UI in a folder and set, in `config/factory.yaml`:

```yaml
control:
  theme: starter               # a folder in ui/themes/ (rules: ui/README.md)
```

Restart uvicorn. Any screen that talks to `/api/...` or `/runs/...` works; nothing in the factory changes.

**Running state:** the Supervisor writes `runs/<id>/heartbeat` every 5 s; the screen shows "running" while it is
fresh (< 30 s), so a crashed process shows as "interrupted" and Restart resumes it.

## Look and feel
`ui/themes/default/theme.css` holds all colours and sizes (light = ink on light grey, dark = deep navy) and is
loaded after `dashboard.css`. Change the variables at the top of each block to restyle; the "Theme" button
switches light/dark per browser.

## Showing a backend: the API explorer

`/explorer?run=<id>&part=backend` lists the routes read from the backend's code (`core/api_routes.py`: Express with
mount prefixes, FastAPI/Flask, Spring), each with a **Try it** box. Requests go through `POST /api/app/call`, only
to that run's own running part. The control screen's backend button opens it (FastAPI apps open their own `/docs`).

## The side panel

Clicking a task or an event opens a panel in plain words: how the task went in one sentence, each try's model and
test count, the failing tests as sentences with their criterion, the reasons ("Expected 201, got 422"), one row per
changed file with its diff folded. Raw text and JSON stay under "Show raw". Presentation only (`dashboard.js`).

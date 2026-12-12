# Control-screen UIs ("themes")

The factory (Python, `core/`, `agents/`, ...) and its control screen are separate. A control screen is a
**folder of static files** in `ui/themes/<name>/` that talks to the factory **only through its HTTP API**.
Several can live side by side; config picks one.

```
ui/
  README.md            <- this file: the rules
  themes/
    default/           <- the main control screen (index.html, dashboard.js, dashboard.css, theme.css)
    starter/           <- a 60-line example: copy it to start a new theme
```

## Choosing the theme

`config/factory.yaml`:

```yaml
control:
  themes_dir: ui/themes
  theme: default          # served at http://localhost:8080/
```

Preview another one without changing the config: `http://localhost:8080/?theme=starter`.
Or start the server with the environment variable `CONTROL_THEME=starter`.

## Rules for a theme

1. **Plain files, no build step at run time.** `index.html` is required; everything else in the folder is
   served at `/static/<file>` (CSS, JS, images, fonts). If you use a framework with a build, commit the
   built files into the theme folder.
2. **Talk to the factory only through the API below** (`fetch('/api/...')`). Never read run folders,
   `.env` or config files, and never hard-code a run id: omit `run` to get the latest run.
3. **No secrets, no external calls with data.** Fonts or icons from a CDN are fine; sending run data
   anywhere else is not.
4. **Show what the API says, do not compute your own numbers** (tokens, tests, interventions). The judges
   compare the screen with the report: one source of truth.
5. **Actions that change a run** (Start, Stop, Restart, Change request, Answer) must be explicit buttons.
   Stop / Restart / Answer count as **human interventions**; Start options and Change requests do not.
   Say so in the button tooltip. The `default` theme turns **Start run** into **Stop run** while the latest
   run is going (with a confirmation that it is an intervention), and shows **Restart** only when the latest
   run is stopped, crashed or interrupted. `POST /api/start` refuses while a run is going (one run at a time).
6. **Poll gently**: every 2-5 s for `/api/state` and `/api/events?since=<last idx>`.
7. Linking `/docs` (the interactive API page) is recommended, not required: it helps the demo ("swap the UI").
   The page is always served at `http://localhost:<port>/docs`; the `default` theme does not link it.
8. Work in a branch, one theme folder per branch; do not edit `control/*.py` in a UI branch. If a new
   endpoint is needed, ask for it (it goes in `control/dashboard_api.py` with a test).

## API (all JSON unless noted; full schemas at http://localhost:8080/docs and `control/openapi.json`)

`?run=<id>` is optional everywhere; without it the latest run is used.

| Method + path | What it gives / does |
|---|---|
| `GET /api/config` | team name, model chains, budgets, stack catalog (for start-form dropdowns) |
| `GET /api/runs` | all runs, newest first |
| `GET /api/state` | everything for the live view: status, phase, tasks, usage, tests, report, git, problem, status_text |
| `GET /api/events?since=<idx>` | new events since `idx` (timeline / feed) |
| `GET /api/metrics` | charts: gates, timeline, seconds per station, tokens by model and by station |
| `GET /api/task/{id}` | one task: attempts, test output, diff |
| `GET /api/status` | `{run, text}`: the status report in the organizers' format (also `runs/<id>/status.md`) |
| `GET /api/report` | `{run, markdown, print_url}`: the final report (SUMMARY.md) |
| `GET /report?run=<id>` | **HTML page** of the report; `&print=1` opens the print dialog -> "Save as PDF" |
| `GET /api/app` | `{parts:[{part, running, url, docs_url}]}`: is the built app running; `docs_url` = its API docs page, if its stack has one |
| `POST /api/app/start` | start the built app of a finished run locally; returns `{ok, parts:[{part, ok, url, docs_url, reason}]}` ("Run app" button) |
| `GET /api/app/endpoints?run=&part=backend` | `{url, endpoints:[{method, path, file}]}`: routes read from the part's code (API explorer) |
| `POST /api/app/call?run=` | body `{part, method, path, body}`: one request to that run's RUNNING part only; `{ok, status, ms, text}` |
| `GET /explorer?run=&part=backend` | the API explorer page (the backend button opens it when the stack has no docs page) |
| `POST /api/app/stop` | stop it |
| `GET /api/themes` | theme folders and the configured one |
| `GET /api/settings` | `{fields:[{path, label, hint, type, choices, min, max, value, default, changed, agent?}], changed, run_live}` |
| `PUT /api/settings` | body `{changes: {"<path>": value}}`; all-or-nothing; **422** `{detail: {errors: {"<path>": "message"}}}` on any invalid value; returns the fresh GET payload |
| `DELETE /api/settings?path=<path>` | reset one field; without `path`: reset all |
| `POST /api/start` | body `{problem, repo, options}`; options: app_name, backend, frontend, database, auth, minutes, max_attempts, deadline ("16:20"), push ("yes") |
| `POST /api/change` | body `{text}`: change request (organizer input, not an intervention) |
| `POST /api/extract-pdf` | body `{name, data_base64}`: the text of a typed PDF, `{ok, text, pages, chars}` or `{ok: false, error}` ("Attach PDF"; 0 tokens) |
| `POST /api/stop` / `POST /api/restart` | stop / resume the latest run (interventions) |
| `POST /api/answer` | body `{text}`: answer the factory's open question (intervention) |

Buttons asked for (11 Dec): **Run app** -> `POST /api/app/start`, open the returned `url` (for an app with no
`frontend` part: its `docs_url` when there is one).
**Download PDF** -> open `/report?run=<id>&print=1` in a new tab.

## Settings drawer: PARKED (lowest priority, decided 12 Dec)

Not built: on contest day, configuration is edited by hand before the reveal (docs/CONTEST-DAY.md), which is as
fast and carries no risk. The API below is ready and tested, for when the factory is used after the contest.
The spec is kept here.

Settings change `config/factory.yaml` / `config/agents.yaml` values through `config/ui-overrides.yaml` (the YAML
files themselves are never edited). They apply from the **next** run and are recorded as run input, not
interventions. Build it in the theme only:

- Top bar: a settings icon button (aria-label "Settings") next to the theme icon -> a right-side drawer (same
  style as the task drawer) titled "Settings", tabs "Factory" and "Agents" (fields with `agent` go to Agents, one
  collapsible card per agent). Tab title shows the count of changed fields ("Agents · 2 changed").
- Each field: label (linked to its input), value pre-filled, the hint, a dot when `changed`, a "Reset" link on
  changed fields (`DELETE ?path=`). Inputs by `type`: int/float -> number with min/max; bool -> checkbox;
  choice -> select of `choices`; text -> text input.
- Footer: "Reset all" (`DELETE`), "Cancel", "Save" (`PUT` with only edited fields; disabled while sending and when
  nothing is edited). Show 422 `errors` next to their fields in red.
- `run_live`: show "A run is in progress; changes apply from the next run." at the top.
- Closing with unsaved edits (x, Esc, backdrop, Cancel) asks "Discard changes?". Focus moves in, Tab stays inside,
  focus returns to the icon on close.
- After a save, reload `/api/config` (team name etc.).

## Checking a theme

```
python -m uvicorn control.api:app --port 8080
# open http://localhost:8080/?theme=<your-theme>
python -m pytest -q tests/test_dashboard_api.py     # the API contract the default theme relies on
```

## Look (control screen and report only)

The control screen and the report use the factory's own palette: indigo `--brand-1 #4F46E5`, sky `--brand-2
#0EA5E9`, violet `--brand-3 #7C3AED`, rose `--brand-red #E11D48`, greys `#64748B / #E2E8F0 / #f5f5f5`; Inter for
text, JetBrains Mono for code. The mark top-left is the factory's own (three bars). Apps the factory builds keep their
own look (the repo's design, or the plain base styles when they have none).

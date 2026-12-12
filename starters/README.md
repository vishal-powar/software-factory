# Starters: for a problem that comes WITHOUT a repo

The factory builds best on an existing codebase (that is the path every rehearsal tested). For a from-scratch
problem, give it one of these blank starters as the repo; the factory copies it into its workspace, so the
starter itself never changes.

| Starter | For | Contains |
|---|---|---|
| `web-react` | frontend only (a calculator, a form, a dashboard on mock data); the default for any UI | React + Vite + Vitest, 1 test |
| `web-vanilla` | frontend only, when the problem says plain HTML/CSS/JavaScript or "no framework" | Vite + Vitest, `renderApp(root)` in `src/app.js`, 1 test |
| `web-vue` | frontend only, when the problem asks for Vue | Vue 3 + Vite + Vitest + @vue/test-utils, 1 test |
| `web-angular` | frontend only, when the problem asks for Angular | Angular 22 (CLI project, standalone components), Vitest via `ng test`, no Chrome needed; install takes 1-2 min |
| `api-node` | backend only, Node.js (an API) | Express + Jest + Supertest, `/health`, an example resource, `AppError` |
| `fullstack-node` | both, **React + Node** | `backend/` (Express, CORS on, port 3000) + `frontend/` (React, `src/api.js`) |
| `api-fastapi` | backend only (an API) | FastAPI + pytest, `/health`, an example resource |
| `fullstack` | both | `backend/` (FastAPI, CORS on) + `frontend/` (React, `src/api.js`) |

Start form: **Repo** = the starter's full path, e.g. `C:\work\AI-SF\software-factory-workspace\starters\web-react`.
Push = No (a local folder has no GitHub remote; to share, push the run's workspace folder afterwards).

Older Angular repos that still use Karma need Chrome installed (tests run in headless Chrome) and give whole-suite
results only; Angular 21+ projects run Vitest and give per-test results.

# Full-stack starter (FastAPI backend + React frontend)

A blank starting point for an app built from scratch by the Software Factory.

- `backend/`: FastAPI (Python 3.11+), pytest; `GET /health`, an example `items` resource to follow or replace;
  errors as JSON `{code, message}`. Run: `uvicorn app.main:app --port 8000`.
- `frontend/`: React + Vite + Vitest; calls the backend through `src/api.js` (`VITE_API_URL`, default
  `http://localhost:8000`). Run: `npm run dev`.
- Frontend tests never call the real backend: mock `src/api.js` (`vi.mock('../api')`).

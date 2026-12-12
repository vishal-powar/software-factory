# Full-stack starter (Node.js Express backend + React frontend)

- `backend/`: Express + Jest + Supertest; `GET /health`, an example `items` resource to follow or replace; errors
  as JSON `{code, message}`; CORS on. Run: `npm start` (port 3000).
- `frontend/`: React + Vite + Vitest; calls the backend through `src/api.js` (`VITE_API_URL`, default
  `http://localhost:3000`). Run: `npm run dev`.
- Frontend tests never call the real backend: mock `src/api.js` (`vi.mock('../api')`).

# Shop (practice codebase)

A small product catalogue used to rehearse the Software Factory on an **existing codebase**.
No client code or data: everything here is made up.

- `backend/`: Express API (Node 20+), tests with Jest + Supertest. `npm test`, `npm start` (PORT, default 3000).
- `frontend/`: React + Vite, tests with Vitest. `npm test`, `npm run dev`, `npm run build`.

## API

| Method | Path | Notes |
|---|---|---|
| GET | /health | `{status: "ok"}` |
| GET | /products | all products |
| GET | /products/:id | one product, 404 `{code, message}` if missing |
| POST | /products | `{name, price, stock}`; 400 `{code: "validation_error", message}` on bad input |

## Conventions

- Errors are JSON `{code, message}` with the right HTTP status (see `backend/src/errors.js`).
- Data lives in memory (`backend/src/store.js`); routes in `backend/src/routes/`.
- Frontend calls the API through `frontend/src/api.js`; components in `frontend/src/components/`.

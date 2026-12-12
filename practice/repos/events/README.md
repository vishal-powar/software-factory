# Events (practice codebase)

A small events API used to rehearse the Software Factory on an **existing TypeScript codebase**.
No client code or data: everything here is made up.

- Express + TypeScript (Node 20+), tests with Jest (ts-jest) + Supertest.
- `npm install`, then `npm test`, `npm run build`, `npm start` (PORT, default 3000).

## API

| Method | Path | Notes |
|---|---|---|
| GET | /health | `{"status": "ok"}` |
| GET | /events | all events, soonest first; `?city=` filters by city (case-insensitive) |
| GET | /events/:id | one event; 404 `{"code": "not_found", "message"}` if missing |
| POST | /events | `{"title", "city", "date", "capacity"}`; 201 with the event; 400 `{"code": "validation_error", "message"}` on bad input |

An event: `{"id": number, "title": string, "city": string, "date": "YYYY-MM-DD", "capacity": number}`.

## Conventions

- Errors are JSON `{code, message}` with the right HTTP status: throw `AppError` (`src/errors.ts`).
- Types in `src/types.ts`; data in memory in `src/store.ts` (`reset()` restores the seed data).
- Routes in `src/routes/`, one module per resource, mounted in `src/app.ts`.
- Tests in `tests/`, one file per resource; call `store.reset()` in `beforeEach`.

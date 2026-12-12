# Taskboard (practice codebase)

A small project/task tracker used to rehearse the Software Factory on a stack like the contest's: one pnpm workspace,
TypeScript everywhere, PostgreSQL in Docker Compose. Made-up data only.

- `apps/api`: Node 22, Fastify 5, Drizzle ORM (node-postgres), Zod, JWT sign-in. Tests: Vitest 4 against the database.
- `apps/web`: React 19, Vite 7, React Router 7, TanStack Query 5. Tests: Vitest 4 + Testing Library (API mocked).

## Run it

```bash
pnpm install
pnpm db:up                     # PostgreSQL 17 in Docker
cp apps/api/.env.example apps/api/.env
pnpm db:reset                  # create tables + sample data (demo@example.com / demo1234)
pnpm typecheck && pnpm test && pnpm build
pnpm --filter api dev          # http://localhost:3000
pnpm --filter web dev          # http://localhost:5173
```

## API

| Method | Path | Notes |
|---|---|---|
| GET | /health | `{"status":"ok"}` |
| POST | /auth/login | `{email, password}` → `{token}`; 401 `{code:"invalid_credentials"}` |
| GET | /projects | the signed-in user's projects (Bearer token) |
| GET | /projects/:id/tasks | tasks of a project, newest first |
| POST | /projects/:id/tasks | `{title}` → 201 task; 400 `{code:"validation_error"}` |
| PATCH | /tasks/:id | `{done}` → the task |

Errors are `{code, message}` with the right status (`src/errors.ts`). Every route except /health and /auth/login
needs `Authorization: Bearer <token>`.

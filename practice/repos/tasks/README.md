# Tasks (practice codebase)

A small task list: Fastify + Postgres API (`apps/api`) and a React + Vite web app (`apps/web`) in a pnpm
workspace. Used to rehearse the factory on the contest stack: pnpm workspaces, Postgres in Docker, separate
typecheck, Vitest 4 in both apps, Sunset UI on the web side.

## Run it

```sh
cp .env.example .env            # DATABASE_URL for the API and its tests
pnpm install                    # needs the private registry token in ~/.npmrc (Sunset UI)
pnpm db:up                      # postgres:17-alpine on port 5433
pnpm db:reset                   # drop, migrate, load sample data
pnpm dev:api                    # http://localhost:3000/health
pnpm dev:web                    # http://localhost:5173 (calls the API through /api)
```

CI order (also `.github/workflows/ci.yml`): `pnpm install` -> `pnpm db:reset` -> `pnpm typecheck` ->
`pnpm test` -> `pnpm build`.

## API

| Method | Path | Body | Answer |
| --- | --- | --- | --- |
| GET | `/health` | | `{ "status": "ok" }` |
| GET | `/api/tasks` | | `[{ id, title, done, created_at }]`, newest first |
| POST | `/api/tasks` | `{ "title": "..." }` (1-120 chars) | 201 + the task, 400 when the title is missing or too long |
| PATCH | `/api/tasks/:id` | `{ "done": true }` | the task, 404 when it does not exist |

## Tests

- `apps/api/tests/routes.test.ts`: the routes against an in-memory store (no database).
- `apps/api/tests/db.test.ts`: the Postgres store; runs when `DATABASE_URL` is set, skipped otherwise.
- `apps/web/src/App.test.tsx`: the page with a mocked `fetch`.

## UI

New screens use Sunset UI components (the `sunset-ui` package listed in `apps/web/package.json`); its agent
guide is `agents/llms.txt` inside that package in `node_modules`. Do not restyle Sunset components.

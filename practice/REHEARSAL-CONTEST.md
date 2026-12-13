# Contest-shaped rehearsal (Taskboard)

> Older rehearsal (Express shop codebase + change request): `REHEARSAL.md`.

`practice/repos/taskboard` is a small codebase on the contest's stack: a pnpm 10 workspace with `apps/api`
(Node 22, Fastify 5, Drizzle, Zod, JWT sign-in, PostgreSQL 17 in Docker Compose, Vitest 4 against the database)
and `apps/web` (React 19, Vite 7, React Router 7, TanStack Query 5, Vitest 4 + Testing Library).
Sunset UI is left out because it comes from a private registry; on the day the factory gives the agents its
`agents/llms.txt` automatically.

## 1. Make it a GitHub repo of its own (5 min)

The factory pushes to `main`, so use a throwaway repo, never the factory repo.

```powershell
cd C:\work
Copy-Item -Recurse sf-clean\practice\repos\taskboard taskboard-practice
cd taskboard-practice
git init -b main; git add .; git commit -m "Taskboard starting point"
gh repo create taskboard-practice --private --source . --push
```

Check it runs before the factory touches it (Docker Desktop must be running):

```powershell
pnpm install
pnpm db:up
Copy-Item apps\api\.env.example apps\api\.env
pnpm db:reset
pnpm typecheck; pnpm test; pnpm build      # API 8 tests, web 2 tests, all green
```

## 2. Configure the factory as on the day

In `config/contest.yaml`: `factory.delivery.target_branch: main`, free/open-weight models only, a different
first model in the review chain. `GITHUB_TOKEN` in `.env`. (Factory Floor reporting was removed after the contest.)

## 3. Run

```powershell
cd C:\work\sf-clean
.\.venv\Scripts\Activate.ps1
python factory.py quota
python -m uvicorn control.api:app --port 8080
```

- Open http://localhost:8080 -> **Start run**. Start a run in existing-repo mode with repo `https://github.com/<you>/taskboard-practice` and the problem from
  `practice/repos/taskboard/PROBLEM.md`.
- 15–20 minutes in, open the issue from `ISSUE.md` on the practice repo.
- Hands off. Note every time you have to step in (that is the "human interventions" number).

## 4. What to check afterwards

- `main` on the practice repo has the factory's commits, one per green task, with "Software Factory" as author.
- `pnpm db:reset; pnpm typecheck; pnpm test; pnpm build` on a fresh clone is green, and the 10 original tests
  still pass (a broken pre-existing test costs 10 points on the day).
- `FACTORY.md`, `factory-logs/` and the README section are on `main`.
- FACTORY.md names the unclear points from PROBLEM.md and what was decided.
- The issue got a comment and its story shows up as a change in the run.
- Send me the run id.

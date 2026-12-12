# Rehearsal: existing codebase + change request (as on contest day)

Practice codebase: `practice/repos/shop/` (Express + Jest API, React + Vite + Vitest UI, 6 passing tests,
no client code). Problem: `practice/specs/shop-feature.md`. Change request: `practice/changes/shop-cr1.md`.

## 1. Publish the practice repo as your own (once, ~2 min)

```powershell
cd C:\work\AI-SF
xcopy software-factory-workspace\practice\repos\shop factory-practice-shop\ /E /I /Q
cd factory-practice-shop
git init -b main
git add -A
git commit -m "chore: practice shop codebase"
gh repo create factory-practice-shop --private --source . --push
```

Saturday works the same way, except you `gh repo fork <org>/<repo> --clone=false` instead.

## 2. Start (T+0), hands off

```powershell
cd C:\work\AI-SF\software-factory-workspace
.\.venv\Scripts\Activate.ps1
python factory.py quota
python -m uvicorn control.api:app --port 8080
```

Open http://localhost:8080 -> **Start run**:
- Repo: `https://github.com/<you>/factory-practice-shop.git`
- Problem: paste `practice/specs/shop-feature.md`
- Deadline: now + 60 min · Push: Yes

Start the screen recording (Win+Alt+R). Touch nothing from here on.

## 3. Change request (T+20 min)

Control screen -> **Change request** -> paste `practice/changes/shop-cr1.md`
(or copy the file into `change-requests\`).

## 4. Watch

Status panel; in another PowerShell `python factory.py status`. Expect: repo detected (backend + frontend),
baseline 4 + 2 tests, ~3-5 tasks, the change edits a waiting task or is built next.

## 5. Check at the end

- `runs\<id>\docs\SUMMARY.md`: scorecard, change table, branch pushed
- http://localhost:8080/report?run=<id>&print=1 -> Save as PDF
- the running app (URLs in the scorecard): search box, badges, "Show out of stock"
- GitHub: branch `factory/<run-id>` on your repo
- `docs/review.md`, `docs/changes.md`

Send the run id: we read the logs and fix what went wrong.


---

# Rehearsal 2: a different stack, problem and change request

Practice codebase: `practice/repos/library/` (Python FastAPI + pytest, API only, 6 passing tests, no client code).
Problem: `practice/specs/library-loans.md`. Change request: `practice/changes/library-cr1.md` (a new business rule
and a new response field, instead of a filter). It checks what the shop rehearsal does not: a Python backend, a
single-part app at the repo root, new resources with conflict errors, and a change that tightens a rule the
first tasks just built (their own tests may need updating).

## 1. Publish it as your own repo (once)

```powershell
cd C:\work\AI-SF
xcopy software-factory-workspace\practice\repos\library factory-practice-library\ /E /I /Q
cd factory-practice-library
git init -b main
git add -A
git commit -m "chore: practice library codebase"
gh repo create factory-practice-library --private --source . --push
```

## 2. Start, hands off

Start form: Repo `https://github.com/<you>/factory-practice-library.git` · Problem: paste
`practice/specs/library-loans.md` · Deadline: now + 45 min · Push: Yes.

## 3. Change request MID-RUN

Send `practice/changes/library-cr1.md` from the control screen while task 2 is building (not after the run ends).

## 4. What to check

- All tasks done; the change task(s) done; 0 interventions.
- Backend button: the API explorer (or FastAPI's `/docs`) shows `/loans` routes; try borrowing a 4th book for one
  member and see the 409.
- Report: criteria covered, held-back tests, the Change requests table, the code link.


---

# Rehearsal 3: TypeScript, and a change request that breaks an existing response

Practice codebase: `practice/repos/events/` (Express + TypeScript, Jest with ts-jest + Supertest, 5 passing tests,
no client code). Problem: `practice/specs/events-registrations.md`. Change request: `practice/changes/events-cr1.md`.
What it checks that the others do not: TypeScript types and `tsc` build, a capacity rule on a new resource, and a
change request that RENAMES a field and CHANGES the shape of an existing response (the app's own test "lists all
events" must be updated, not just new code added).

## 1. Publish it as your own repo (once)

```powershell
cd C:\work\AI-SF
robocopy software-factory-workspace\practice\repos\events factory-practice-events /E /XD node_modules
cd factory-practice-events
git init -b main
git add -A
git commit -m "chore: practice events codebase"
```
Then create an empty private repo `factory-practice-events` on github.com (no README) and:
```powershell
git remote add origin https://github.com/<you>/factory-practice-events.git
git push -u origin main
```

## 2. Start, hands off

Start form: Repo `https://github.com/<you>/factory-practice-events.git` · Problem: paste
`practice/specs/events-registrations.md` · Deadline: now + 45 min · Push: Yes.

## 3. Change request MID-RUN

Send `practice/changes/events-cr1.md` as soon as task 1 is DONE (the plan may have only 1-2 tasks).

## 4. What to check

- All tasks done, change task(s) done, 0 interventions.
- The app's own test "lists all events, soonest first" was UPDATED to the page shape (not deleted), and passes.
- Backend button: the API explorer lists `/events/:id/registrations`; try `GET /events?page=1&pageSize=2`.

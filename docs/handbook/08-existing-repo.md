# 08 · Existing-repo mode (contest day)

Contest day: *"every factory gets the same codebase and problem. Fork the repo, start your factory, hands off."*
So the factory changes **a codebase it did not generate**. Start it with a folder or a git URL:

```
python factory.py run --spec problem.md --repo C:\work\their-repo
python factory.py run --spec problem.md --repo https://github.com/<you>/<fork>.git --option push=yes
```

On the dashboard: paste the problem and put the folder or URL in **Repo**.

## What happens (code: `core/repo.py`)

| Phase | New app (templates) | Existing repo |
|---|---|---|
| intake | save the problem | **clone** into `workspaces/<run>/` on branch `factory/<run>` (original untouched); **detect** parts and commands; write `docs/repo.md` |
| requirements | model | model, with a short repo context (README start, file list, parts) |
| architecture | model picks stacks | **no model call**: the codebase already decided |
| scaffold | copy template, install, baseline | install each part, **baseline** run (see fairness rules) |
| plan | model | model, told to change the real files it was shown |
| build / integration / deliver | same | same gate; Aider gets a bigger repo map (2048 tokens); optional push |

## Detection (no model, no tokens)

A *part* is a folder with a manifest (`package.json`, `pyproject.toml`, `requirements.txt`, `pom.xml`,
`build.gradle`, `go.mod`, `*.csproj`), up to 3 parts, skipping `docs/`, `examples/` and dependency folders.
A root `package.json` that only wraps sub-projects is not a part. Node projects with React/Vue/Angular/Svelte/
Vite and no server framework are the **frontend**.

| Ecosystem | Tests (per-test results) | Lint (changed files only) | Run locally |
|---|---|---|---|
| Python | pytest → JUnit (Django without pytest: whole-suite) | ruff: their config, else only real errors | uvicorn / flask / manage.py, found by reading the code |
| Node | jest (+ jest-junit, not saved) or vitest → JUnit; other `npm test`: whole-suite | eslint if they use it | next dev / vite / `npm start` with `PORT` |
| Angular | `ng test --watch=false` (Karma: `--browsers=ChromeHeadless`; Angular 21+: Vitest builder), single files via `--include`; whole-suite results, criteria counted from test names in the files | eslint if they use it | `ng serve` (waits up to 150 s) |
| Java | Maven / Gradle → Surefire XML | - | spring-boot:run / bootRun |
| Go, .NET, Makefile | whole-suite (exit code) | go vet | go run / dotnet run |

New tests go **next to the project's own tests**, named after the task (`tests/test_task_3.py`,
`src/task_3.test.ts`, Java: named after the class). The example test given to the test writer is a real
test from the repo of about 1.5 KB.

## Their UI component library

If a frontend depends on a component library that ships docs for coding agents in its package (`llms.txt`,
`AGENTS.md`, or `agents/components/*.md`), the builder gets a short card ("build screens from this library's
components, follow its rules, no other UI kit") and, per task, the library's guide plus up to 4 component docs the
task mentions (and its layout ones) as read-only files (`core/ui_libs.py`). No library is named in the factory;
private libraries work the same way when this machine can install them. Files over 8 KB are skipped.

## Fairness rules for someone else's code

1. Lint runs only on files the factory changed (`{changed_py}`, `{changed_js}`), so old lint errors never fail us.
2. A check that already fails **before** any change (e.g. their build) is switched off for this run and logged
   as an assumption.
3. Tests that already fail at the start are recorded; they never block a task. The scorecard says
   "10/11 (1 already failing before the factory)".
4. If their test suite cannot run at all on this machine, tests are switched off for that part and the gate
   relies on build and lint (logged loudly).
5. If installing a part fails, that part's tasks are skipped; the rest of the run continues.

## What the agents see of the codebase

- **Test writer:** the project's own tests for the task's files, the factory's tests of earlier tasks on the same
  files, the CURRENT code of the task's files, and the project's pattern files (error helper, a sibling module,
  seed data), within a fixed size. So new tests use the real routes, field names, error format and data.
- **Builder:** the task's files (editable) plus up to 4 small READ-ONLY pattern files: an existing sibling of each
  new file and the local modules the task's files import (`core/repo.py: reference_files()`, 8 KB in total).

## Stack details that matter

- Test ids are always `file::test name` with forward slashes: Jest on Windows (backslashes) and JUnit class names
  (`com.shop.FooTest`, mapped to `src/test/java/com/shop/FooTest.java`) are normalised (`tools/junit.py`).
- Jest keeps the project's own `--config` and ESM flags; pnpm/yarn projects are never touched by `npm install`
  (the report plugin lives in the factory's `.tools/`).
- jest-dom matchers (`toBeChecked`, ...) in new tests are rewritten into plain assertions when the project does not
  have `@testing-library/jest-dom` (`core/guards.py: plain_matchers()`).
- Criteria coverage counts any form of the id in a test name: `test_ac_7_...`, `AC-7 ...`, `testAc7...`.

## Delivery

All work is on `factory/<run>`. `push=yes` pushes it to `origin`: your fork for a URL, or your own folder
for a local path. Off by default: pushing is your call.

## Tested on

11 Dec: FastAPI (with an already-failing legacy test, full mock run), Express + Jest and Vite + React + Vitest in
one monorepo, Go (install, build, vet, test, start), Spring Boot (detection and test naming only).
12 Dec, real models: the three practice codebases (shop: Express + React; library: FastAPI; events: Express +
TypeScript), each with a change request. No-model stack check (detect, install, tests, test ids, start, routes)
on Express/Jest, React/Vitest, FastAPI/pytest, TypeScript/Jest with npm and pnpm.

## Change requests

See [09-change-requests.md](09-change-requests.md).

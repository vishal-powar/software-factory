# Changelog

Newest first. Every change to the factory is recorded here and in the team doc's Changelog tab.
Each part has a handbook page in docs/handbook/.








































## 0.25.1 - judgement: an unclear spec is asked or decided on purpose, and written down

- The Requirements Analyst lists genuinely ambiguous points in `open_questions` (at most 3), each with the default it
  will build. `questions.mode: decide` (default) takes the default on purpose; `ask` shows the question on the
  control screen and waits `wait_seconds` (an answer counts as one intervention; no answer = the default). Every
  point becomes an assumption ("Unclear: ... -> ... (decided on purpose / answered by a person)") in
  requirements.md and FACTORY.md, plus a `decision` event; a person's answer also becomes a criterion.

## 0.25.0 - contest rules: push to main, the stack, a second check, the trail

- **Delivery to main** (`delivery.target_branch: main` or start option `branch=main`): the factory works on main
  itself and pushes after every green task and at the end; a rejected push is fetched, rebased and retried. Private
  repos: `GITHUB_TOKEN` in `.env` is sent as an HTTP header for github.com, never written into a URL or a log.
  The factory commits with its own git name (`GIT_AUTHOR_NAME` / `GIT_AUTHOR_EMAIL`, default "Software Factory").
- **Stack**: pnpm workspaces (`apps/api`, `apps/web`; lockfile looked up at the root); a `typecheck` script runs
  before the build; Vitest 4 results read per test (checked on Fastify 5 + React 19 + Vite 7 + Vitest 4 with pnpm 10).
  **Database** (`core/database.py`): `.env` from `.env.example`, `docker compose up -d`, wait for the database, the
  repo's own migrate/seed scripts before the baseline; reset before the final check.
- **Sunset UI**: the package's `agents/llms.txt` goes to every frontend task as a read-only file.
- **Second check**: the AI reviewer (review chain, a different model from the builder's) is now `blocking` for
  blocker findings, before every commit and so every push. **Fresh-clone check** at the end (`core/fresh_check.py`):
  clone the final commit into an empty folder, install, reset the database, build, test; reported in FACTORY.md.
- **Trail** (`core/trail.py`): every prompt and reply saved (runs/<id>/prompts/, masked); `factory-logs/` (events,
  prompts, documents, metrics) and a generated `FACTORY.md` (how it works, how it tested itself, decisions and why,
  where it got stuck and what a person did, models and cost) plus a README section, committed before every push.
- Add-on hook: `core/floor_reporter.py` and `core/issues.py` are started with the run if present (built separately).

## 0.25.0 - PDF input for problem statements and change requests
- A typed PDF is accepted wherever instructions come in: `run --spec problem.pdf`, `change <id> --file cr.pdf`, a
  `.pdf` dropped in `change-requests/`, and an **Attach PDF** button in the Start and Change request windows (its text
  fills the box, to check and edit before Start / Send). New `core/pdf_input.py` (pypdf, read locally: 0 tokens,
  counted as organizer input, never an intervention). Everything after `spec.md` / `cr-N.md` is unchanged.
- The original PDF is kept: `runs/<id>/input/<name>.pdf`, `runs/<id>/changes/cr-N.pdf` (command line, drop folder).
- Refused with a clear message: scanned PDFs (no text), password-protected, damaged, over 10 MB or 50 pages. A
  dropped PDF that cannot be read is renamed `*.failed`, shown as a notice, and the run goes on.
- `POST /api/extract-pdf` (body `{name, data_base64}`), `pypdf` in `requirements.txt`, doctor checks it.
  `control/openapi.json` re-exported (it also lacked `/api/app/endpoints`, `/api/app/call`, `/api/settings`).
  Tests: `tests/test_pdf_input.py`.

## 0.24.1 - Sunset UI support back (the problem statement uses it)

- Restored from 0.11.0, without any company name in the factory: a project is detected as Sunset UI when
  `package.json` depends on a package named `…/sunset-ui` (any npm scope). The builder gets the Sunset rules card
  with the real package name, and per task up to 4 component docs from the installed package; the plain base styles
  are never added; rule `SF-UI-01` checks it in review. `standards/skills/sunset-ui.md` rewritten with `<pkg>`.

## 0.24.0 - no company branding

- The factory carries no company name, logo, colours or company-only services. The control screen, report and API
  explorer use the factory's own mark (three bars) and palette (indigo, sky, violet); fonts Inter + JetBrains Mono.
- Removed the company design-library support (rules card, component docs, detection) and the company SSO notes and
  preset. The sign-in option for the company SSO is now `oidc` (single sign-on), still only a choice recorded in the blueprint.
- Rule ids `COD-*` are now `SF-*`; the two company rules (design library, SSO) are gone.
- Templates and starters: "standard error format"; git author "Software Factory".

## 0.23.5 - Node starters (the announced stack is React + Node)

- `starters/api-node` (Express + Jest + Supertest) and `starters/fullstack-node` (Express backend + React frontend,
  `src/api.js` pointing at port 3000). Checked with the no-model stack check: install, tests, test ids, lint, build,
  start + health on both parts. No factory code changed.

## 0.23.4 - starters for problems without a repo

- `starters/web-react` (React + Vite + Vitest), `starters/web-vanilla` (plain JS + Vite + Vitest),
  `starters/web-vue` (Vue 3 + Vite + Vitest), `starters/web-angular` (Angular 22, Vitest via `ng test`), `starters/api-fastapi` (FastAPI + pytest), `starters/fullstack`
  (both, CORS on, `src/api.js`). Give one as the Repo for a from-scratch problem: the run takes the tested
  existing-codebase path. Checked with the no-model stack check: install, tests, test ids, build, start + health.
  Factory change: Angular projects that run Vitest (Angular 21+) now give per-test results through `ng test`'s JUnit
  report (test doctor, coverage and failing-test source work); Karma projects are unchanged.

## 0.23.3 - sign-in preset (removed in 0.24.0)

- `organizers/presets/`: a company SSO flow (PKCE), routes, env names and rules (behind
  `AUTH_PROVIDER`, mock in tests, secrets only from env), ready to copy into `organizers/skills/all.md` when the
  problem asks for login. Inactive by default; no factory code changed.

## 0.23.2 - docs refresh

- README: current status, all commands (`models`, `quota`, `practice`), every folder.
- Handbook: the organizers' layer, ask-a-person and Deadline vs time budget (03); the API explorer and the readable
  side panel (06); what the agents see of a codebase and the stack details (08); the newer guards (11).
- CODE-WALKTHROUGH: section 19, where each contest-eve addition lives in the code.

## 0.23.1 - control screen: readable side panel (presentation only)

- Task panel: one sentence on how the task went ("Done on try 1 · 17 of 17 tests pass · commit fa79737"; "Partly
  done after 3 tries: ..."); each try shows its model and test count; the feedback sent to the next try is shown as
  failing tests in words with their criterion (AC-11 "hides out-of-stock products by default"), the reasons as
  "Expected 201, got 422" / the error name, and the failing test's code folded.
- Changes: one row per changed file (new / test / +added −removed), each file's diff folded.
- Events: the formatted event list instead of JSON lines. Raw text and JSON stay under "Show raw".
- No API or factory change.
## 0.23.0 - stack audit without runs: a no-model smoke over four stacks

Checked the factory's own path (detect, install, baseline tests, new test file, test ids, failing-test source,
reference files, start + health, routes) on Express/Jest, React/Vitest, FastAPI/pytest, TypeScript/Jest (npm and
pnpm), with no model calls. Fixed what that and a code review found:

- **Java/Kotlin test ids** are JUnit class names ("com.shop.Task1Test::..."); they are now mapped to the test file
  ("src/test/java/com/shop/Task1Test.java::..."), so failing-test source, the test doctor and change-request test
  updates work for Maven/Gradle projects too.
- **Jest flags from the project's own test script** are kept: `--config <file>`, and ESM support
  (`--experimental-vm-modules`, or `"type": "module"`). Before, such projects' tests could not even load.
- **pnpm / yarn projects** are no longer touched by `npm install` (it rewrites their node_modules): the Jest report
  plugin goes to the factory's `.tools/` folder; pnpm/yarn run through npx when not installed.
- **The test writer also sees the project's pattern files** (error helper, a sibling module, seed data), within its
  existing size cap.

## 0.22.4 - library run f00a: the change task's tests did not know the API task 1 had built

- **The test writer now sees the current code** of the task's files and the factory's own tests of earlier tasks that
  touched the same files (or that a change request lets this task update). The change task's tests had invented
  `{"member_id": 1}` (task 1 built `{"member": "..."}`) and made three loans of a book with 2 copies, so they could
  never pass; the builder then broke the API trying to satisfy them.
- **Smaller builder requests**: gpt-oss gets 3,000 output tokens (4,000 made requests "too large" for Groq's 8K tokens a
  minute), and the read-only pattern files are capped at 8 KB in total.

## 0.22.3 - stack audit: Windows Jest ids, camelCase criterion names

- **Jest on Windows**: jest-junit writes the test file with backslashes ("tests\\products.test.js"); the parser then
  took it for a pytest module and made "tests\\products/test/js.py". Ids now always use forward slashes, and only
  pytest-style module names are converted. Before, a change request could never update an Express test on Windows
  (the allowed file never matched), and the failing test's source never reached the builder.
- **camelCase test names** (JUnit "testAc4UpdatesStock", Go "TestAC7...") now count for criteria coverage.

## 0.22.2 - rehearsal 2 (library, e96e): the builder reads the project's patterns

- The builder only saw the task's files. A new `app/routes/loans.py` used FastAPI's HTTPException (errors nested
  under "detail") instead of the project's AppError (top-level `{code, message}`), which lived in a file it never
  saw: 6 tests failed on every try. In an existing codebase the builder now also READS (never edits) up to 4 small
  files that show the project's patterns: an existing sibling of each new file, and the local modules the task's
  files import (one level). Counted in the token estimate; logged as a notice.

## 0.22.1 - rehearsal 2aa1 change request: both change tasks stuck

- **Test paths from the change request** were written from the repo root ("backend/tests/products.test.js") while
  the build loop works inside the part folder, so the files the builder was allowed to update matched nothing: its
  updates were undone and the old tests failed every try. Paths are now made part-relative.
- **The retry message contradicted the task**: "Fix the code (never the tests)" even when a change request allowed
  updating tests that check the old behaviour. It now says which tests may change, and a regression in an updatable
  file is marked as such.
- **"The API should also support X" changed a default**: the Change Analyst turned "also support listing only
  in-stock products" into "GET /products returns only in-stock products", breaking the existing test "lists all
  products". The prompt now says: "also support" = a new optional parameter; existing requests keep their responses.

## 0.22.0 - rehearsal 2aa1: honest criteria coverage; API explorer for every backend

- **Criteria coverage** counted only tests named `test_ac_<n>_...`. Vitest tests named "ProductList AC-7 badge
  display > ..." were not counted, so a run with every test green showed 6/10 criteria. Any form of the id now counts
  (test_ac_7, AC-7, ac7, AC 7; never AC-70 for AC-7). Criteria that only say "existing ... keeps working" are covered
  by the part's old test suite when it is all green.
- **API explorer** (`/explorer`, opened by the control screen's backend button): the backend's routes read from its
  code (Express with mount prefixes, FastAPI/Flask, Spring; `core/api_routes.py`) with a Try it box per route.
  Requests go only to the run's own running backend (`POST /api/app/call`). Stacks with their own docs page
  (FastAPI `/docs`) still open that page.

## 0.21.2 - final polish before the contest

- Hidden (held-back) tests may check only behaviour a criterion states (run 136d: a hidden test invented
  "an invalid inStock value returns everything", and the correct backend scored 2/4 hidden tests).
- Tasks added by a change request are named after the change ("Change 1: Hide out-of-stock products ..."), not after
  the old task.
- After a push, SUMMARY.md shows a GitHub link with every change the factory made ("See the code changes").

## 0.21.1 - rehearsal 136d (change request): two fixes

- **Guard "plain matchers"**: the test writer used jest-dom matchers (`toBeChecked`) in a project without
  @testing-library/jest-dom ("Invalid Chai property"), so a correct build failed 3 times. jest-dom matchers are now
  rewritten into plain assertions when the library is missing (0 tokens), and the test writer is told not to use them.
- **Empty builder answers**: gpt-oss through Aider spent its 2,000 output tokens on reasoning and answered nothing
  ("hit a token limit", 0 output), which used up 2 of 3 tries. An empty answer now moves to the next model within
  the same try, and gpt-oss gets reasoning effort low and room for 4,000 output tokens.

## 0.21.0 - contest-ready: the organizers' layer and the morning guide

- **The organizers' layer**, loaded ON TOP of ours (our rules, skills and config keep running unchanged):
  `config/contest.yaml` (merged over factory, agents AND models.yaml: endpoints, chains, limits, budgets),
  `organizers/rules.yaml` (added to standards/rules.yaml; the same id replaces ours),
  `organizers/skills/all.md` / `<agent>.md` (added after our constitution and playbook; the constitution's rule 1
  still wins on a conflict) and `organizers/skills/frontend.md` (frontend tasks). Templates starting with `<!--`
  are ignored. `organizers/README.md`, `config/contest.example.yaml`.
- **`docs/CONTEST-DAY.md`**: how to add models (OpenAI-compatible endpoint, Groq, OpenRouter, Ollama, allowed
  lists, limits), code standards (text, checkable rules, lint configs, SKILL.md files, UI rules), the reporting
  protocol, run settings, final checks, kickoff questions.
- `doctor` shows which organizers' skills, rules and contest.yaml are active.
- Settings drawer **parked** (lowest priority); the API stays.
- Includes the test doctor (0.19.0) and opt-in ask-a-person (0.20.0).

## 0.20.0 - opt-in "ask a person when stuck"

- **`human_help.mode: on_stuck`** (config or Settings; default **off**, fully hands-off): before a task ends
  partial or stuck, the factory asks on the control screen for a one-line hint (the existing question banner) and
  waits `wait_seconds` (180). An answer goes to the builder for one more attempt and **counts as one human
  intervention**; no answer -> it carries on alone (logged as an assumption). At most once per task and
  `max_per_run` (2) per run.

## 0.19.0 - test doctor (fifth rehearsal r-20261211-183405-136d)

Task 2 was partial although both models implemented the search correctly: the TEST was wrong. Criterion "name
contains the term"; the test typed "pen" and expected "Pencil" to be hidden, but "Pencil" contains "pen".

- **Guard "test doctor"**: when only the task's NEW tests keep failing (no regressions, lint and build fine) on
  a repeated error or the last attempt, one small call (agent `test_doctor`, ~3K tokens) reads the failing test
  against its criterion literally. If the test is wrong it writes the corrected test file (committed on its own,
  so later attempts keep it), the gate runs again at once, and the task can finish as done. If the test is right,
  that is logged and the retries go on. Playbook `standards/skills/agents/test_doctor.md`.

## 0.18.0 - Time budget = the run's budget; Settings API (spec by Virendra)

Part A, the Start popup's Time budget:
- **It replaces `budgets.run_minutes` for that run**, higher or lower (10-240, clamped); the factory really stops
  at it. The AI's blueprint may still only lower the minutes. (`core/blueprint.py: user_minutes`)
- **Active time card**: "time / budget" with a bar only when the run has a Time budget (`/api/state`
  `budget_minutes`); otherwise only the time. Form field: max 240, placeholder "10-240 · empty = factory default".

Part B, Settings (backend; the drawer UI is specified in `ui/README.md` for the theme):
- **`config/ui-overrides.yaml`** (git-ignored) is deep-merged on top of factory.yaml and agents.yaml by
  `config()`; the base files are never edited. models.yaml and prompts are not editable.
- **`core/ui_settings.py`**: whitelist of 43 fields (budgets, quality, defaults, team name; per agent: model
  chain, temperature, retries; builder: repo maps, output cap, edit format) with types and ranges.
- **`GET/PUT/DELETE /api/settings`**: server-side validation, all-or-nothing saves, a value equal to the file's
  removes the override, atomic write with Windows retry, config cache cleared.
- **Recorded as input**: a new run logs one `run_option` "settings.<path>" per active override (counted as start
  options, never interventions) and writes `runs/<id>/settings_used.yaml`.
- Fixed: a blueprint without its own budgets used built-in defaults (3 tries, 75 min) instead of the factory's
  settings, so "Tries per task 5" would have stayed 3.

## 0.17.0 - fourth rehearsal (r-20261211-175935-f340): right part, real feedback, models with room

Two of three tasks ended partial. Root causes, and the fixes:

- **A criterion in the wrong part:** the change request's "GET /products?inStock=true" was given to the frontend
  task; its test can never pass there. New guard *criteria in the right part* (after planning and after every
  change request): an API-only criterion in a frontend task (or a UI-only one in a backend task) moves to a waiting
  task of the right part, or to a new one (API tasks before the UI that needs them).
- **Feedback too thin to fix anything:** the builder only saw "expected <td> to be null". Failing tests' SOURCE is
  now included in the retry feedback ("what the failing tests do"), up to ~2.2K characters.
- **Rate limits at 60K tokens:** Groq's free tier is 8K tokens PER MINUTE per model, and one builder call is 6-8K.
  The factory now picks the model that has room this minute instead of waiting (builder and every agent),
  and builder calls are smaller (repo map 768 tokens, output cap 2000).
- **Browser pages opened during the run:** Aider opened the Groq billing and Aider docs pages on a 429. Aider now
  runs with a no-op browser.
- Fixed: a deadline just after midnight (e.g. 00:20 when starting at 23:50) was ignored.

## 0.16.0 - UI base styles for bare frontends (0 tokens)

The rehearsal app's screen was plain black-and-white text: the practice repo has no CSS, and the factory rightly
keeps an app's own look. For apps that have NO look of their own:

- **`standards/ui-base/factory-base.css`**: a neutral stylesheet (~5 KB, no external files) that styles plain HTML
  (tables, forms, inputs, buttons, headings, alerts) and offers a few classes: `badge` (+ success/warning/danger/
  info), `card`, `toolbar`, `empty-state`.
- **`core/ui_polish.py`**: at scaffold time, a frontend with no UI library (Tailwind, MUI, Bootstrap,
  Angular Material, ...) and under 1.5 KB of CSS gets the file, imported once in its entry file (React/Vue
  `src/main.*` or `src/index.*`, Angular `src/styles.css`). Own commit; **removed again if any test or the
  build breaks**. Logged as a guard ("UI base styles").
- The builder's rules card then tells it to use semantic HTML and those classes. 0 tokens.
- `quality.ui_base_styles: auto | off` (config) and start option `ui_base_styles`.

## 0.15.2 - third rehearsal (r-20261211-170719-aa37)

The change request arrived mid-run and was handled the cheap way (waiting task 2 edited, old badge criterion
replaced). Two problems:

- **Backend tests switched off at the start** ("0/0 tests"): Windows' cmd reads `npm ci || npm install && npm
  install jest-junit` as `npm ci || (npm install && ...)`, so after a successful `npm ci` the Jest report plugin
  was missing and the suite looked broken. The chain is bracketed now. Safety net: a suite that passes but leaves
  no per-test report is judged by its exit code instead of being switched off.
- **Task 2 partial: its test imported `@testing-library/user-event`, which the project does not have** (the test
  file could not load; 3 attempts went to code that was fine). Node tests are now run once right after they are
  written: a file that cannot load (missing import, syntax error) goes back to the test writer; and the rules card
  lists the test libraries the project has ("import only these").

## 0.15.1 - findings of the independent review (third-person readiness check, 11 Dec)

- **AI review was never off:** a bare `off` in YAML is `false`, so the reviewer kept running (~4K tokens a task).
  Now `ai: "off"`, and false/none/"off" all mean off.
- **A crash no longer ends with nothing:** one task that crashes becomes "stuck" and the run goes on; a crash
  elsewhere still runs integration and delivery (report + push) as salvage.
- **Planner output cannot crash the run:** our own task ids (a model's "T1" broke it), nulls cleaned.
- **Change requests:** a failed analysis (e.g. every model rate-limited) is retried at the next checkpoint; after
  3 failures the change is built as one plain task.
- **Lint in existing repos counts only errors on lines the task added**; a lint setup that is broken (no file:line
  in its output) is reported, not blocking. Before, a strict or broken lint failed every attempt.
- **Repos without tests keep their test runner** (pytest "no tests ran", jest "No tests found", ...): the
  factory's tests become the first ones. Before, testing was switched off.
- **App start prefers the app's usual port** (3000, 5173, ...) when free and also checks it, for apps that
  hard-code their port or a dev proxy.
- **npm ci falls back to npm install** when the lockfile does not match.
- **Push:** on by default in the start form; checked with `git push --dry-run` at intake, so a login problem shows
  while someone is still watching.
- Planner sees up to 150 code files (no images, fonts or lockfiles); held-back tests 1-2 per task (was 1-3).

## 0.15.0 - playbooks, guards, practice check

See `docs/handbook/11-playbooks-and-guards.md`.

- **Constitution + one playbook per agent** (`standards/skills/agents/`), sent as the system message of every
  agent call and in the builder's instructions; each playbook lists the failure modes seen in our runs.
- **Guards without a model** (`core/guards.py`): *invented text* (quoted texts in requirements found neither in
  the problem nor in the codebase lose their exact wording), *pacing* (wait until a call fits the model's tokens
  per minute instead of being rejected; `tpm` in models.yaml limits), *existing wins* (when the app's own tests
  regress twice, one more attempt where existing tests take priority; the task can end partial instead of stuck).
  Logged as `guard` events, shown live and in `SUMMARY.md`.
- **`python factory.py practice [--mock]`**: the shop rehearsal (or the todo problem, 0 tokens) plus a change
  request, unattended, ending in a PASS/FAIL list.
- Extra attempts granted inside a task no longer change the attempt limit of later tasks.

## 0.14.2 - header logo (replaced in 0.24.0)

- Header shows a company logo top-left, dark/light per theme.
- `ui/README.md`: the brand rules for our screens, and why generated apps do not get them.

## 0.14.1 - second rehearsal (r-20261211-155150-cc54): don't fight the existing app

Task 2 (search UI + badges) was stuck from the start: the Requirements Analyst **invented** "If the list is empty,
show 'No products found'", the problem statement never asked for it and the shop's own test expects
"No products yet.". The new test and the existing test could not both pass. Fixes:

- **Requirements:** never invent exact texts, labels, messages, colours or class names; in an existing codebase,
  only the new or changed behaviour the problem asks for; what exists stays as it is.
- **Test writer sees the existing tests** of the files a task changes (same name stem, up to 3K characters) and
  must not contradict them; no exact-text assertions the criteria do not give.
- **Builder rule:** keep the texts, messages and behaviour existing tests check exactly as they are.
- **UI cards** no longer carry example texts (a model can copy them into the app).
- **AI review off by default** (`quality.review.ai: off`): advisory only, ~4K tokens a task, and gpt-oss-20b
  spent its whole answer on reasoning (no JSON). Free rule checks stay on. gpt-oss calls now send
  `reasoning_effort: low` (models.yaml `gateway.reasoning_effort`).
- **Test writer on gpt-oss-120b first, builder on qwen first:** Groq counts 8K tokens a minute per model; on one
  model the builder was rate-limited right after the test writer (70 s lost).
- **Node backends:** a `/health` route in their code is found, so "backend ✓" opens it (it opened "/": empty).

## 0.14.0 - fixes from the first real rehearsal (r-20261211-150844-40e3) + UI skills

The rehearsal worked end to end (clone, detect backend + frontend, 2 tasks, app check, push, change request
reopened the run) in 48K tokens. What went wrong, and the fixes:

- **Change task stuck on a "regression" that was the change itself.** The change "hide out-of-stock products
  by default" broke the earlier test "out-of-stock badge is shown". The change analyst is now told to mark such
  criteria as *replaced* (with an example), and a change task may update the factory's earlier test files for
  the same component (`update_tests`, filled automatically); a rewritten test in those files may disappear
  without counting as a regression (failing still counts).
- **Builder requests "too large" for Groq (413, 0 tokens, 72 s lost).** Groq counts prompt + requested output
  against the free 8K tokens/minute; Aider asked for the model's full 16K output. Aider now gets a model settings
  file with `max_tokens: 2500` (`max_output_tokens` in agents.yaml) and a 1024-token repo map in existing repos.
- **Reviewer 400 on gpt-oss-20b**: Groq rejects a reply that is not valid JSON in json mode
  (`json_validate_failed`). The gateway now retries once without json mode; other 4xx errors move straight to the
  next model and the error text is kept in the log.
- **Report numbers of a two-part app were the frontend's only** ("6/6 tests, criteria 2/13"). Final results are
  now added up per part (21/21 tests, criteria covered by any part).
- **Held-back tests of a stuck task were counted** (its work was reverted): only delivered tasks' count now.
- **Time said 4 min for a 10-minute run**: the report was written before the reopened run's end. Time is now
  "working" (run segments added up) plus "since the start" when a change request made the run wait.
- **Report PDF was raw Markdown** (the `markdown` package was not installed in that environment). The report page
  now has its own small renderer (`control/mdhtml.py`); no package needed.
- **Run app showed only the frontend**: the card now has a link per running part ("backend ✓" opens its health
  or docs page) and the toast lists every part with its URL.
- **UI skills** (`standards/skills/ui/`): a UI quality checklist, React / Angular / Vue cards and pattern recipes
  (search and filters, form, table, status badge) picked from the task's wording, added to frontend tasks'
  rules card (~2K characters).

## 0.13.2 - Windows state-save crash, quota per key (rehearsal r-20261211-145628-ca7b)

- **Fixed: the run crashed on Windows** with `PermissionError [WinError 5] Access is denied` when saving
  `state.json`. Windows refuses to replace a file another program has open at that instant (the control screen
  reads it every few seconds). Saving now retries for up to 3 s; reading retries too.
- **Quota counts per API key:** every model call records a short fingerprint of the key (`key_id`, first 8
  characters of its SHA-256, never the key). `factory.py quota` counts only calls made with the keys set now and
  says how many tokens were spent with other keys (or before 11 Dec, when keys were not tracked).

## 0.13.1 - header and Stop run

- **Start run turns into Stop run** while the latest run is going (confirmation says it is an intervention); no
  more lost end without a Stop button. **One run at a time:** `POST /api/start` refuses while a run is going.
- **Header:** a company mark is the app icon at the start of the header; the logo at
  the end is gone. If the logo cannot load (offline), our own mark shows instead.

## 0.13.0 - control screen: Run app, Stop app, Download PDF (PR #17, Virendra) + fixes

From PR #17 (control-screen teammate):
- **Run app / Open app / Stop app / Download PDF** on a finished run's card (none is an intervention). Run app
  opens the frontend, or for an API-only app its docs page (`docs_url`, from the stack profile's `docs`).
- **The end-of-run app check stops the app again** (it proves the app starts; Run app starts it for real).
- Top bar decluttered: no Stop button on the default theme (`POST /api/stop` stays in the API), Restart only
  when the latest run is stopped/crashed/interrupted, theme toggle icon, brand logo per light/dark theme;
  timer and projector mode removed. `docs/CODE-WALKTHROUGH.md`: the factory explained file by file.

Fixes on top (review of PR #17):
- **Stopping a locally started app now waits until it is gone** (Linux/macOS: graceful stop, then force after
  5 s). Before, the new "app is stopped" test failed because the app was still answering for a moment.
- **A run that hit its deadline (`timeout`) counts as finished on the screen**: its card shows
  "Run finished · deadline reached" with Run app and Download PDF. Before, those buttons only appeared for `done`.
- To stop a run without the Stop button: `Invoke-RestMethod -Method Post http://localhost:8080/api/stop`
  (counts as an intervention), or Ctrl+C for a run started from the command line.

## 0.12.0 - practice codebase for rehearsals, frontend talks to the started backend

- **`practice/repos/shop/`**: a small existing codebase like contest day (Express + Jest API, React + Vite +
  Vitest UI, 6 passing tests, lockfiles, no client code), with `practice/specs/shop-feature.md`,
  `practice/changes/shop-cr1.md` and the step-by-step `practice/REHEARSAL.md`.
- **The started frontend talks to the started backend**: the backend's URL is passed as `VITE_API_URL`,
  `REACT_APP_API_URL`, `NEXT_PUBLIC_API_URL`, `NG_APP_API_URL` and `API_URL` (final check and Run app).
- **Scorecard lists every part** of the app ("backend: url (Docker image x) · frontend: url (local)"); the app
  check passes only when all parts start.

## 0.11.1 - clearer doctor, models and quota (from Vishal's laptop output, 11 Dec)

- `doctor`: Docker is optional (the app is checked locally without it); optional tools say "fine: optional".
- `models`: Ollama is skipped with a note when it is not running, instead of counting as a broken model.
- `quota`: "runs left" assumes at least a typical run (`quota.typical_run_tokens: 150000` in models.yaml);
  a tiny last run made it say "49.8 runs left".

## 0.11.0 - Angular, a design library in existing repos

- **Angular** (tested on a fresh Angular 22 app: build, tests, single test file, `ng serve`): tests through
  `ng test --watch=false` (Karma gets `--browsers=ChromeHeadless`; Angular 21+ uses the Vitest builder), single
  files with `--include`, `ng build`, `ng serve` with a 150 s start wait. Criteria coverage is counted from test
  names in the test files when the tool gives no per-test report.
- **A company design library detected** in existing repos: a rules card for the builder and up
  to 4 component docs from the package as read-only files (Aider `--read`), chosen from the task text.
- New test files use the same extension as the project's own tests (`.spec.ts`, `.test.tsx`, ...).
- Command output has no colour codes any more (`NO_COLOR`, stripped): fewer wasted tokens in retries.

## 0.10.0 - Reviewer and code standards (M2)

See `docs/handbook/10-reviewer.md`.

- **Rule checks (free)** on every attempt that passes the tests: `regex` and `script` rules from
  `standards/rules.yaml`, only on lines the task added (new files included). Blockers fail the attempt and the
  builder fixes them in place (no revert). Shipped rules: secrets, eval/shell/raw HTML, focused/skipped tests,
  TODO/FIXME, debug output, swallowed errors.
- **AI review** once per task on the final diff (small model, max 6000 chars): `reviewer` rules that apply to
  the changed files + "does it do what the criteria ask". `quality.review.ai`: off | advisory (default) | blocking.
- Findings in `docs/review.md`; scorecard rows **Code standards** and **AI review**; review totals in metrics.

## 0.9.0 - UI themes folder, status report, report page, run-app API

- **Control screen moved to `ui/themes/default/`** (was `control/web/`; `dashboard.html` is now `index.html`).
  `config/factory.yaml`: `control.themes_dir` + `control.theme`. `?theme=<name>` previews another theme;
  `CONTROL_THEME` env var overrides. **Rules and API list for theme authors: `ui/README.md`.**
- **`ui/themes/starter/`**: a small example theme (status, tasks, Start, Change request, Run app, PDF).
- **Status report in the organizers' format** (`core/status.py`): task, station, tests, commits, cost,
  stuck on, changes, interventions, time. On the control screen, `GET /api/status`, `runs/<id>/status.md`
  (rewritten every minute), the top of `SUMMARY.md`, and `python factory.py status [run-id]`.
- **Report page** `GET /report?run=<id>` (printable; `&print=1` opens Save-as-PDF) and `GET /api/report`.
- **Run the built app**: `GET /api/app`, `POST /api/app/start`, `POST /api/app/stop` (for a "Run app" button).
- `GET /api/themes`. New dependency: `markdown` (run `pip install -r requirements.txt` after pulling).

## 0.8.0 - change-request strategy, deadline, test protection

Built from our scenario analysis (11 Dec). Full table: `docs/handbook/09-change-requests.md`.

- **Edit plans instead of "always add a task":** one model call returns operations: *edit* a waiting task
  (free: its tests are not written yet), *drop* a task the change makes unnecessary, *add* a task only when no
  waiting task fits. The factory checks each operation against the real task states.
- **Change tasks are built next**, right after the task in progress.
- **Checked between attempts too:** a change to the task being built rewrites its tests and tries again; no
  running model call is ever interrupted.
- **Replaced criteria retire their tests** (`test_ac_<n>_`), so changed behaviour is not blocked as a regression.
- **Their tests are protected:** in an existing repo, test files changed by the builder are restored after every
  attempt, except files a change task may update (`update_tests`).
- **Before the plan:** a change only adds criteria (the planner plans everything once).
- **Drop-in folder** `change-requests/` (any .md/.txt), picked up by the running factory.
- **Change timeline** in metrics and `SUMMARY.md` (received, applied, delivered, minutes).
- **Deadline option** (`deadline=16:20`, also on the start form): absolute end time that survives reopening.
  `run_minutes` is now 110 (2-hour window) and `reserve_minutes: 6` keeps time for integration and the report;
  when time runs out the report is still written. The `minutes` start option now really applies.
- **Push option on the start form.** Task status `dropped`. 7 new tests (27 total).

## 0.7.0 - change requests (M2 step 2)

The organizers' agenda: "3:30 change request lands mid-run". See `docs/handbook/08-existing-repo.md`.

- **Change request** button on the control screen (`POST /api/change`) and `python factory.py change <run-id>
  --text/--file`. A running factory applies it before its next task; a finished run is reopened.
- **One model call** (agent `change_request`) turns the change into new acceptance criteria + 1-2 tasks;
  the factory renumbers criteria, marks replaced ones superseded and appends the tasks.
- Counted as organizer input (`change_requests`, `changes_applied` in metrics; scorecard row), never as a
  human intervention. `docs/changes.md` lists each change and what was done.
- Dashboard shows the new events (codebase ready, change received/applied, run reopened, budget, push).
- Mock replies for a change-request task, so the whole flow can be shown without tokens.
- Fixed a Python warning from the CLI help text.
- **Organizers' shared models:** provider `event` in `config/models.yaml` (any OpenAI-compatible endpoint;
  `EVENT_BASE_URL` and `EVENT_API_KEY` in `.env`). Gateway and Aider both use it (Aider via LiteLLM
  `openai/<model>`). Contest morning: put `event:<model>` first in the chains, run `python factory.py models`.
- `doctor` only checks keys of providers that a chain actually uses.

## 0.6.0 - existing-repo mode (M2 step 1)

The organizers' brief: every factory gets **the same codebase** and problem, forks it and runs hands-off.
So the factory now changes code it did not generate. See `docs/handbook/08-existing-repo.md`.

- **`--repo <folder or git URL>`** (CLI) or the Repo box (dashboard): clone on branch `factory/<run>`; the
  original is never touched. Our files (`.venv`, `.factory`, `.aider*`) go in `.git/info/exclude`, not their
  `.gitignore`.
- **Detection without tokens** (`core/repo.py`): parts, language, framework, install/lint/build/test/run
  commands, example test, where new tests go. Python, Node (jest, vitest), Java (Maven, Gradle), Go, .NET.
  Written to `docs/repo.md` for the planner and the judges.
- **Architecture phase skips the model** in this mode (the codebase already decided).
- **Fair gate on someone else's code:** lint only changed files; a check failing before any change is switched
  off and logged; already-failing tests never block a task and are shown separately in the scorecard.
- **Runner:** `{changed_py}` / `{changed_js}` placeholders, `&&` commands, per-profile env, JUnit from glob
  paths (Surefire), whole-suite results for tools without per-test reports, longer timeouts.
- **Local runtime check** accepts any answer below 500 for detected apps (no health endpoint needed),
  passes `PORT`, waits longer for Java.
- **Test writer / builder prompts are language-neutral**; Python-only rules moved to the FastAPI stack's
  conventions. Aider's repo map is 2048 tokens in this mode (`map_tokens_existing`).
- **`push=yes`** start option pushes the branch to the source repo at delivery.
- Fixed: new-app workspaces now ignore `.aider*` files (Aider's chat history was being committed).
- 7 new tests (`tests/test_repo.py`).

## 0.5.0 - token rules

Our own rules for spending free-tier tokens, written down in `standards/token-rules.md` (T1-T8).
On Groq tokens are also time (8K tokens per minute per model), so these cut both.

- **Task token cap** (`budgets.task_tokens: 35000`): after a failed attempt, if the task has used this many
  tokens, stop retrying. The attempt's code is kept so it can still be committed as partial.
- **Run token budget is now enforced** (`budgets.run_tokens`): it was configured but never checked. When used up,
  remaining tasks are skipped with the reason "token budget used up".
- **Fewer tasks** (`budgets.max_tasks: 6`): the planner is told to plan as few tasks as possible (usually 2-5)
  and to group work on one resource into one task. Every task costs a full write-tests + build + gate cycle.
- **Third model in the coder chain**: `groq:openai/gpt-oss-20b`, which has its own 200K daily budget.
- **Scorecard** at the top of `SUMMARY.md`: app health, tests, criteria, held-back tests, lint/build/regressions,
  tasks done, interventions, tokens per done task, time. Built from the logs: no model call.
- Terminal shows `BUDGET:` lines when a cap stops work.

## 0.4.2 - quota check

- **`python factory.py quota`**: tokens used per model in the last 24 hours and since midnight UTC, against the
  free daily limit, plus "about N runs left" based on the last run's size. It reads `runs/*/events.jsonl`
  only, so it costs no tokens and takes under a second. Only this machine's runs are counted.
- **`--live`**: one 1-token call per Groq model to read Groq's own "requests left today" and reset time.
- Daily limits now live in `config/models.yaml` (`limits:`); update them if the organizers name other models.
- Why two windows: Groq's docs call the limits "per day" without saying midnight or rolling 24 hours.

## 0.4.1 — 11 Dec 2026 — Fixes from the first real build run (r-20261210-193107-add3)

Fixed
- **Broken tests blocked a task.** The Test writer wrote a test using an undefined name; lint failed on the test
  file, which the Builder may not touch, so the task got stuck. New tests are now checked when written (lint +
  import/collect, `check_tests_lint` / `check_tests_collect` in the profile); on errors the Test writer gets one
  retry with the error text; still broken = dropped. The gate lints app code only. Prompt: test through the HTTP
  API, import everything used, never import from app/.
- **Model switched after a successful edit.** Aider had applied its edit but returned a non-zero exit code, so the
  next model worked on top of it (~10k wasted tokens on task 3). Success is now "Applied edit" or a clean answer;
  only real API/connection errors fall back.
- **Ollama in the chain without Ollama installed.** Gateway and Builder skip Ollama when it isn't running.
- **No progress in the terminal.** `factory.py run` / `resume` now print one line per step (phase, task step,
  model call with tokens and seconds, gate result, retries, fallbacks, done/stuck), in local time.
- **Planner planned what the template already has** (health endpoint, Dockerfile) and a task without criteria.
  Profiles now list `provides`; the Planner is told about them and that every task needs a criterion.
  Tasks without criteria skip test writing (the regression gate still guards them).

## 0.4.0 — 10 Dec 2026 — Dashboard refresh and runtime check without Docker

Changed (look only; data, buttons and API unchanged)
- `control/web/theme.css` (new, loaded after `dashboard.css`): light theme by default
  (ink on warm light grey, white cards, brand blue-violet for actions, green/amber/red only for status); dark theme
  is deep navy. "Theme" button in the top bar switches and remembers the choice.
- Bigger type (15 px body, 36 px headline numbers, 14 px activity feed).
- Live view: a row of five key numbers (tasks, tests, tokens, hands-off, time) above two columns (tasks | now +
  activity). Model details moved to Insights.

Added
- `tools/localrun.py`: when Docker is not available, Integration starts the app from its own environment on a
  free port and checks `/health`, so "the app really runs" is proven without Docker. The app stays running for the
  demo link; the previous one is stopped on the next run. Profile key `run_local`.

## 0.3.1 — 10 Dec 2026 — Run options and model check

Added
- Start form "Run options": app name, backend, frontend, database, login, time budget, tries per task ("Auto" =
  the Architect decides). Given with the problem statement, so counted as input ("start options"), not as human
  interventions. Same on the CLI: `--option key=value`. Applied by `core/blueprint.py: apply_options()`.
- `/api/config` lists the stack catalog with which templates are ready; the form disables stacks not built yet.
- `python factory.py models`: pings every model in `config/models.yaml` (for when the organizers announce the
  allowed models).

Changed
- `override` events are now `run_option` events; metrics key `start_options` (old `pre_run_overrides` kept).

## 0.3.0 — 10 Dec 2026 — Milestone M1: the build loop

Added
- `stacks/python-fastapi/`: first app template (FastAPI, SQLite, standard error format, health endpoint, example
  feature + tests, Dockerfile with health check), `profile.yaml` (commands) and `conventions.md` (house style).
- `tools/runner.py` (install/fix/lint/test/build per stack, own venv per app), `tools/junit.py` (per-test results,
  short failure summaries), `tools/git.py` (commit, revert, log), `tools/docker.py` (build, run, health, logs).
- `agents/test_writer.py` (visible + held-back tests, named after criteria) and `agents/builder.py` (Aider with free
  models, fallback chain, token counting; mock mode writes a correct todo API).
- `core/build_loop.py`: scaffold with baseline, per-task loop (tests first → build → gate → revert/retry → commit,
  loop detection, partial/stuck), integration (final tests, criteria coverage, held-back tests, Docker health).
- Dashboard: commits in Trail, diffs in the task drawer, held-back and runtime-check events, app URL in Hands-off.
- Handbook page 07-build-loop.md.

Verified here (mock models): todo API built in 18 s, 3/3 tasks first try, 10/10 tests, criteria 5/5, held-back 4/4.
Not verifiable here: real Aider calls (Groq is blocked in Claude's workspace) and Docker builds (Docker Hub blocked);
both must be tried on a team machine.

## 0.2.1 — 10 Dec 2026 — Fixes from the first real run

Fixed
- Runs started from the control screen sent model calls with an empty key ("Illegal header value b'Bearer '")
  when the Control API had been started before the keys were added to `.env`. `load_env()` now fills
  missing **or empty** variables from `.env`, and the gateway treats an empty key as "no key" and says which
  variable to set.
- The dashboard now shows why a run stopped (the error text) instead of only "Run ended".
- Requirements agent no longer picks ports, frameworks or databases on its own (the first real run chose port
  8080, which the control screen uses).

Observed in the first real run (Groq `openai/gpt-oss-120b`): 11 acceptance criteria, 6 tasks,
6,013 tokens, 8 seconds for requirements + architecture + plan.

## 0.2.0 — 10 Dec 2026 — Control screen integrated

Added
- `control/web/`: the team's dashboard (Live, Insights, Trail), served at `http://localhost:8080/`.
  FastAPI's API page stays at `/docs`.
- `control/dashboard_api.py`: the `/api/*` routes the dashboard reads, translated from our run folders.
- Swappable screen: `control.ui_dir` / `control.ui_index` in `config/factory.yaml`.
- Supervisor heartbeat (`runs/<id>/heartbeat`) so the screen can tell running from interrupted.
- `tests/test_dashboard_api.py`.

Changed
- `dashboard.js`: our 8 phases in the pipeline strip; a "Hands-off" vital (interventions, pre-run overrides, loops,
  held-back tests); event types for notices, human actions, overrides, questions and answers; agent names in the
  token breakdown.
- `dashboard.html`: repo folder is optional in the Start dialog (empty = build a new app).
- Control API: `/runs/{id}/stop` no longer double-counts the stop as an intervention.
- `core/state.py`: tasks keep the commit `sha` that delivered them.

## 0.1.0 — 10 Dec 2026 — Milestone M0: foundation

Added
- Repo skeleton, config files (`config/factory.yaml`, `models.yaml`, `agents.yaml`), `.env.example`, setup scripts
  for Windows (`setup.ps1`) and macOS/Linux (`setup.sh`).
- `core/settings.py`: loads `.env`, masks secrets in all output.
- `core/events.py`: event log (`runs/<id>/events.jsonl`); `core/metrics.py`: all control-screen numbers.
- `core/state.py`: resumable run state; `core/guard.py`: budgets and loop detection;
  `core/questions.py`: questions and answers; `core/blueprint.py`: validated per-run blueprint.
- `core/supervisor.py`: the 8-phase state machine. Real: intake, requirements, architecture, plan, deliver.
  Placeholders: scaffold (copies a template if it exists), build, integration.
- `llm/gateway.py`: free-model fallback chains, retry-after, token metering, mock mode.
- Agents: Requirements, Architect, Planner (`agents/planning.py`), shared runner (`agents/base.py`), prompts and schemas.
- `factory.py`: `run`, `resume`, `metrics`, `doctor`.
- `control/api.py`: Control API (runs, start/pause/stop/restart, live events, metrics, docs, questions, provider health),
  mock mode with `practice/sample-runs/`; contract exported to `control/openapi.json`.
- Knowledge: auth and design-library notes, first `standards/rules.yaml`.
- Tests: `tests/test_core.py` (7 tests, including a full mock run).

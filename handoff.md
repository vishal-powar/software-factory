# Hand-off: 14 Dec 2026 session (post-contest-fixes)

For the next person (or the next Claude session) picking up the Software Factory. Read `CLAUDE.md` first for the
rules: `main` is frozen, work on `post-contest-fixes`, no employer name anywhere, keys only in `.env`, and run
`python -m pytest -q` plus `FACTORY_MOCK_LLM=1 python factory.py practice --mock` before every commit.

State at hand-over: `post-contest-fixes` is pushed up to `6814658`. 266 tests pass (2 skipped), practice 7/7.
Nothing is uncommitted except this file.

---

## 1. What this session did

### Overnight list (13–14 Dec, all done and pushed)
- Existing repos: a UI library's own agent docs (llms.txt, AGENTS.md) go to the builder (`core/ui_libs.py`),
  capped at ~1,500 tokens (`BUDGET = 6000` chars).
- Factory UI design system (`standards/design-system/`), frontend starters for React, Vue, Angular, vanilla
  (`stacks/`), UI library per run (`quality.ui_library`), design brief after the plan (`core/design.py`), UI checks
  in integration (`core/ui_checks.py`; the browser part needs Playwright).
- Control screen Settings panel: run, quality, agents, providers and keys (stored in `.env`, shown as last 4),
  models and chains (`config/local.yaml`).
- Hints from a person go to the right place (`core/hints.py`); the model check at run start orders by speed.
- Factory Floor add-on and Sunset UI support removed from the repo (kept in `C:\work\factory-floor-addon` and
  `C:\work\sunset-ui-addon`, each with INTEGRATE.md).
- The rerun of the final set up in `C:\work\rerun-final` (see section 3).

### Daytime requests (14 Dec)
- "Run app" starts the run's database and "Stop app" stops it (`control/dashboard_api.py: _run_db, _stop_app`).
- Settings > Git & GitHub: this machine's `gh` login is shown, browser sign-in (`gh auth login --web`), or a token
  in `.env`; identity and a repo access test (`core/git_settings.py`).
- Runs push only when chosen: `defaults.push: false`; the start form shows "No" first.
- GitHub issues poller off by default (`addons.issues: false`); a switch on the start form, or
  `--option issues=yes`.

### Rerun fixes (14 Dec): four reruns of the contest final on the Groq free tier
| Commit | What |
| --- | --- |
| 08d7b81 | Files a change needs (registry found by imports), "too large" parsed over two lines, contract routes never "missing", dependencies checked at plan time (hard / soft / dropped), "existing tests keep passing" is not a task, `(pnpm ...)` parsed, an earlier run's database freed from port 5432 |
| 4e59dcf | App port read from its log (API_PORT=4000), invented quoted texts kept as "example wording", fresh check retries once and keeps its output |
| 9b91c54 | Groq limits counted as Groq counts them (input vs ITPM, input+reply vs TPM), big file -> new file + registry, last size level drops the test files and the playbook, one size check before the tests, split only when the criteria are the reason, stop at the first "no model fits", fresh check on the long temp path (Vite and Windows 8.3 names) |
| 6814658 | A refusal teaches the estimate ratio only about the request we estimated (cap 1.5x), big asked-for files come as an outline (`repo.outline`), the builder is told not to ask for files, the planner hooks new code in where the criteria say |

---

## 2. Why the reruns fail where the contest final worked

Same repo, same file sizes. On 12 Dec every builder call went to the judges' shared model (`event:z-ai/glm-5.3-flash`,
14 calls, prompts up to 20,000 tokens, no per-minute limit). That model was removed from the config on 13 Dec
(fb6010f). Since then the builder is Groq's free tier only: about 7,000 input / 8,000 total tokens per request,
the same on every key. A request bigger than that never fits: waiting (pacing), more keys (daily limits) and
timeouts do not help, only a smaller request or a bigger model.

Budget of one builder request on the free tier: Aider's own prompt ~1,500 + our instruction ~1,300-1,600 + reply
2,000 (qwen) / 3,000 (gpt-oss) leaves ~2,500-3,000 tokens (~10-12 KB) for code files and tests.

The dependable fix is a builder model with a larger per-request limit (an OpenRouter key under Settings > Models &
chains, or Groq's paid tier). The code layers make the free tier workable, not comfortable.

---

## 3. The reruns

`C:\work\rerun-final`: the contest repo at the author's last commit `f7874ba`, no remote (nothing can be pushed),
`RERUN.md`, `problem-statement.md`, `compare.py` (git-excluded). Start it from the control screen ("Repo folder"
= that folder, Push = No) or the CLI. Compare runs with
`C:\work\sf-clean\.venv\Scripts\python C:\work\rerun-final\compare.py <old run> <new run>` from `C:\work\sf-clean`.

Kept run folders (`runs/`, `workspaces/`, and their Docker volumes): the final `r-20261212-121233-fc61`, and the
reruns `r-20261214-073548-e06b`, `r-20261214-083704-48ae`, `r-20261214-091215-ebdf`.

| Run | Result | Main cause |
| --- | --- | --- |
| fc61 (final, 12 Dec) | 3 done, 1 partial, 1 stuck | judges' model, no limit |
| 041f (removed) | 0 of 6; tasks 2-6 skipped | Aider added files mid-call (12.5K), dependency chain, port 5432 held |
| e06b | 1 of 11 | every task held a 9.5-11 KB file; splitting made 5 tasks into 11 |
| 48ae | 0 of 5 | one refusal taught a wrong 1.94x ratio; every task judged too big |
| ebdf (last) | 0 of 5 | see section 4 |

---

## 4. The last run (r-20261214-091215-ebdf): issues found, not fixed

What worked: plan in new files (`src/routes/autoPlan.ts` + `app.ts`; the tab in `VoyageDetailPage.tsx` as AC-1
asks), dependency check, contract routes overruled in the Test Judge, pacing, the stop at the first refusal, app
health on 4000, the fresh check (backend 32/32, frontend 9/9), no regressions. 16 model calls, 75K tokens.
Task 1 made the first real code edits of any rerun.

What failed, by cause:

1. **New files are never given to Aider (most important).** `agents/builder.py: build_task` passes only
   `existing = [f for f in files if (part_dir / f).exists()]`. The new `src/routes/autoPlan.ts` was not in the
   chat, so the model ("I need to modify apps/api/src/routes/voyages.ts to add the new routes") asked for
   `voyages.ts` and `schema.ts`. This undoes the "new code in a new file" strategy.
   Fix: pass the task's new files to Aider too (it creates a missing file it is given) and name them in the
   instruction ("create src/routes/autoPlan.ts").
2. **Requests still grow mid-call.** Despite the "do not ask for files" rule, the model asked; `--yes-always` made
   Aider add the files and resend: 20,319 and 8,533 tokens refused (attempts 1 and 2). The stop at the first
   refusal worked. Fix options: run Aider without auto-adding asked files (answer "no" to "Add file to the chat?":
   check Aider 0.86's options, or drop `--yes-always` and feed "n" on stdin), and/or put the outline of a big file
   in a read-only file passed with `--read` from the first attempt.
3. **The builder never saw the project's database patterns.** At shrink level 1+ the reference files are dropped
   ("0 reference file(s)"), and `schema.ts` came only as an outline (column names, no types). Attempts 3 and 4
   wrote Drizzle code that does not compile: `db.query.X(...)` called as a function (TS2349) and `eq()` with the
   wrong argument types. Fix: keep one small pattern file (a sibling route that queries the database, e.g.
   `routes/activity.ts`) at every level, and put column types in the schema outline (`id: serial`,
   `voyageId: integer`).
4. **The check before the tests and the builder disagree on size.** Task 2's check passed (with the 20% margin),
   then the builder said "no model fits" at ~7,348 tokens with the reply. The builder's last-level prompt is more
   than 20% bigger than what `smallest_prompt` counts. Likely: the UI library card (`ui_libs.card`, added to
   `conv_call` only at build time), the "tests not shown" note, and the estimate ratio calibrated upward by task
   1's calls. Fix: build both from one function so they count exactly the same text; log both numbers.
5. **Dependencies made one failure skip three tasks.** Tasks 3 and 4 hard-depend on task 2 (they share
   `AutoPlanTab.tsx`, which task 2 creates): correct by the rule, but nothing of the frontend was built. Consider
   letting a task that creates the shared file run anyway when the earlier task failed only for size.
6. **The factory asked a person for a hint** (question 7f2bc9a7) and the answer ("try minimizing the request token
   size, if still fails skip the task for now") counts as a human intervention. The hint cannot be acted on by
   the builder; `core/hints.py` could route "smaller request" / "skip" hints to the size levels and to "stuck".

Minor: an `llm_call` with 0 prompt and 0 completion tokens on attempt 2 (a call that failed before sending);
the test writer still writes "weak" type-only assertions the judge keeps with a note.

---

## 5. Next steps (in order)

**Status on 22 Dec** (branch `post-contest-fixes`, not pushed):
- Step 1 done: issue 1 (new files in the chat, named in the instruction) and issue 2 (big files hidden from
  Aider's add-file step with `--aiderignore`; Aider 0.86 filters its addable files through it), commit 87d9a97.
- Step 2 done: issue 4 (one message and one conventions function for the check and the builder; the UI library
  card no longer replaces the outlines and the design brief), ac15d4b; issue 3 (a pattern file up to 3 KB at
  shrink levels 1-2; typed schema outline), e3e5832.
- Step 3: `python factory.py sizecheck <run>` added (f991847). On run ebdf it says NO FIT for task 2
  (`VoyageDetailPage.tsx`, 9.5 KB, nothing registers the pages folder), which the old scratch check missed. The
  mock run on the real repo is still to do.
- Step 5, first part done: tests write runs to a temp folder (`tests/conftest.py`), 63decdb. It found a bug: the
  builder wrote Aider's settings into `runs/` without creating the folder (a fresh clone has none).
- Still open: step 3's mock run, step 4 (a bigger builder model), issues 5 and 6, the parked cleanup; a big
  frontend page (task 2's case) has no way in yet besides a bigger model.

1. Fix issue 1 (new files to Aider) and issue 2 (no mid-call adding). These two caused most of the last run's
   failures. Test with a mock of Aider's output, then the size check (below).
2. Fix issue 4 (one shared size function) and issue 3 (a pattern file at every level; typed schema outline).
3. Before the next real run, check without tokens:
   - the size check: `scratchpad`-style script that loads a run's plan and prints each task's smallest prompt
     against every model's limit (the one used on 14 Dec lives in the session scratchpad; worth turning into
     `factory.py sizecheck <run>`), at estimate ratios 1.0 and 1.15;
   - a mock run on the real repo:
     `FACTORY_MOCK_LLM=1 python factory.py run --mock --mode feature --repo C:/work/rerun-final --spec C:/work/rerun-final/problem-statement.md --option push=no --option issues=no`.
4. Strongly consider a builder model with a larger per-request limit for this repo (Settings > Models & chains).
   With one, none of the size layers needs to act, as on contest day.
5. Small leftovers: some tests write into the real `runs/` folder (point it at a temp folder in tests); the
   "parked contest cleanup" (rename or remove contest-only files and wording) stays last.
6. Update `CLAUDE.md`: test count (266 pass, 2 skipped on 14 Dec), the rerun history, and these next steps.

---

## 5b. Root cause and the generic plan (22 Dec)

**Root cause.** The builder assumed the model's request always holds the whole file to edit plus all the context.
Nothing planned that space: there was no budget and no other way to edit when a file does not fit. One request
holds Aider's own instructions (~1,800 tokens), the factory's context, every file to edit in full (Aider's edits
quote the file, so the whole file is sent), and the reply. On a ~8K-token model about 2,500-3,000 tokens are left for
files. Each rerun showed one symptom of that, and each fix used numbers tuned on this repo and this model (6,000-byte
"big file", 3,000-byte pattern file, four fixed shrink levels). Those numbers are wrong for a 4K or a 128K model, and
a file that must be edited and cannot fit (rerun ebdf task 2) had no way in at all.

**Plan (generic: any repo, any model):**
1. Budget from the model: each builder model's input room comes from its limits (input per minute, tokens per
   minute minus the reply, context window minus the reply, and what the API itself said). Every size decision uses
   that budget; no byte thresholds.
2. Fill by priority instead of fixed levels: required first (the task, its criteria and notes, the files to
   edit), then optional parts, best first, each only while it fits: project conventions, API contract, failure
   details, test files, the migration file, a pattern file, outlines, UI card, design brief, playbook, longer
   feedback, other reference files, repo map.
3. A ladder of ways to edit when the required part does not fit: the whole file; new code in a new file and its
   registry; a region edit (the model sees the file's skeleton with line numbers, picks the lines it needs, and
   answers with search/replace blocks the factory applies; the request holds a slice, never the file); stuck, with
   the reason in numbers.
4. Tests on made-up repos at made-up limits (4K, 8K, 32K, none), not on the contest repo.

**Done on 22 Dec** (8c98dfb, 8b5ccbe): steps 1-4 above. On rerun ebdf, `sizecheck` now gives every task a way in
(task 2 fits whole on qwen at ~4,200 tokens: conventions and UI card kept; API contract, design brief, repo map left
out). Not done yet: cutting the API contract down to the lines a task calls (today it is all or nothing); the region
edit builds its prompt for the model with the most room, so a smaller model in the chain is not a fallback there;
no real run has used the region edit yet.

**Checks on 23 Dec, before any rerun** (86199aa, cefa425):
- The API contract per task (`contract.for_task`), ahead of general conventions.
- Mock run on the contest repo (no tokens): all tasks done, final check 32/32 and 9/9, both apps up.
- Task 2 of rerun ebdf built with real Groq models on a throwaway clone (no remote), ~60K tokens in all. It found
  and fixed: a cut reply re-sent unchanged to the model's other keys (reply size now learned per model); a refused
  total teaching a watered-down undercount (only the prompt is compared now); reasoning settings keyed on "gpt-oss"
  in the name (now models.yaml `reply`/`params`); cut replies logged as 0/0 tokens; the aiderignore file inside the
  project; a region-edit skeleton that hid deep code, prose replies, and one-shot asking (now edit rounds with NEED).
- Last results: whole file, gpt-oss-120b added the import and `<AutoPlanTab voyageId={v.id} />` to the page and
  created the tab file; region edit at a forced 4K limit, qwen asked for more lines, then placed the tab in the
  layout and created the tab file, but did not add the import (the compile check and fixer would catch it). Neither
  result went through the gate: the gate needs the run's installed workspace.
- Next: one full rerun with `python factory.py sizecheck <run>` once the plan exists.

## 6. Useful facts learned today
- Aider prints paths from the git root (`apps/api/src/...`); a part's files are relative to its folder.
- Aider wraps long lines: "Limit 7000, \nRequested 12569".
- The real Aider output does not show "Add file to the chat?" (only `.aider.chat.history.md` does); a finished
  "Tokens: ... sent" line before a refusal means the refused request was a later, grown one.
- Our chars/4 estimate was ~15% under what Aider sent.
- Windows `TEMP` may be an 8.3 short path (e.g. `C:\Users\JOHNSM~1\...`); `Path(...).resolve()` gives the long one.
- The contest API ignores `PORT` and reads `API_PORT` (4000); the factory now reads the port from the app's log.
- `docker ps --format` templates must be passed as an argument list on Windows, not through the shell.

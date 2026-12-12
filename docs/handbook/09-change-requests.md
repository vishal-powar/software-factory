# 09 · Change requests (contest: "3:30 change request lands mid-run")

Code: `core/changes.py` · agent `change_request` (`llm/prompts/change_request.md`) · gate rules in `core/build_loop.py`.

## Three ways in

| Way | How |
|---|---|
| Control screen | **Change request** button, paste the text or **Attach PDF** (its text fills the box to check first) |
| Command line | `python factory.py change <run-id> --text "..."` or `--file cr.md` / `--file cr.pdf` |
| Drop a file | save a `.md`, `.txt` or `.pdf` in the factory's `change-requests/` folder; the running factory picks it up and renames it `*.done` |

**PDFs** (`core/pdf_input.py`): the text is read locally (0 tokens) and the change becomes `cr-N.md` as if pasted; the
original is kept as `cr-N.pdf` (command line, drop folder). Typed PDFs only: a scanned, password-protected, damaged or
too big PDF (10 MB / 50 pages) is refused with a message. A dropped one is renamed `*.failed` and shown as a notice;
the run goes on. Tables come through as lines of text; images are ignored. The same works for the problem statement
(`run --spec problem.pdf`, **Attach PDF** in the Start window).

A change request is **organizer input**: logged as `change_request`, counted on its own ("Change requests handled
1/1"), **never as a human intervention**.

## When the factory looks for changes

Between phases, **between tasks**, and **between attempts** of a task. It never interrupts a running model call
(that would waste the tokens already spent). The check is a folder listing: it costs nothing.

## Strategy: fewest tokens first

One model call per batch of pending changes (~1.5-2.5K tokens) returns an **edit plan**. The factory checks every
operation against the real task states before applying it.

| # | When / what it touches | What happens | Extra tokens |
|---|---|---|---|
| 1 | before requirements are written | added to the problem statement | 0 |
| 2 | before the plan exists | new criteria only; the planner plans everything once | ~1.5K |
| 3 | a task not started yet | **edit** that task: its tests are not written yet | ~1.5K |
| 4 | a task no longer needed | **drop** it (status `dropped`) | ~1.5K, saves a whole task |
| 5 | the task being built | between attempts: edit it, rewrite only its tests, try again (one extra attempt if it was the last) | ~1.5K + tests |
| 6 | a finished task | **add** a change task; tests of replaced criteria are **retired**; it may update the existing test files the change names (`update_tests`) | ~1.5K + one task |
| 7 | something new | add a task, or edit the nearest waiting task | ~1.5K (+ one task) |
| 8 | during integration / delivery | finish them (no tokens), then reopen | 0 |
| 9 | after the run finished | **reopen**: build, integration and delivery again | as 6-7 |
| 10 | several changes at once | one call for all | ~2K |
| 11 | already satisfied | summary only, no tasks | ~1.5K |
| 12 | little time left | change tasks are built **next**, before other waiting tasks | - |

Safety checks by the factory (not the model): an edit or drop of a task that already started becomes an added
task; finished work is never undone; every new criterion is given to some task.

## Old tests, new behaviour

- A **replaced** criterion is marked superseded (struck through in `requirements.md`). Tests named
  `test_ac_<n>_...` for it are **retired**: they no longer count as regressions or failures, and are left out of
  the final numbers.
- In an existing repo the builder may **never** change the project's existing test files: after every attempt
  they are restored from the task's start. The only exception is the files a change task lists in
  `update_tests` (tests that check the replaced behaviour).

## For the judges

`SUMMARY.md` has a **Change requests** table (received, applied, delivered, minutes, tasks, dropped, new and
replaced criteria) and tasks show "(change 1)". `docs/changes.md` explains each one. The dashboard shows the
events as they happen.

## Time: deadline option

The contest run window is 2:30-4:30. Start with **Deadline** `16:20` (form) or `--option deadline=16:20`: an
absolute end time, so a run reopened by a change keeps it. The factory stops starting tasks and attempts
`reserve_minutes` (6) before the end, so integration and the report always happen; if time runs out the phases
before integration are skipped, not the report.

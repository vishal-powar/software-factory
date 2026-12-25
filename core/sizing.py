"""Right-sized tasks (plan item 15). Final run fc61: task 1 joined an algorithm and an endpoint and was too big for
the builder's 2,000-token reply; the 9baa run's prompts were too big for every Groq model.

- split_big(): after the plan, a task with more than max_criteria criteria (the planner's rule; the "criteria not in
  any task" repair can break it) becomes several tasks with the same files, in order.
- split_task(): before a task's tests are written, when even the builder's smallest prompt fits no model, the task is
  cut in two by criteria; the second half runs right after it.
"""
from __future__ import annotations

import re

from core import state as st


def split_big(tasks: list[st.Task], max_criteria: int = 3) -> tuple[list[st.Task], int]:
    out: list[tuple[int, st.Task]] = []          # (old id, task)
    split = 0
    for t in tasks:
        if len(t.criteria) <= max_criteria:
            out.append((t.id, t))
            continue
        split += 1
        chunks = [t.criteria[i:i + max_criteria] for i in range(0, len(t.criteria), max_criteria)]
        for n, c in enumerate(chunks, start=1):
            out.append((t.id, t.model_copy(update={"criteria": c,
                                                   "title": f"{t.title} (part {n}/{len(chunks)})"[:160]})))
    last: dict[int, int] = {}                    # old id -> new id of its last part (that part finishes it)
    for i, (old, t) in enumerate(out, start=1):
        last[old] = i
    for i, (old, t) in enumerate(out, start=1):
        t.id = i
        t.depends_on = sorted({last[d] for d in t.depends_on if d in last and last[d] < i})
        t.soft_depends_on = sorted({last[d] for d in t.soft_depends_on if d in last and last[d] < i})
    return [t for _, t in out], split


def split_task(tasks: list[st.Task], task: st.Task) -> st.Task | None:
    """Cut task in two by criteria; the new task goes right after it. None when it has a single criterion."""
    if len(task.criteria) < 2:
        return None
    half = (len(task.criteria) + 1) // 2
    rest = task.criteria[half:]
    task.criteria = task.criteria[:half]
    new = task.model_copy(update={"id": max(t.id for t in tasks) + 1, "criteria": rest, "status": "waiting",
                                  "attempts": 0, "title": f"{task.title} (rest)"[:160]})
    tasks.insert(tasks.index(task) + 1, new)
    for t in tasks:                              # who needed the whole task needs its rest too
        if task.id in t.depends_on and t is not new:
            t.depends_on = sorted(set(t.depends_on) | {new.id})
    return new


def _creates(t: st.Task, exists) -> set[str]:
    return {f for f in t.files if not exists(t.part, f)}


def verify_deps(tasks: list[st.Task], exists, has_contract: bool) -> list[str]:
    """Keep a planner's dependency only when it is real; returns one note per change (rerun 041f, 14 Dec: every task
    listed all earlier ones, task 1 failed and the five others were skipped without a try).
    - Same part, sharing a file or using a file the earlier task creates: HARD (order matters; it is skipped when
      the earlier task fails).
    - Another part (a screen on an endpoint): SOFT when an API contract defines the endpoints: the screen is built
      and tested against the contract even if the endpoint task fails. Without a contract it stays hard.
    - Same part, nothing shared: not a real dependency (the planner's guess); dropped.
    exists(part, file) -> bool: does the file exist in that part before the run."""
    by_id = {t.id: t for t in tasks}
    notes = []
    for t in tasks:
        hard, soft, dropped = [], [], []
        mine = set(t.files)
        for d in t.depends_on:
            pre = by_id.get(d)
            if pre is None:
                continue
            if pre.part != t.part:
                (soft if has_contract else hard).append(d)
            elif mine & set(pre.files) or mine & _creates(pre, exists):
                hard.append(d)
            else:
                dropped.append(d)
        if soft or dropped:
            bits = ([f"{', '.join(map(str, soft))} soft (another part; built against the API contract)"] if soft else []) \
                + ([f"{', '.join(map(str, dropped))} dropped (no shared files)"] if dropped else [])
            notes.append(f"task {t.id}: needs {', '.join(map(str, hard)) or 'nothing'}; " + "; ".join(bits))
        t.depends_on, t.soft_depends_on = sorted(hard), sorted(set(t.soft_depends_on) | set(soft))
    return notes


def one_task_each(tasks: list[st.Task], c: dict) -> list[str]:
    """A criterion stays in one task of each part; returns one note per change (rerun 309a: "approve" was also a
    criterion of the generate task, whose tests then asked for an endpoint of the next one). The task that builds the
    endpoint of its API behaviour (contract `c`) keeps it, else the last one: only then is all of it built. A task is
    never left without a criterion, or it would get no tests."""
    from core import contract
    notes = []
    live = [t for t in tasks if t.status != "dropped"]
    for part in dict.fromkeys(t.part for t in live):
        mine = [t for t in live if t.part == part]
        for ac in dict.fromkeys(a for t in mine for a in t.criteria):
            have = [t for t in mine if ac in t.criteria]
            if len(have) < 2:
                continue
            by = contract.builders(c, str((c.get("api_criteria") or {}).get(ac, "")))
            keep = ([t for t in have if t.id in by] or have)[-1]
            for t in have:
                if t is keep:
                    continue
                if len(t.criteria) == 1:
                    notes.append(f"{ac} stays in task {t.id} as well as in task {keep.id}: it is its only criterion")
                    continue
                t.criteria = [a for a in t.criteria if a != ac]
                notes.append(f"{ac} taken out of task {t.id}: task {keep.id} "
                             + ("builds its endpoint" if keep.id in by else "is the last one that works on it"))
    return notes


def soft_deps(tasks: list[st.Task], c: dict, text: dict[str, str]) -> list[str]:
    """A soft dependency on the task whose endpoint this one needs, by the contract `c`: its criteria (`text`: id ->
    text) or title name the endpoint, or its own endpoint answers 409 without what that endpoint makes ("409 no plan to
    approve", POST .../auto-plan: rerun 309a, nobody told the approve task). The task's prompts then hold that endpoint.
    Soft, so a match by words that is wrong costs a few lines of prompt and never blocks a task."""
    from core import contract
    from core.test_review import state_errors
    ac, notes = c.get("api_criteria") or {}, []
    live = [t for t in tasks if t.status != "dropped"]
    for t in live:
        api = " ".join(str(ac.get(k, "")) for k in t.criteria)
        # a route in the API text counts whole (builders): the words of /reminder/send also name /reminder
        said = " ".join([t.title, re.sub(r"/\S+", " ", api)] + [str(text.get(k, "")) for k in t.criteria])
        own = {"endpoints": [e for e in c.get("endpoints") or [] if contract.task_of(e) == t.id]}
        states = [error for _, error in state_errors(own)]
        by = contract.builders(c, api)
        why: dict[int, str] = {}
        for e in c.get("endpoints") or []:
            d, call = contract.task_of(e), f"{e.get('method')} {e.get('path')}"
            if d == t.id or d not in {x.id for x in live} or d in why or d in [*t.depends_on, *t.soft_depends_on]:
                continue
            if d in by or contract.named_in(e.get("path", ""), said):
                why[d] = f"uses {call}"
            elif str(e.get("method", "")).upper() != "GET":
                makes = {w for w in contract.last_part(e.get("path", "")).split() if len(w) > 2}
                if error := next((x for x in states if makes & set(contract.words(x).split())), None):
                    why[d] = f"\"{error}\": {call} may make it"
        t.soft_depends_on = sorted({*t.soft_depends_on, *why})
        notes += [f"task {t.id}: soft on task {d} ({w})" for d, w in why.items()]
    return notes


def blocked_by(tasks: list[st.Task], task: st.Task) -> list[int]:
    """Dependencies that ended without working code (stuck or dropped)."""
    by_id = {t.id: t for t in tasks}
    return [d for d in task.depends_on if d in by_id and by_id[d].status in ("stuck", "dropped")]

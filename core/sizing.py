"""Right-sized tasks (plan item 15). Final run fc61: task 1 joined an algorithm and an endpoint and was too big for
the builder's 2,000-token reply; the 9baa run's prompts were too big for every Groq model.

- split_big(): after the plan, a task with more than max_criteria criteria (the planner's rule; the "criteria not in
  any task" repair can break it) becomes several tasks with the same files, in order.
- split_task(): before a task's tests are written, when even the builder's smallest prompt fits no model, the task is
  cut in two by criteria; the second half runs right after it.
"""
from __future__ import annotations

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


def blocked_by(tasks: list[st.Task], task: st.Task) -> list[int]:
    """Dependencies that ended without working code (stuck or dropped)."""
    by_id = {t.id: t for t in tasks}
    return [d for d in task.depends_on if d in by_id and by_id[d].status in ("stuck", "dropped")]

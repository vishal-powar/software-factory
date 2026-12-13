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
    out: list[st.Task] = []
    split = 0
    for t in tasks:
        if len(t.criteria) <= max_criteria:
            out.append(t)
            continue
        split += 1
        chunks = [t.criteria[i:i + max_criteria] for i in range(0, len(t.criteria), max_criteria)]
        for n, c in enumerate(chunks, start=1):
            out.append(t.model_copy(update={"criteria": c, "title": f"{t.title} (part {n}/{len(chunks)})"[:160]}))
    for i, t in enumerate(out, start=1):
        t.id = i
    return out, split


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
    return new

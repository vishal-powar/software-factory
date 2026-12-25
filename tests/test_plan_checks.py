"""P1.4: plan checks without a model. Rerun 309a (23 Dec): AC-8 (approve) was in the generate task and in the approve
task, and nothing told the approve task that it needs a generated plan (409 without one)."""
from types import SimpleNamespace

from core import contract, sizing
from core import state as st

SEND, DRAFT = "/invoices/:id/reminder/send", "/invoices/:id/reminder"
C = {"endpoints": [{"task": 1, "method": "POST", "path": DRAFT, "errors": "404 no invoice"},
                   {"task": "2", "method": "POST", "path": SEND, "errors": "404 no invoice; 409 no reminder to deliver"}],
     "api_criteria": {"AC-1": f"POST {DRAFT} returns 201", "AC-2": f"POST {SEND} returns 200."}}
TEXT = {"AC-1": "A note is saved", "AC-2": "It goes out", "AC-3": "A list is shown", "AC-4": 'A "Send" button is shown',
        "AC-5": "A total is shown"}


def _t(i, part, criteria, title="t", **k):
    return st.Task(id=i, title=title, part=part, criteria=criteria, files=[f"f{i}"], **k)


def _crit(tasks):
    return [t.criteria for t in tasks]


def test_the_task_that_builds_the_endpoint_keeps_the_criterion():
    # 309a: the longer path contains the shorter one; only the exact route counts
    tasks = [_t(1, "backend", ["AC-1", "AC-2"]), _t(2, "backend", ["AC-1", "AC-2"])]
    notes = sizing.one_task_each(tasks, C)
    assert _crit(tasks) == [["AC-1"], ["AC-2"]] and len(notes) == 2
    assert "AC-2" in " ".join(notes) and "task 2" in " ".join(notes)


def test_without_a_route_the_last_task_keeps_it():
    # the last one that works on it is the first that can finish it
    tasks = [_t(3, "frontend", ["AC-3", "AC-4"]), _t(4, "frontend", ["AC-4", "AC-5"])]
    sizing.one_task_each(tasks, C)
    assert _crit(tasks) == [["AC-3"], ["AC-4", "AC-5"]]
    tasks = [_t(3, "frontend", ["AC-3", "AC-4"]), _t(4, "frontend", ["AC-4", "AC-5"])]
    sizing.one_task_each(tasks, {})
    assert _crit(tasks) == [["AC-3"], ["AC-4", "AC-5"]]


def test_both_parts_may_have_it_and_dropped_tasks_do_not_count():
    tasks = [_t(1, "backend", ["AC-1", "AC-2"]), _t(2, "frontend", ["AC-1", "AC-2"]),
             _t(3, "frontend", ["AC-2"], status="dropped")]
    assert sizing.one_task_each(tasks, {}) == [] and _crit(tasks) == [["AC-1", "AC-2"]] * 2 + [["AC-2"]]


def test_no_task_is_left_without_a_criterion():
    # an algorithm and its endpoint share the only criterion: without one the algorithm would get no tests
    tasks = [_t(1, "backend", ["AC-3"]), _t(2, "backend", ["AC-3"])]
    notes = sizing.one_task_each(tasks, C)
    assert _crit(tasks) == [["AC-3"], ["AC-3"]] and "only criterion" in notes[0]


def test_a_task_that_uses_another_tasks_endpoint_depends_on_it_softly():
    tasks = [_t(1, "backend", ["AC-1"]), _t(2, "backend", ["AC-2"]),
             _t(3, "frontend", ["AC-4"]),                       # "Send": the last part of the path
             _t(4, "frontend", ["AC-1"]),                       # its API behaviour names the route
             _t(5, "frontend", ["AC-3"]), _t(6, "backend", ["AC-3"])]
    notes = sizing.soft_deps(tasks, C, TEXT)
    assert [t.soft_depends_on for t in tasks] == [[], [1], [2], [1], [], []]        # 2: "409 no reminder to deliver"
    assert all(t.depends_on == [] for t in tasks) and len(notes) == 3 and "409" in notes[0]


def test_what_is_already_a_dependency_is_not_said_again():
    tasks = [_t(1, "backend", ["AC-1"]), _t(2, "backend", ["AC-2"], depends_on=[1]),
             _t(3, "frontend", ["AC-4"], soft_depends_on=[2])]
    assert sizing.soft_deps(tasks, C, TEXT) == []
    assert tasks[1].soft_depends_on == [] and tasks[2].soft_depends_on == [2]
    assert sizing.soft_deps([_t(1, "backend", ["AC-1"])], {}, TEXT) == []


def test_a_soft_dependency_brings_the_endpoint_into_the_tasks_contract():
    tasks = [_t(1, "backend", ["AC-1"]), _t(2, "backend", ["AC-2"])]
    paths = lambda: [e["path"] for e in contract.for_task(C, SimpleNamespace(**tasks[1].model_dump()))["endpoints"]]
    before = paths()
    sizing.soft_deps(tasks, C, TEXT)
    assert SEND in before and paths() == [DRAFT, SEND]

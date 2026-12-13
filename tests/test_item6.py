"""Item 6 (13 Dec): partial tasks' failing tests are known-failing, the start-of-build judge, parking and the
end-of-run pass."""
import json
from types import SimpleNamespace


class _Log:
    def __init__(self):
        self.events = []

    def emit(self, t, **k):
        self.events.append((t, k))


def _sup(tmp_path, extra=None):
    rd = tmp_path / "run"
    (rd / "docs").mkdir(parents=True, exist_ok=True)
    (rd / "docs" / "requirements.json").write_text(json.dumps({"criteria": [{"id": "AC-1", "text": "x"}]}),
                                                   encoding="utf-8")
    sup = SimpleNamespace(rd=rd, log=_Log(), run_id="r-test", existing_repo=True,
                          state=SimpleNamespace(extra=extra or {}, tasks=[], baseline_tests=[]))
    sup.read_json = lambda name: json.loads((rd / "docs" / name).read_text(encoding="utf-8"))
    return sup


# ---------------------------------------------------------------- part 1: known failing
def test_known_failing_tests_do_not_block_later_tasks(monkeypatch, tmp_path):
    from core import build_loop
    from tools.runner import StepResult
    results = {"test/task_1.test.ts::a": False, "test/task_2.test.ts::b": True}
    monkeypatch.setattr(build_loop, "run_step", lambda pdir, prof, step, *a: StepResult(
        ok=step != "test", tests=dict(results) if step == "test" else {}))
    sup = _sup(tmp_path)
    ok, info, _ = build_loop._gate(sup, "backend", tmp_path, {"test": "x"})
    assert not ok and info["failing"] == 1                     # task 1's test fails task 2's gate ...
    build_loop.mark_known_failing(sup, "backend", 1, info["failing_all"])
    ok, info, _ = build_loop._gate(sup, "backend", tmp_path, {"test": "x"})
    assert ok and info["failing"] == 0                         # ... until it is marked known-failing
    assert sup.state.extra["known_failing_task"] == {"backend:test/task_1.test.ts::a": 1}

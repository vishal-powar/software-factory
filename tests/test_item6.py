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


# ---------------------------------------------------------------- part 2: the Test Judge before the build
def test_judge_verdicts_are_normalised(monkeypatch, tmp_path):
    from core import test_review
    import agents.base as base
    seen = {}
    monkeypatch.setattr(base, "run_agent", lambda name, v, **k: seen.update(v) or {"tests": [
        {"file": "t.test.ts", "test": "a", "criterion": "AC-1", "verdict": "WRONG_CALL", "evidence": "no such route"},
        {"file": "t.test.ts", "test": "b", "verdict": "looks odd"}, "junk"]})
    sup = _sup(tmp_path)
    out = test_review.judge(sup, SimpleNamespace(id=1, files=[]), [{"id": "AC-1", "text": "x"}], {"t.test.ts": "it()"})
    assert [v["verdict"] for v in out] == ["wrong_call", "unclear"]
    assert seen["contract"] == "(none)" and "t.test.ts" in seen["tests"]


def test_judge_feedback_is_grouped_with_fixed_instructions():
    from core import test_review
    fb = test_review.feedback([
        {"file": "a.ts", "test": "x", "criterion": "AC-1", "verdict": "over_specified", "evidence": "exact message"},
        {"file": "a.ts", "test": "y", "criterion": "AC-2", "verdict": "wrong_call", "evidence": "GET /terminals"}])
    assert fb.index("wrong_call ->") < fb.index("over_specified ->")
    assert test_review.INSTRUCT["over_specified"] in fb and "keep every other test" in fb


def _writer(monkeypatch, tmp_path, verdicts_by_round):
    from core import build_loop, test_review
    calls = {"writer": 0, "feedback": []}

    def fake_write(*a, **k):
        calls["writer"] += 1
        calls["feedback"].append(k.get("feedback"))
        return {"visible": [{"path": "x", "content": "def test_ac_1_x():\n    assert True\n"}], "held_back": []}
    monkeypatch.setattr(build_loop, "write_tests", fake_write)
    monkeypatch.setattr(build_loop, "_check_tests", lambda *a, **k: None)
    monkeypatch.setattr(build_loop, "_bad_calls", lambda *a, **k: [])
    monkeypatch.setattr(build_loop, "_pre_build_results",
                        lambda pdir, prof, files: {f"{files[0]}::test_ac_1_x": False} if files else {})
    monkeypatch.setattr(build_loop, "run_step", lambda *a, **k: build_loop.StepResult(ok=True))
    monkeypatch.setattr(build_loop.git, "commit", lambda *a, **k: None)
    rounds = iter(verdicts_by_round)
    monkeypatch.setattr(test_review, "review", lambda *a, **k: next(rounds))
    pdir = tmp_path / "ws"
    pdir.mkdir()
    prof = {"test_one": "x", "new_test": "tests/test_task_{id}{n}.py", "held_back": False}
    sup = _sup(tmp_path)
    from core import state as st
    task = st.Task(id=1, title="t", criteria=["AC-1"], files=["app/x.py"], part="backend")
    files = build_loop._write_task_tests(sup, pdir, pdir, prof, task, [{"id": "AC-1", "text": "x"}], "")
    return files, calls, sup, pdir


V = {"file": "tests/test_task_1.py", "test": "test_ac_1_x", "criterion": "AC-1", "evidence": "e"}


def test_judged_fair_after_one_rewrite_is_kept(monkeypatch, tmp_path):
    files, calls, sup, _ = _writer(monkeypatch, tmp_path, [[{**V, "verdict": "over_specified"}], []])
    assert calls["writer"] == 2 and "over_specified ->" in calls["feedback"][1] and files == ["tests/test_task_1.py"]


def test_still_wrong_after_one_rewrite_is_dropped_and_parked(monkeypatch, tmp_path):
    wrong = [{**V, "verdict": "wrong_call"}]
    files, calls, sup, pdir = _writer(monkeypatch, tmp_path, [wrong, wrong])
    assert calls["writer"] == 2 and files == [] and not (pdir / "tests/test_task_1.py").exists()
    parked = sup.rd / "pending_tests" / "backend" / "tests__test_task_1.py"
    assert parked.exists() and "wrong_call" in (sup.rd / "pending_tests" / "backend" /
                                                 "tests__test_task_1.py.why.md").read_text(encoding="utf-8")
    assert len(sup.state.extra["test_verdicts"]["backend:tests/test_task_1.py"]) == 2


def test_still_weak_after_one_rewrite_is_kept_with_a_note(monkeypatch, tmp_path):
    weak = [{**V, "verdict": "weak"}]
    files, calls, sup, _ = _writer(monkeypatch, tmp_path, [weak, weak])
    assert files == ["tests/test_task_1.py"] and calls["writer"] == 2
    assert any("kept with a note" in d.get("what", "") for t, d in sup.log.events)

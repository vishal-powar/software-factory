"""Item 6 (13 Dec): partial tasks' failing tests are known-failing, the start-of-build judge, parking and the
end-of-run pass."""
import json
from types import SimpleNamespace

import pytest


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
    out = test_review.judge(sup, SimpleNamespace(id=1, files=[], title="t", criteria=[]), [{"id": "AC-1", "text": "x"}], {"t.test.ts": "it()"})
    assert [v["verdict"] for v in out] == ["wrong_call", "unclear"]
    assert seen["contract"] == "(none)" and "t.test.ts" in seen["tests"]


def _contract_review(monkeypatch, tmp_path, checks=(), part="backend", errors="400 bad note; 409 no draft; 404 not found"):
    """(verdicts, {agent: what it was given}) of the review of one test against a made-up contract."""
    from core import build_loop, test_context, test_review
    import agents.base as base
    seen = {}

    def agent(name, v, **k):
        seen[name] = v
        return {"checks": list(checks)} if name == "test_state" else {"tests": []}
    monkeypatch.setattr(base, "run_agent", agent)
    monkeypatch.setattr(test_context, "route_index", lambda *a, **k: "GET /invoices")
    monkeypatch.setattr(build_loop, "_test_helpers", lambda *a, **k: "")
    sup = _sup(tmp_path)
    (sup.rd / "docs" / "contract.json").write_text(json.dumps({"endpoints": [
        {"task": 1, "method": "POST", "path": "/invoices/:id/send", "response": "200", "errors": errors},
        {"task": 7, "method": "GET", "path": "/ports", "errors": "409 port closed"},
        {"task": 8, "method": "POST", "path": "/drafts", "request": "{note:string}"}]}))
    (tmp_path / "t.test.ts").write_text('it("sends the draft", () => {})')
    task = SimpleNamespace(id=1, files=[], title="send an invoice", criteria=["AC-1"], part=part)
    return test_review.review(sup, task, [{"id": "AC-1", "text": "x"}], tmp_path, ["t.test.ts"]), seen


def test_the_judge_gets_the_tasks_contract_part_and_the_planned_routes(monkeypatch, tmp_path):
    # rerun 309a: planned routes were not among the app's, so every verdict was "route not defined", overruled to ok
    _, seen = _contract_review(monkeypatch, tmp_path)
    assert "409 no draft" in seen["test_review"]["contract"] and "/ports" not in seen["test_review"]["contract"]
    assert "GET /invoices" in seen["test_review"]["app"] and "POST /invoices/:id/send" in seen["test_review"]["app"]
    assert seen["test_state"]["errors"] == "- POST /invoices/:id/send: 409 no draft"


CHECK = {"test": "sends the draft", "call": "POST /invoices/:id/send", "error": "409 no draft", "kind": "missing",
         "needs": "a draft", "line": None, "expects": 200}


@pytest.mark.parametrize("change,wrong", [
    ({}, True), ({"expects": "201"}, True),
    ({"expects": 409}, False),                              # it checks the error itself
    ({"line": "await api.post('/drafts')"}, False),         # the test makes the draft
    ({"kind": "already"}, False), ({"expects": None}, False)])
def test_a_success_expected_where_the_contract_says_409_is_wrong(monkeypatch, tmp_path, change, wrong):
    from core import test_review
    found, _ = _contract_review(monkeypatch, tmp_path, [{**CHECK, **change}])
    assert [v["verdict"] for v in found] == (["contradicts"] if wrong else [])
    if wrong:
        fb = test_review.feedback(found)
        assert test_review.INSTRUCT["contradicts"] in fb and "409 no draft" in fb and "a draft" in fb
        # the call that makes the draft is another task's: not named, the writer invented a route (25 Dec)
        assert "POST /drafts {note:string}" in fb and "GET /ports" not in fb and "/invoices/:id/send {" not in fb
        assert "contradicts" in test_review.WRONG           # still so after the rewrite: not a fair baseline


def test_no_state_error_or_a_ui_task_costs_no_call(monkeypatch, tmp_path):
    (tmp_path / "a").mkdir(), (tmp_path / "b").mkdir()
    assert "test_state" not in _contract_review(monkeypatch, tmp_path / "a", errors="404 not found")[1]
    assert "test_state" not in _contract_review(monkeypatch, tmp_path / "b", part="frontend")[1]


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


# ---------------------------------------------------------------- part 3: end-of-run pass
def _end_env(monkeypatch, tmp_path, test_results, bad_calls=(), judge=(), doctor=False, retry_status="unverified",
             time_ok=True):
    import subprocess
    from core import build_loop, state as st, test_review
    from tools.runner import StepResult
    ws = tmp_path / "ws"
    (ws / "test").mkdir(parents=True)
    for c in (["git", "init", "-q", "-b", "main"],):
        subprocess.run(c, cwd=ws, check=True)
    (ws / "test" / "task_1.test.ts").write_text("it('a', () => {})\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=ws, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "partial"], cwd=ws, check=True)
    task = st.Task(id=1, title="t", criteria=["AC-1"], part="backend", status="unverified")
    sup = _sup(tmp_path, {"workspace": str(ws), "part_dirs": {"backend": "."}, "profiles": {"backend": {"test_one": "x"}}})
    sup.state.tasks = [task]
    sup.save = lambda: None
    sup.check_control = lambda: None
    pushed = []
    sup.push_progress = lambda m: pushed.append(m)
    sup.state.green_sha = None
    build_loop.mark_known_failing(sup, "backend", 1, ["test/task_1.test.ts::a"])
    results = iter(test_results)
    monkeypatch.setattr(build_loop, "run_step", lambda *a, **k: StepResult(ok=True, tests=next(results), output="out"))
    monkeypatch.setattr(build_loop, "_bad_calls", lambda *a, **k: list(bad_calls))
    monkeypatch.setattr(test_review, "judge", lambda *a, **k: list(judge))
    calls = {"doctor": 0, "retry": 0}

    def fake_doctor(*a, **k):
        calls["doctor"] += 1
        return doctor
    monkeypatch.setattr(build_loop, "_test_doctor", fake_doctor)

    def fake_build_one(sup_, ws_, t, stack, guard, retry_tests=None, attempts=None):
        calls["retry"] += 1
        assert retry_tests == ["test/task_1.test.ts"] and attempts == 1
        assert not sup_.state.extra["known_failing"]["backend"]          # the retry's gate counts them
        t.status = retry_status
    monkeypatch.setattr(build_loop, "build_one", fake_build_one)
    monkeypatch.setattr(build_loop, "_time_for_attempt", lambda g: time_ok)
    build_loop.end_pass(sup, ws, {"backend": "existing"}, None)
    return task, calls, sup, ws, pushed


FAIL = {"test/task_1.test.ts::a": False}
PASS = {"test/task_1.test.ts::a": True}


def test_end_pass_done_when_tests_pass_now(monkeypatch, tmp_path):
    task, calls, sup, ws, _ = _end_env(monkeypatch, tmp_path, [PASS])
    assert task.status == "done" and calls == {"doctor": 0, "retry": 0}
    assert not sup.state.extra["known_failing"]["backend"]


def test_end_pass_no_evidence_means_the_test_stands(monkeypatch, tmp_path):
    task, calls, sup, ws, _ = _end_env(monkeypatch, tmp_path, [FAIL, FAIL], retry_status="done",
                                       judge=[{"file": "f", "test": "a", "verdict": "wrong_call", "evidence": "e"}])
    assert calls == {"doctor": 0, "retry": 1} and task.status == "done"   # judge not even asked; builder fixed it


def test_end_pass_reopens_a_test_only_when_judge_and_doctor_agree(monkeypatch, tmp_path):
    wrong = [{"file": "test/task_1.test.ts", "test": "a", "verdict": "wrong_call", "evidence": "no route"}]
    task, calls, *_ = _end_env(monkeypatch, tmp_path, [FAIL, PASS], bad_calls=["GET /terminals"], judge=wrong,
                               doctor=True)
    assert task.status == "done" and calls == {"doctor": 1, "retry": 0}


def test_end_pass_judge_says_test_is_fine_so_doctor_is_not_called(monkeypatch, tmp_path):
    ok = [{"file": "test/task_1.test.ts", "test": "a", "verdict": "ok", "evidence": ""}]
    task, calls, *_ = _end_env(monkeypatch, tmp_path, [FAIL, FAIL], bad_calls=["x"], judge=ok)
    assert calls == {"doctor": 0, "retry": 1}


def test_end_pass_parks_what_still_fails(monkeypatch, tmp_path):
    task, calls, sup, ws, pushed = _end_env(monkeypatch, tmp_path, [FAIL, FAIL], retry_status="stuck")
    assert task.status == "unverified" and calls["retry"] == 1
    assert not (ws / "test" / "task_1.test.ts").exists()
    why = (sup.rd / "pending_tests" / "backend" / "test__task_1.test.ts.why.md").read_text(encoding="utf-8")
    assert "Still failing at the end" in why and "test/task_1.test.ts::a" in why
    assert sup.state.green_sha and pushed and not sup.state.extra["known_failing"]["backend"]


def test_end_pass_without_time_parks_without_a_retry(monkeypatch, tmp_path):
    task, calls, sup, ws, _ = _end_env(monkeypatch, tmp_path, [FAIL], time_ok=False)
    assert calls == {"doctor": 0, "retry": 0} and not (ws / "test" / "task_1.test.ts").exists()


# ---------------------------------------------------------------- part 4: the trail shows judged, changed, parked
def test_factory_md_lists_judged_changed_and_parked_tests(tmp_path):
    from core import trail
    sup = _sup(tmp_path, {
        "test_verdicts": {"backend:test/task_1.test.ts": [
            {"file": "test/task_1.test.ts", "test": "a", "verdict": "wrong_call", "evidence": "GET /terminals",
             "round": 1}]},
        "parked_tests": [{"role": "backend", "task": 2, "file": "test/task_2.test.ts", "why": "still failing"}]})
    ev = [{"type": "guard", "ts": "2026-12-13T10:00:00.000Z", "task": 1,
           "data": {"guard": "test doctor", "what": "correction rejected"}},
          {"type": "guard", "ts": "2026-12-13T10:00:00.000Z", "task": 1, "data": {"guard": "lint", "what": "x"}}]
    text = "\n".join(trail.tests_section(sup, ev))
    assert "**wrong_call** before the build: GET /terminals" in text
    assert "[test doctor]: correction rejected" in text and "[lint]" not in text
    assert "`test/task_2.test.ts`: still failing" in text
    assert trail.tests_section(_sup(tmp_path / "x"), [])[-1] == "- No test was judged unfair, changed or parked."


def test_parked_tests_are_copied_where_no_test_runner_finds_them(tmp_path, monkeypatch):
    import subprocess
    from core import trail
    ws = tmp_path / "ws"
    ws.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=ws, check=True)
    sup = _sup(tmp_path)
    sup.state.tasks = []
    d = sup.rd / "pending_tests" / "backend"
    d.mkdir(parents=True)
    (d / "test__task_1.test.ts").write_text("it('a')", encoding="utf-8")
    (d / "test__task_1.test.ts.why.md").write_text("# why", encoding="utf-8")
    monkeypatch.setattr(trail, "factory_md", lambda s: "# FACTORY.md\n")
    trail.commit(sup, ws)
    out = ws / "factory-logs" / "pending-tests" / "backend"
    assert (out / "test__task_1.test.ts.txt").exists() and (out / "test__task_1.test.ts.why.md").exists()
    assert not (out / "test__task_1.test.ts").exists()

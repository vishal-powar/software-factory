"""Fixes from the gap review of 13 Dec (one section per plan item)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest


# ---------------------------------------------------------------- item 1: post-contest safe defaults
def test_push_only_when_asked():
    from core.supervisor import push_requested
    assert push_requested({"push": "yes"}) and push_requested({"push": "TRUE"}) and push_requested({"push": 1})
    assert not push_requested({}) and not push_requested({"push": "no"}) and not push_requested({"push": ""})


def test_target_branch_alone_does_not_push(tmp_path, monkeypatch):
    from core import supervisor
    rd = tmp_path / "r"
    rd.mkdir()
    sup = supervisor.Supervisor.__new__(supervisor.Supervisor)
    sup.rd = rd
    monkeypatch.setattr(supervisor, "config", lambda name: {"delivery": {"target_branch": "main"}})
    assert sup.target_branch() == "main"
    assert not sup.push_enabled()
    (rd / "options.json").write_text(json.dumps({"push": "yes"}), encoding="utf-8")
    assert sup.push_enabled()


def test_contest_config_is_safe_after_the_contest():
    from core.settings import config
    f = config("factory")
    assert not (f.get("delivery") or {}).get("target_branch")
    assert f["budgets"]["run_tokens"] <= 600000


# ---------------------------------------------------------------- item 2: a new test must fail before the build
class _Log:
    def __init__(self):
        self.events = []

    def emit(self, type_, **data):
        self.events.append((type_, data))


def _fake_sup(tmp_path, criteria_text="Generates a plan"):
    from types import SimpleNamespace
    rd = tmp_path / "run"
    (rd / "docs").mkdir(parents=True)
    (rd / "docs" / "requirements.json").write_text(json.dumps(
        {"criteria": [{"id": "AC-1", "text": criteria_text}]}), encoding="utf-8")
    sup = SimpleNamespace(rd=rd, log=_Log(), state=SimpleNamespace(extra={}, tasks=[]))
    sup.read_json = lambda name: json.loads((rd / "docs" / name).read_text(encoding="utf-8"))
    return sup


def _task(**kw):
    from core import state as st
    return st.Task(id=1, title="t", criteria=kw.get("criteria", ["AC-1"]), files=["app/x.py"], part="backend")


def _setup_writer(monkeypatch, tmp_path, pass_before):
    from core import build_loop
    calls = {"writer": 0}

    def fake_write(*a, **k):
        calls["writer"] += 1
        calls["feedback"] = k.get("feedback")
        return {"visible": [{"path": "x", "content": "def test_ac_1_x():\n    assert True\n"}], "held_back": []}
    monkeypatch.setattr(build_loop, "write_tests", fake_write)
    monkeypatch.setattr(build_loop, "_check_tests", lambda *a, **k: None)
    monkeypatch.setattr(build_loop, "_pre_build_results",
                        lambda pdir, prof, files: {f"{files[0]}::test_ac_1_x": pass_before} if files else {})
    monkeypatch.setattr(build_loop, "run_step", lambda *a, **k: build_loop.StepResult(ok=True))
    monkeypatch.setattr(build_loop.git, "commit", lambda *a, **k: None)
    pdir = tmp_path / "ws"
    pdir.mkdir()
    prof = {"test_one": "x", "new_test": "tests/test_task_{id}{n}.py", "held_back": False}
    return build_loop, calls, pdir, prof


def test_tests_passing_before_the_build_go_back_then_are_dropped(monkeypatch, tmp_path):
    build_loop, calls, pdir, prof = _setup_writer(monkeypatch, tmp_path, pass_before=True)
    sup = _fake_sup(tmp_path)
    files = build_loop._write_task_tests(sup, pdir, pdir, prof, _task(), [{"id": "AC-1", "text": "x"}], "")
    assert calls["writer"] == 2 and "ALREADY PASS" in calls["feedback"]
    assert files == [] and not (pdir / "tests/test_task_1.py").exists()
    assert any(t == "guard" and d["guard"] == "tests must fail first" for t, d in sup.log.events)


def test_failing_new_tests_are_kept(monkeypatch, tmp_path):
    build_loop, calls, pdir, prof = _setup_writer(monkeypatch, tmp_path, pass_before=False)
    files = build_loop._write_task_tests(_fake_sup(tmp_path), pdir, pdir, prof, _task(), [{"id": "AC-1", "text": "x"}], "")
    assert calls["writer"] == 1 and files == ["tests/test_task_1.py"]


def test_keep_working_criteria_may_pass_already(monkeypatch, tmp_path):
    build_loop, calls, pdir, prof = _setup_writer(monkeypatch, tmp_path, pass_before=True)
    sup = _fake_sup(tmp_path, criteria_text="Existing API tests continue to pass unchanged")
    files = build_loop._write_task_tests(sup, pdir, pdir, prof, _task(), [{"id": "AC-1", "text": "x"}], "")
    assert calls["writer"] == 1 and files == ["tests/test_task_1.py"]

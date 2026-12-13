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


# ---------------------------------------------------------------- item 3: new tests must run; test config protected
def _git_repo(tmp_path):
    import subprocess
    ws = tmp_path / "repo"
    ws.mkdir()
    for args in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
        subprocess.run(["git", *args], cwd=ws, check=True)
    return ws


def _commit_all(ws, msg="c"):
    import subprocess
    subprocess.run(["git", "add", "-A"], cwd=ws, check=True)
    subprocess.run(["git", "commit", "-q", "-m", msg], cwd=ws, check=True)
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ws, capture_output=True, text=True).stdout.strip()


def test_gate_fails_when_a_new_test_file_runs_nothing(monkeypatch, tmp_path):
    from core import build_loop
    pdir = tmp_path
    (pdir / "test").mkdir()
    (pdir / "test" / "task_1.test.ts").write_text("it('x', () => {})", encoding="utf-8")
    sup = _fake_sup(tmp_path)
    from types import SimpleNamespace
    sup.state = SimpleNamespace(extra={}, baseline_tests=["backend:test/a.test.ts::a"], tasks=[])
    sup.existing_repo = False
    results = {"test/a.test.ts::a": True}               # the new file is missing from the results
    monkeypatch.setattr(build_loop, "run_step", lambda pdir, prof, step, files=None:
                        build_loop.StepResult(ok=True, tests=dict(results), passed=1, total=1))
    ok, info, res = build_loop._gate(sup, "backend", pdir, {"test": "x"}, (), ("test/task_1.test.ts",))
    assert not ok and info["silent_tests"] == ["test/task_1.test.ts"] and "ran NO test" in res.output
    results["test/task_1.test.ts::x"] = True
    ok, info, _ = build_loop._gate(sup, "backend", pdir, {"test": "x"}, (), ("test/task_1.test.ts",))
    assert ok and info["silent_tests"] == []


def test_builder_changes_to_test_config_and_test_scripts_are_undone(tmp_path):
    from core import build_loop
    ws = _git_repo(tmp_path)
    (ws / "vitest.config.ts").write_text("export default { test: { include: ['test/**'] } }\n", encoding="utf-8")
    (ws / "package.json").write_text(json.dumps({"name": "a", "scripts": {"test": "vitest run", "dev": "vite"},
                                                 "dependencies": {}}, indent=2) + "\n", encoding="utf-8")
    base = _commit_all(ws)
    (ws / "vitest.config.ts").write_text("export default { test: { exclude: ['test/task_*'] } }\n", encoding="utf-8")
    (ws / "jest.config.js").write_text("module.exports = {}\n", encoding="utf-8")
    (ws / "package.json").write_text(json.dumps({"name": "a", "scripts": {"test": "echo ok", "dev": "vite --host"},
                                                 "dependencies": {"zod": "^3"}}, indent=2) + "\n", encoding="utf-8")
    sup = _fake_sup(tmp_path)
    build_loop._protect_tests(sup, ws, ws, {}, _task(), base, [])
    assert "include" in (ws / "vitest.config.ts").read_text(encoding="utf-8")
    assert not (ws / "jest.config.js").exists()
    pkg = json.loads((ws / "package.json").read_text(encoding="utf-8"))
    assert pkg["scripts"]["test"] == "vitest run"          # put back
    assert pkg["scripts"]["dev"] == "vite --host" and pkg["dependencies"] == {"zod": "^3"}   # kept


# ---------------------------------------------------------------- item 4: held-back tests get the load check
def test_broken_held_back_tests_are_not_kept(monkeypatch, tmp_path):
    build_loop, calls, pdir, prof = _setup_writer(monkeypatch, tmp_path, pass_before=False)
    prof["held_back"] = True
    monkeypatch.setattr(build_loop, "write_tests", lambda *a, **k: {
        "visible": [{"path": "x", "content": "def test_ac_1_x():\n    assert False\n"}],
        "held_back": [{"path": "a", "content": "GOOD"}, {"path": "b", "content": "BROKEN"}]})

    def check(pdir, prof, files, task_files=None):
        text = (pdir / files[0]).read_text(encoding="utf-8")
        return build_loop.StepResult(ok=False, output="SyntaxError") if "BROKEN" in text else None
    monkeypatch.setattr(build_loop, "_check_tests", check)
    sup = _fake_sup(tmp_path)
    build_loop._write_task_tests(sup, pdir, pdir, prof, _task(), [{"id": "AC-1", "text": "x"}], "")
    kept = sorted(f.read_text(encoding="utf-8") for f in (sup.rd / "held_back" / "backend").glob("*"))
    assert kept == ["GOOD"]
    assert not list((pdir / "tests").glob("heldback_*"))          # the temporary copies are gone
    assert any(d.get("guard") == "held-back tests load" for t, d in sup.log.events)


# ---------------------------------------------------------------- item 5: coverage recorded, not guessed
def test_coverage_from_recorded_test_files(tmp_path):
    from types import SimpleNamespace
    from core import build_loop
    (tmp_path / "test").mkdir()
    for f in ("task_1.test.ts", "task_2.test.ts"):
        (tmp_path / "test" / f).write_text("x", encoding="utf-8")
    sup = SimpleNamespace(state=SimpleNamespace(extra={"test_criteria": {"backend": {
        "test/task_1.test.ts": ["AC-3", "AC-4"], "test/task_2.test.ts": ["AC-11"], "test/gone.test.ts": ["AC-1"]}}}))
    res = build_loop.StepResult(ok=True, tests={"test/task_1.test.ts::plan > works": True,
                                                "test/task_1.test.ts::plan > best": True,
                                                "test/task_2.test.ts::approve": False}, passed=2, total=3)
    got = build_loop._recorded_coverage(sup, "backend", tmp_path, {}, res, ["AC-1", "AC-3", "AC-4", "AC-11"])
    assert got == {"AC-3", "AC-4"}          # task 2's test fails, the missing file counts for nothing

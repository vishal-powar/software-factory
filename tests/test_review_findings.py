"""Fixes from the independent review (11 Dec)."""
import pytest
import json


def test_ai_review_off_even_when_yaml_reads_false():
    from core.build_loop import _ai_mode
    assert _ai_mode({"ai": False}) == "off" and _ai_mode({"ai": "off"}) == "off" and _ai_mode({}) == "off"
    assert _ai_mode({"ai": "advisory"}) == "advisory"
    from core.settings import config
    assert _ai_mode(config("factory")["quality"]["review"]) == "blocking"   # second-model check on (contest)


@pytest.mark.slow    # a whole mock factory run (~1-2 min)
def test_a_crashing_task_does_not_end_the_run_and_the_report_is_written(monkeypatch):
    import os
    os.environ["FACTORY_MOCK_LLM"] = "1"
    from core import build_loop
    from core.supervisor import Supervisor, create_run, run_dir_for
    real = build_loop.build_one

    def flaky(sup, ws, task, stack, guard):
        if task.id == 2:
            raise ValueError("boom")
        return real(sup, ws, task, stack, guard)
    monkeypatch.setattr(build_loop, "build_one", flaky)
    rid = create_run("Build a todo API", None)
    assert Supervisor(rid).run() == "done"
    s = Supervisor(rid).state
    assert next(t for t in s.tasks if t.id == 2).status == "stuck"
    assert (run_dir_for(rid) / "docs" / "SUMMARY.md").exists()


@pytest.mark.slow    # a whole mock factory run (~1-2 min)
def test_report_is_salvaged_after_a_crash(monkeypatch):
    import os
    os.environ["FACTORY_MOCK_LLM"] = "1"
    from core import build_loop
    from core.supervisor import Supervisor, create_run, run_dir_for
    monkeypatch.setattr(build_loop, "build_all", lambda sup: (_ for _ in ()).throw(RuntimeError("all models down")))
    rid = create_run("Build a todo API", None)
    assert Supervisor(rid).run() == "failed"
    assert (run_dir_for(rid) / "docs" / "SUMMARY.md").exists()          # integration + deliver still ran


def test_planner_ids_and_nulls_cannot_crash(monkeypatch):
    import os
    os.environ["FACTORY_MOCK_LLM"] = "1"
    from agents import planning
    from core.supervisor import Supervisor, create_run, run_dir_for
    monkeypatch.setattr(planning, "planner", lambda *a, **k: {"tasks": [
        {"id": "T1", "title": None, "part": None, "criteria": ["AC-1", None], "files": None}]})
    rid = create_run("Build a todo API", None)
    sup = Supervisor(rid)
    for ph in ("intake", "requirements", "architecture"):
        sup.handlers[ph]()
        sup.state.phases_done.append(ph)
    sup.plan()
    t = sup.state.tasks[0]
    assert t.id == 1 and t.title.startswith("Task 1") and t.criteria[0] == "AC-1"
    assert (run_dir_for(rid) / "docs" / "plan.json").exists()


def test_lint_counts_only_errors_on_added_lines(tmp_path):
    import subprocess
    from types import SimpleNamespace

    from core.build_loop import _lint_new_errors_only
    from tools.runner import StepResult
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.js").write_text("var x = 1\n")
    for c in (["git", "init", "-q", "-b", "main"], ["git", "add", "-A"],
              ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "i"]):
        subprocess.run(c, cwd=tmp_path, check=True)
    (tmp_path / "src" / "a.js").write_text("var x = 1\nvar y = 2\n")
    sup = SimpleNamespace(state=SimpleNamespace(extra={"workspace": str(tmp_path)}),
                          log=SimpleNamespace(emit=lambda *a, **k: None))
    old_only = StepResult(ok=False, output="src/a.js:1:1: no-var Unexpected var", ran=True)
    assert _lint_new_errors_only(sup, tmp_path, old_only).ok                 # error on an old line: not ours
    ours = StepResult(ok=False, output="src/a.js:2:1: no-var Unexpected var", ran=True)
    assert not _lint_new_errors_only(sup, tmp_path, ours).ok                 # error on our new line: blocks
    broken = StepResult(ok=False, output="Oops! Something went wrong! ESLint couldn't find a config", ran=True)
    assert _lint_new_errors_only(sup, tmp_path, broken).ok                   # broken lint setup: reported only


def test_npm_install_falls_back_when_ci_fails(tmp_path):
    from core import repo
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": {"express": "4"}}))
    (tmp_path / "package-lock.json").write_text("{}")
    assert "|| npm install" in repo.detect(tmp_path)[0]["profile"]["install"]


def test_jest_install_chain_is_bracketed_for_windows(tmp_path):
    from core import repo
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": {"express": "4"},
                                                       "devDependencies": {"jest": "29", "supertest": "7"}}))
    (tmp_path / "package-lock.json").write_text("{}")
    pr = repo.detect(tmp_path)[0]["profile"]
    assert pr["install"].startswith("(npm ci") and ") && npm install --no-save" in pr["install"]
    assert pr["test_libs"] == ["jest", "supertest"]


def test_node_tests_that_cannot_load_go_back_to_the_test_writer(tmp_path, monkeypatch):
    from core import build_loop
    from tools.runner import StepResult
    monkeypatch.setattr(build_loop, "run_step", lambda pdir, prof, step, files=None: StepResult(
        ok=step != "test_one", output='Error: Failed to resolve import "@testing-library/user-event"', ran=True))
    r = build_loop._check_tests(tmp_path, {"test_one": "npx vitest run {files}"}, ["src/task_1.test.jsx"])
    assert r is not None and not r.ok
    monkeypatch.setattr(build_loop, "run_step", lambda pdir, prof, step, files=None: StepResult(
        ok=step != "test_one", output="AssertionError: expected 1 to be 2", ran=True))       # failing is fine: nothing built yet
    assert build_loop._check_tests(tmp_path, {"test_one": "npx vitest run {files}"}, ["x.test.js"]) is None

"""Existing-repo mode: detection, test file naming, JUnit ids, changed-file lint. No network, no installs."""
import json
import subprocess

from core import repo
from core.build_loop import _test_path
from tools.junit import parse_junit
from tools.runner import run_step


def _git_repo(path):
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=path, check=True)
    subprocess.run(["git", "add", "-A"], cwd=path, check=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"], cwd=path, check=True)


def test_detects_node_monorepo_and_skips_wrapper_root(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({"name": "root", "scripts": {"dev": "x"}}))
    (tmp_path / "api").mkdir()
    (tmp_path / "api" / "package.json").write_text(json.dumps(
        {"dependencies": {"express": "4"}, "devDependencies": {"jest": "29"}, "scripts": {"start": "node s.js"}}))
    (tmp_path / "api" / "tests").mkdir()
    (tmp_path / "api" / "tests" / "a.test.js").write_text("test('x', () => {})")
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "package.json").write_text(json.dumps(
        {"dependencies": {"react": "18"}, "devDependencies": {"vite": "5", "vitest": "2"}, "scripts": {"build": "vite build"}}))
    parts = {p["role"]: p for p in repo.detect(tmp_path)}
    assert set(parts) == {"backend", "frontend"}
    assert parts["backend"]["dir"] == "api" and "jest" in parts["backend"]["profile"]["test"]
    assert parts["backend"]["profile"]["new_test"] == "tests/task_{id}{n}.test.js"
    assert parts["frontend"]["dir"] == "web" and "vitest" in parts["frontend"]["profile"]["test"]
    assert parts["frontend"]["profile"]["run_local"].startswith("npx vite")


def test_detects_python_fastapi_with_src_layout(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[project]\nname="x"\n[project.optional-dependencies]\ndev = ["pytest"]\n')
    (tmp_path / "src" / "svc").mkdir(parents=True)
    (tmp_path / "src" / "svc" / "main.py").write_text('from fastapi import FastAPI\napi = FastAPI()\n@api.get("/health")\ndef h(): ...\n')
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_main.py").write_text("def test_x():\n    assert True\n")
    p = repo.detect(tmp_path)[0]["profile"]
    assert p["run_local"].startswith("{python} -m uvicorn svc.main:api --app-dir src")
    assert p["health"] == "/health"
    assert '-e ".[dev]"' in p["install"] and "pytest ruff" in p["install"]
    assert "--select E9" in p["lint"]                      # no ruff config of their own: only real errors
    assert p["new_test"] == "tests/test_task_{id}{n}.py"


def test_java_test_file_is_named_after_its_class():
    prof = {"new_test": "src/test/java/com/acme/Task{id}{n}Test.java"}
    assert _test_path(prof, 2, 1, "public class OrdersTest {}") == "src/test/java/com/acme/OrdersTest.java"
    assert _test_path({"new_test": "tests/test_task_{id}{n}.py"}, 4, 2, "") == "tests/test_task_4_2.py"
    assert _test_path({"new_test": "src/task_{id}{n}.test.ts"}, 1, 1, "", prefix="heldback_") == \
        "src/heldback_task_1.test.ts"


def test_junit_ids_keep_js_paths_and_convert_pytest_modules(tmp_path):
    x = tmp_path / "j.xml"
    x.write_text('<testsuites><testsuite><testcase classname="src/a.test.js" name="t1"/>'
                 '<testcase classname="tests.test_b" name="t2"><failure/></testcase></testsuite></testsuites>')
    assert parse_junit(x) == {"src/a.test.js::t1": True, "tests/test_b.py::t2": False}


def test_lint_runs_only_on_changed_files(tmp_path):
    (tmp_path / "old.py").write_text("import os\n")         # old problem: must not fail our gate
    _git_repo(tmp_path)
    prof = {"lint": "git diff --stat {changed_py}"}
    assert run_step(tmp_path, prof, "lint").ran is False   # nothing changed: lint skipped
    (tmp_path / "new.py").write_text("x = 1\n")
    r = run_step(tmp_path, prof, "lint")
    assert r.ran and r.ok


def test_exit_code_results_count_the_suite_as_one_test(tmp_path):
    prof = {"test": "git --version", "results": "exit"}
    r = run_step(tmp_path, prof, "test")
    assert r.tests == {"(whole test suite)": True} and r.total == 1


def test_prepare_clones_on_a_branch_and_leaves_original_alone(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.txt").write_text("hi")
    _git_repo(src)
    ws = tmp_path / "ws"
    facts = repo.prepare(str(src), ws, "r-1")
    assert facts["branch"] == "factory/r-1" and (ws / "a.txt").exists()
    (ws / "b.txt").write_text("new")
    assert not (src / "b.txt").exists()
    assert ".venv/" in (ws / ".git" / "info" / "exclude").read_text()


def test_change_request_api_saves_and_counts_as_input_not_intervention(tmp_path, monkeypatch):
    import os
    os.environ["FACTORY_MOCK_LLM"] = "1"
    from core import changes
    from core.metrics import compute
    from core.events import read_events
    from core.supervisor import Supervisor, create_run, run_dir_for
    rid = create_run("Build a todo API", None)
    rd = run_dir_for(rid)
    assert Supervisor(rid).run() == "done"
    changes.submit(rd, "Users must be able to filter todos by done status.")
    assert changes.reopen_if_finished(rd)
    assert Supervisor(rid).run() == "done"
    m = compute(read_events(rd))
    assert m["change_requests"] == 1 and m["changes_applied"] == 1 and m["human_interventions"] == 0
    assert (rd / "docs" / "changes.md").exists()


# ---------------------------------------------------------------- change-request strategy
def _planned_run(monkeypatch, statuses, current=None):
    """A run that is in the build phase with tasks in the given statuses (no model calls)."""
    import os
    os.environ["FACTORY_MOCK_LLM"] = "1"
    from core import state as st
    from core.supervisor import Supervisor, create_run, run_dir_for
    rid = create_run("Build a todo API", None)
    rd = run_dir_for(rid)
    (rd / "docs" / "requirements.json").write_text(json.dumps({"title": "Todos", "criteria": [
        {"id": f"AC-{i}", "text": f"criterion {i}"} for i in range(1, 5)]}))
    sup = Supervisor(rid)
    sup.state.phases_done = ["intake", "requirements", "architecture", "scaffold", "plan"]
    sup.state.phase = "build"
    sup.state.extra["parts"] = {"backend": "python-fastapi"}
    sup.state.tasks = [st.Task(id=i, title=f"t{i}", criteria=[f"AC-{i}"], status=s)
                       for i, s in enumerate(statuses, start=1)]
    sup.state.current_task = current
    sup.save()
    return sup, rd


def _reply(monkeypatch, out):
    from core import changes
    monkeypatch.setattr(changes, "run_agent", lambda *a, **k: out)


def test_change_edits_waiting_task_drops_unneeded_and_adds_next(monkeypatch):
    from core import changes
    sup, rd = _planned_run(monkeypatch, ["done", "building", "waiting", "waiting"], current=2)
    _reply(monkeypatch, {"summary": "s", "new_criteria": [{"id": "N1", "text": "filter"}, {"id": "N2", "text": "x"}],
                         "replaced": ["AC-1"],
                         "ops": [{"op": "amend", "task": 3, "add_criteria": ["N1"]},
                                 {"op": "drop", "task": 4, "why": "not needed"},
                                 {"op": "drop", "task": 1, "why": "already done: must be ignored"},
                                 {"op": "add", "title": "Change login", "criteria": ["N2"],
                                  "update_tests": ["tests/test_login.py"]}]})
    changes.submit(rd, "change it")
    assert changes.apply_pending(sup) == 1
    by_id = {t.id: t for t in sup.state.tasks}
    assert "AC-5" in by_id[3].criteria and by_id[3].changes == [1]           # edited for free
    assert by_id[4].status == "dropped"
    assert by_id[1].status == "done"                                          # finished work is never touched
    order = [t.id for t in sup.state.tasks]
    assert order.index(5) == order.index(2) + 1                               # change task goes NEXT
    assert by_id[5].criteria == ["AC-6"] and by_id[5].update_tests == ["tests/test_login.py"]
    reqs = json.loads((rd / "docs" / "requirements.json").read_text())
    assert next(c for c in reqs["criteria"] if c["id"] == "AC-1")["superseded_by"]


def test_change_amend_of_finished_task_becomes_a_new_task(monkeypatch):
    from core import changes
    sup, rd = _planned_run(monkeypatch, ["done", "done"])
    _reply(monkeypatch, {"new_criteria": [{"id": "N1", "text": "max 100 chars"}], "replaced": ["AC-2"],
                         "ops": [{"op": "amend", "task": 2, "add_criteria": ["N1"], "title": "Longer titles"}]})
    changes.submit(rd, "titles may be 100 chars")
    changes.apply_pending(sup)
    new = sup.state.tasks[-1]
    assert new.id == 3 and new.title.startswith("Change 1:") and new.criteria == ["AC-5"]
    assert sup.state.tasks[1].status == "done"


def test_change_before_plan_only_adds_criteria(monkeypatch):
    from core import changes
    sup, rd = _planned_run(monkeypatch, [])
    sup.state.phases_done = ["intake", "requirements"]
    _reply(monkeypatch, {"new_criteria": [{"id": "N1", "text": "export csv"}], "replaced": [],
                         "ops": [{"op": "add", "title": "should be ignored", "criteria": ["N1"]}]})
    changes.submit(rd, "export csv")
    changes.apply_pending(sup)
    assert sup.state.tasks == []                               # the planner will plan it with everything else
    reqs = json.loads((rd / "docs" / "requirements.json").read_text())
    assert reqs["criteria"][-1]["text"] == "export csv"


def test_retired_tests_and_inbox(monkeypatch, tmp_path):
    from core import changes
    assert changes.is_retired("tests/test_task_1.py::test_ac_2_rejects_long", {2})
    assert not changes.is_retired("tests/test_task_1.py::test_ac_12_x", {2})
    sup, rd = _planned_run(monkeypatch, ["waiting"])
    monkeypatch.setattr(changes, "INBOX", tmp_path)
    (tmp_path / "cr.md").write_text("add a search box")
    assert changes.ingest_inbox(rd) == 1 and not (tmp_path / "cr.md").exists()
    assert changes.pending(rd, sup.state) == [1]


def test_deadline_option_sets_an_absolute_end(monkeypatch):
    import time
    from datetime import datetime, timedelta
    from core.supervisor import Supervisor, create_run
    end = (datetime.now() + timedelta(minutes=30)).strftime("%H:%M")
    rid = create_run("x", None, options={"deadline": end})
    left = Supervisor(rid).guard.deadline - time.monotonic()
    assert 25 * 60 < left <= 31 * 60


def test_builder_cannot_change_their_tests_unless_a_change_allows_it(tmp_path):
    from types import SimpleNamespace

    from core import state as st
    from core.build_loop import _protect_tests
    from tools import git
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("old a\n")
    (tmp_path / "tests" / "test_b.py").write_text("old b\n")
    (tmp_path / "app.py").write_text("x = 1\n")
    _git_repo(tmp_path)
    base = git.head(tmp_path)
    for f, txt in (("tests/test_a.py", "weakened"), ("tests/test_b.py", "updated"), ("app.py", "x = 2")):
        (tmp_path / f).write_text(txt)
    sup = SimpleNamespace(existing_repo=True, log=SimpleNamespace(emit=lambda *a, **k: None))
    task = st.Task(id=1, title="t", update_tests=["tests/test_b.py"])
    _protect_tests(sup, tmp_path, tmp_path, {}, task, base, [])
    assert (tmp_path / "tests" / "test_a.py").read_text() == "old a\n"     # restored
    assert (tmp_path / "tests" / "test_b.py").read_text() == "updated"     # allowed by the change request
    assert (tmp_path / "app.py").read_text() == "x = 2"                    # code changes stay


# ---------------------------------------------------------------- reviewer
def test_rule_checks_find_problems_only_in_added_lines(tmp_path):
    from core import review
    (tmp_path / "app.py").write_text("x = 1  # TODO old, not ours\n")
    (tmp_path / "tests").mkdir()
    _git_repo(tmp_path)
    from tools import git
    base = git.head(tmp_path)
    (tmp_path / "app.py").write_text("x = 1  # TODO old, not ours\napi_key = 'abcdefghijklmnop1234'\nprint('dbg')\n")
    (tmp_path / "tests" / "test_x.py").write_text("import pytest\n@pytest.mark.skip\ndef test_a():\n    print('ok')\n")
    found = {(f["rule_id"], f["file"]) for f in review.rule_checks(tmp_path, base)}
    assert ("SF-SEC-01", "app.py") in found                       # secret: blocker
    assert ("SF-QA-01", "tests/test_x.py") in found               # skipped test: blocker
    assert ("SF-CLEAN-02", "app.py") in found                     # debug print in app code
    assert ("SF-CLEAN-02", "tests/test_x.py") not in found        # ... but allowed in tests
    assert not any(r == "SF-CLEAN-01" for r, _ in found)          # the old TODO was not added by us


def test_review_runs_in_mock_run_and_reaches_scorecard():
    import os
    os.environ["FACTORY_MOCK_LLM"] = "1"
    from core.supervisor import Supervisor, create_run, run_dir_for
    rid = create_run("Build a todo API", None)
    assert Supervisor(rid).run() == "done"
    rd = run_dir_for(rid)
    assert (rd / "docs" / "review.md").exists()
    summary = (rd / "docs" / "SUMMARY.md").read_text()
    assert "Code standards" in summary and "AI review" in summary


def test_angular_detection(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({
        "dependencies": {"@angular/core": "22"},
        "devDependencies": {"@angular/cli": "22", "vitest": "5", "karma": "6"}, "scripts": {"test": "ng test"}}))
    (tmp_path / "src" / "app").mkdir(parents=True)
    (tmp_path / "src" / "app" / "app.spec.ts").write_text("describe('x', () => {});")
    p = repo.detect(tmp_path)[0]
    pr = p["profile"]
    assert p["role"] == "frontend" and pr["framework"] == "Angular"
    assert pr["test"] == "npx ng test --watch=false --browsers=ChromeHeadless"   # karma: headless, never watch
    assert pr["new_test"] == "src/app/task_{id}{n}.spec.ts" and pr["results"] == "exit"


def test_sunset_ui_detected_by_package_name(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({
        "dependencies": {"react": "19", "@example/sunset-ui": "1"}, "devDependencies": {"vitest": "2", "vite": "5"}}))
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "App.test.jsx").write_text("it('x', () => {});")
    p = repo.detect(tmp_path)[0]
    pr = p["profile"]
    assert pr["ui_kit"] == "sunset" and pr["ui_kit_pkg"] == "@example/sunset-ui"
    card = repo.conventions(tmp_path, p)
    assert "Sunset UI" in card and 'import from "@example/sunset-ui"' in card
    docs = tmp_path / "node_modules" / "@example" / "sunset-ui" / "agents" / "components"
    docs.mkdir(parents=True)
    for n in ("Button", "Dialog", "Page", "Grid", "Stack", "Table"):
        (docs / f"{n}.md").write_text(n)
    got = repo.sunset_docs(tmp_path, "Add a delete button that opens a dialog", pr["ui_kit_pkg"])
    assert [g.rsplit("/", 1)[-1][:-3] for g in got] == ["Button", "Dialog", "Page", "Grid"]
    (docs.parent / "llms.txt").write_text("rules")
    got = repo.sunset_docs(tmp_path, "Add a delete button", pr["ui_kit_pkg"])
    assert got[0].endswith("agents/llms.txt") and len(got) == 5
    from core import ui_polish
    assert not ui_polish.needs_base_styles(tmp_path, {"react", "@example/sunset-ui"})[0]   # their look wins

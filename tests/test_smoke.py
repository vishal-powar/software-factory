"""`factory.py smoke`: one task of a saved run rebuilt on a side branch of its workspace; the run is left as it was."""
import json
import os
import subprocess
import sys

from core import build_loop, smoke
from core import state as st
from core.settings import ROOT, path_setting


def _git(ws, *a):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *a], cwd=ws, check=True,
                          capture_output=True, text=True).stdout.strip()


def _saved_run(run_id="r-1"):
    """A run whose task 1 wrote its tests, then was reverted (stuck): the tests commit is only in the reflog."""
    ws = path_setting("workspaces") / run_id
    ws.mkdir(parents=True)
    _git(ws, "init", "-q", "-b", "factory/r-1")
    (ws / "app.txt").write_text("old\n")
    _git(ws, "add", "-A"), _git(ws, "commit", "-q", "-m", "start")
    start = _git(ws, "rev-parse", "HEAD")
    (ws / "test_one.txt").write_text("test\n")
    _git(ws, "add", "-A"), _git(ws, "commit", "-q", "-m", "test: Add the thing (AC-1)")
    _git(ws, "reset", "-q", "--hard", start)
    rd = path_setting("runs") / run_id
    rd.mkdir(parents=True)
    s = st.RunState(run_id=run_id, status="stopped", phases_done=["plan"],
                    extra={"workspace": str(ws), "parts": {"backend": "node"},
                           "known_failing": {"backend": ["test_one.txt::a", "other::b"]},
                           "known_failing_task": {"backend:test_one.txt::a": 1, "backend:other::b": 2},
                           "deadline": {"epoch": 1.0, "sig": json.dumps({"deadline": None, "minutes": None,
                                                                          "time_budget": None}, sort_keys=True)}})
    s.tasks = [st.Task(id=1, title="Add the thing", part="backend", status="stuck", stuck_reason="x")]
    st.save(rd, s)
    (rd / "events.jsonl").write_text(json.dumps({"type": "tests_written", "task": 1,
                                                 "data": {"files": ["test_one.txt"]}}) + "\n")
    (rd / "options.json").write_text(json.dumps({"push": "yes"}))
    return rd, ws, start


def test_smoke_builds_from_the_tests_commit_and_restores_the_run(monkeypatch):
    rd, ws, start = _saved_run()
    seen = {}

    def fake_build(sup, ws_, task, stack, guard, retry_tests=None, attempts=None):
        seen.update(files=(ws_ / "test_one.txt").exists(), retry=retry_tests, attempts=attempts,
                    push=sup.push_enabled(), status=task.status, time=guard.time_left() > 600,
                    ignored=sup.state.extra["known_failing"]["backend"])
        (ws_ / "app.txt").write_text("new\n")
        _git(ws_, "commit", "-q", "-am", "task 1")
        (ws_ / "stray.txt").write_text("left by the build\n")
        task.status = "done"
    monkeypatch.setattr(build_loop, "build_one", fake_build)
    lines = []
    assert smoke.run("r-1", 1, out=lines.append) == 0
    assert seen == {"files": True, "retry": ["test_one.txt"], "attempts": 1, "push": False, "status": "waiting",
                    "time": True, "ignored": ["other::b"]}       # the task's own tests count again
    assert any("result: done" in x for x in lines) and any("app.txt" in x for x in lines)
    # the saved run is as it was: its branch, its files, its log
    assert _git(ws, "rev-parse", "--abbrev-ref", "HEAD") == "factory/r-1"
    assert _git(ws, "rev-parse", "HEAD") == start and _git(ws, "status", "--porcelain") == ""
    assert (ws / "app.txt").read_text() == "old\n"
    assert st.load(rd).tasks[0].status == "stuck" and len((rd / "events.jsonl").read_text().splitlines()) == 1
    copy = next(p for p in rd.parent.iterdir() if p.name.startswith("r-1-smoke-1-"))
    assert json.loads((copy / "options.json").read_text())["push"] == "no"
    assert _git(ws, "log", "-1", "--format=%s", f"smoke/{copy.name}") == "task 1"    # the result stays to look at


def test_smoke_refuses_a_dirty_workspace(monkeypatch):
    rd, ws, _ = _saved_run()
    (ws / "app.txt").write_text("someone's edit\n")
    lines = []
    assert smoke.run("r-1", 1, out=lines.append) == 1 and "uncommitted" in lines[0]
    assert (ws / "app.txt").read_text() == "someone's edit\n"


def test_the_cli_prints_text_the_output_cannot_encode():
    """Redirected output is cp1252 on Windows: a thin space in a failing test's output crashed smoke's report."""
    p = subprocess.run([sys.executable, "factory.py", "smoke", "r-\u2009", "1"], cwd=ROOT, capture_output=True,
                       env={**os.environ, "PYTHONIOENCODING": "cp1252"})
    assert p.returncode == 1 and b"no task 1" in p.stdout, p.stderr.decode(errors="replace")

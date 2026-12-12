"""GitHub issues -> change requests, with a fake GitHub. Run: pytest -q tests/test_issues.py"""
import os

os.environ["FACTORY_MOCK_LLM"] = "1"

from core import issues  # noqa: E402
from core import state as st  # noqa: E402
from core.events import read_events  # noqa: E402


class FakeGitHub:
    def __init__(self):
        self.issues: list[dict] = []
        self.comments: list[tuple[int, str]] = []
        self.fail_comments = False

    def open_issues(self):
        return list(self.issues)

    def comment(self, number, body):
        if self.fail_comments:
            raise RuntimeError("403")
        self.comments.append((number, body))


def _run(tmp_path):
    rd = tmp_path / "r-test"
    rd.mkdir()
    st.save(rd, st.RunState(run_id="r-test", status="running", phase="build", phases_done=["intake", "plan"]))
    return rd


def test_parse_repo_forms():
    assert issues.parse_repo("https://github.com/acme/shop.git") == "acme/shop"
    assert issues.parse_repo("https://github.com/acme/shop") == "acme/shop"
    assert issues.parse_repo("git@github.com:acme/shop.git") == "acme/shop"
    assert issues.parse_repo("acme/shop") == "acme/shop"
    assert issues.parse_repo("https://gitlab.com/acme/shop.git") is None
    assert issues.parse_repo("") is None


def test_new_issue_becomes_change_request_once(tmp_path):
    rd, gh = _run(tmp_path), FakeGitHub()
    gh.issues = [{"number": 7, "title": "Export CSV", "body": "Users can export orders as CSV."}]
    p = issues.IssuePoller(rd, gh)
    p.poll()
    p.poll()                                                            # seen: not submitted twice
    assert (rd / "changes" / "cr-1.md").read_text(encoding="utf-8").startswith("Export CSV\n\nUsers can export")
    assert not (rd / "changes" / "cr-2.md").exists()
    assert len(gh.comments) == 1 and gh.comments[0][0] == 7 and "change request 1" in gh.comments[0][1]
    ev = read_events(rd)
    assert any(e["type"] == "change_request" and e["data"]["source"] == "issue#7" for e in ev)
    assert any(e["type"] == "issue_picked" and e["data"]["issue"] == 7 for e in ev)
    # a resumed run (new poller, same folder) remembers what it saw
    issues.IssuePoller(rd, gh).poll()
    assert not (rd / "changes" / "cr-2.md").exists()


def test_done_comment_when_change_tasks_finish(tmp_path):
    rd, gh = _run(tmp_path), FakeGitHub()
    gh.issues = [{"number": 3, "title": "Dark mode", "body": None}]
    p = issues.IssuePoller(rd, gh)
    p.poll()
    s = st.load(rd)
    s.extra["changes_applied"] = [1]
    s.tasks = [st.Task(id=5, title="Dark mode", changes=[1], status="building")]
    st.save(rd, s)
    p.check_done()
    assert len(gh.comments) == 1                                        # still building: no done comment
    s.tasks[0].status = "done"
    st.save(rd, s)
    p.check_done()
    p.check_done()
    assert len(gh.comments) == 2 and gh.comments[1][1].startswith("Done:")
    assert [e["data"]["outcome"] for e in read_events(rd) if e["type"] == "issue_done"] == ["done"]


def test_run_ending_first_reports_outcome(tmp_path):
    rd, gh = _run(tmp_path), FakeGitHub()
    gh.issues = [{"number": 4, "title": "Search", "body": "x"}]
    p = issues.IssuePoller(rd, gh)
    p.poll()
    s = st.load(rd)
    s.status = "timeout"
    st.save(rd, s)
    p.check_done()
    assert "timeout" in gh.comments[-1][1]


def test_failures_are_logged_not_raised(tmp_path):
    rd, gh = _run(tmp_path), FakeGitHub()
    gh.fail_comments = True
    gh.issues = [{"number": 9, "title": "A", "body": "b"}]
    gh.open_issues = lambda: (_ for _ in ()).throw(RuntimeError("offline"))
    p = issues.IssuePoller(rd, gh)
    p.poll()                                                            # listing fails: logged
    gh.open_issues = lambda: gh.issues
    p.poll()                                                            # comment fails: story still submitted
    assert (rd / "changes" / "cr-1.md").exists()
    ev = read_events(rd)
    assert sum(e["type"] == "error" for e in ev) == 2
    assert next(e for e in ev if e["type"] == "issue_picked")["data"]["commented"] is False


def test_start_needs_github_repo_and_token(tmp_path, monkeypatch):
    assert issues.start(tmp_path, "https://gitlab.com/a/b") is None
    monkeypatch.setattr(issues, "github_token", lambda: None)
    assert issues.start(tmp_path, "acme/shop") is None


def test_supervisor_call_with_stop_event(tmp_path, monkeypatch):
    """core/supervisor.py calls start(self.rd, repo, stop=stop); at the run's end it posts the last comments."""
    import threading
    rd, gh = _run(tmp_path), FakeGitHub()
    gh.issues = [{"number": 5, "title": "Filter", "body": "x"}]
    monkeypatch.setattr(issues, "github_token", lambda: "tok")
    monkeypatch.setattr(issues, "GitHub", lambda name, token: gh)
    stop = threading.Event()
    p = issues.start(rd, "https://github.com/acme/shop.git", stop=stop)
    assert p is not None
    end = __import__("time").monotonic() + 5
    while not gh.comments and __import__("time").monotonic() < end:
        __import__("time").sleep(0.02)
    s = st.load(rd)
    s.status = "stopped"
    st.save(rd, s)
    stop.set()
    p.thread.join(5)
    assert not p.thread.is_alive()
    assert len(gh.comments) == 2 and "stopped" in gh.comments[1][1]

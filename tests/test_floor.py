"""Factory Floor client + reporter, against a fake Floor that checks the reporting guide's rules.
Run: pytest -q tests/test_floor.py"""
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

os.environ["FACTORY_MOCK_LLM"] = "1"

from core import floor, floor_reporter  # noqa: E402
from core import state as st  # noqa: E402
from core.events import EventLog  # noqa: E402
from core.questions import answer, ask  # noqa: E402

TYPES = {"heartbeat", "pipeline", "stage_change", "human_intervention", "artifact", "done"}
STATUSES = {"working", "blocked", "waiting_on_human", "done"}


def guide_problems(e: dict, stages: list[str]) -> list[str]:
    p = []
    if e.get("type") not in TYPES:
        p.append(f"type {e.get('type')}")
    if "stages" in e and not (1 <= len(e["stages"]) <= 20 and len(set(e["stages"])) == len(e["stages"])
                              and all(len(s) <= 30 for s in e["stages"])):
        p.append("stages")
    if "stage" in e and e["stage"].lower() not in [s.lower() for s in (e.get("stages") or stages)]:
        p.append(f"stage {e['stage']} not in stages")
    if "status" in e and e["status"] not in STATUSES:
        p.append(f"status {e['status']}")
    if len(e.get("now", "")) > 200:
        p.append("now too long")
    if "tests" in e and set(e["tests"]) != {"passed", "failed"}:
        p.append("tests")
    if "usage" in e and not isinstance(e["usage"].get("by_model"), list):
        p.append("usage.by_model must be a list")
    if len(json.dumps(e)) > 32_000:
        p.append("too big")
    return p


@pytest.fixture
def fake_floor(monkeypatch):
    got: list[dict] = []
    stages: list[str] = []

    class H(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            problems = guide_problems(body, stages)
            if self.path != "/v1/events" or self.headers.get("Authorization") != "Bearer ft_team123456":
                problems.append("path or token")
            if "stages" in body:
                stages[:] = body["stages"]
            body["_problems"] = problems
            got.append(body)
            self.send_response(400 if problems else 202)
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("FLOOR_URL", f"http://127.0.0.1:{srv.server_port}")      # /v1/events is added
    monkeypatch.setenv("FLOOR_TOKEN", "ft_team123456")
    yield got
    srv.shutdown()


def _wait(pred, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.02)
    return False


def _run(tmp_path, status="running", phase="build"):
    rd = tmp_path / "r-test"
    rd.mkdir()
    s = st.RunState(run_id="r-test", status=status, phase=phase, current_task=1,
                    extra={"repo": "https://github.com/acme/shop.git"},
                    tasks=[st.Task(id=1, title="Add login"), st.Task(id=2, title="Logout", status="done")])
    st.save(rd, s)
    return rd, EventLog(rd, "r-test")


def test_post_event_follows_the_guide(fake_floor):
    assert floor.post_event("heartbeat", stage=None, status="working") is True
    e = fake_floor[0]
    assert e["type"] == "heartbeat" and "stage" not in e and not e["_problems"]


def test_post_event_never_raises(monkeypatch):
    monkeypatch.setenv("FLOOR_URL", "http://127.0.0.1:1/v1/events")
    assert floor.post_event("heartbeat", x=object()) is False      # unreachable + unserialisable: still False
    monkeypatch.setenv("FLOOR_URL", "")
    monkeypatch.setattr(floor, "load_env", lambda: None)
    assert floor.post_event("heartbeat") is False                  # not configured: nothing sent


def test_endpoint_forms(monkeypatch):
    monkeypatch.setattr(floor, "load_env", lambda: None)
    monkeypatch.setenv("FLOOR_URL", "http://10.0.0.5:8787/")
    assert floor.endpoint() == "http://10.0.0.5:8787/v1/events"
    monkeypatch.setenv("FLOOR_URL", "http://10.0.0.5:8787/v1/events")
    assert floor.endpoint() == "http://10.0.0.5:8787/v1/events"


def test_start_does_nothing_without_floor_url(tmp_path, monkeypatch):
    monkeypatch.setenv("FLOOR_URL", "")
    monkeypatch.setattr(floor, "load_env", lambda: None)
    assert floor_reporter.start(tmp_path) is None


def test_reporter_full_run(tmp_path, fake_floor):
    rd, log = _run(tmp_path)
    log.emit("llm_call", role="builder", model="m1", prompt_tokens=100, completion_tokens=20)
    log.emit("llm_call", role="builder", model="m1", prompt_tokens=50, completion_tokens=5)
    log.emit("test_result", passed=40, total=43, ok=False)
    rep = floor_reporter.start(rd, heartbeat_s=10, poll_s=0.05)

    assert _wait(lambda: any(e["type"] == "heartbeat" for e in fake_floor))
    assert fake_floor[0] == {"type": "pipeline", "stages": floor_reporter.stages(), "stage": "build",
                             "_problems": []}
    hb = next(e for e in fake_floor if e["type"] == "heartbeat")
    assert hb["status"] == "working" and hb["stage"] == "build" and hb["now"] == "Task 1: Add login"
    assert hb["progress"] == {"done": 1, "total": 2}
    assert hb["tests"] == {"passed": 40, "failed": 3}
    assert hb["agents_active"] == 1 and hb["human_interventions"] == 0
    assert hb["links"] == {"repo": "https://github.com/acme/shop.git"}
    assert hb["usage"] == {"llm_calls": 2, "by_model": [
        {"model": "m1", "input_tokens": 150, "output_tokens": 25}]}

    s = st.load(rd)                                                       # stage change: sent at once
    s.phase = "integration"
    st.save(rd, s)
    assert _wait(lambda: any(e["type"] == "stage_change" and e["stage"] == "integration" for e in fake_floor))

    ask(rd, log, "Which currency?", phase="integration", timeout_s=0)     # status change: sent at once
    assert _wait(lambda: any(e.get("status") == "waiting_on_human" for e in fake_floor))
    qid = json.loads((rd / "questions.jsonl").read_text(encoding="utf-8").splitlines()[0])["id"]
    answer(rd, log, qid, "EUR")
    assert _wait(lambda: any(e["type"] == "human_intervention" for e in fake_floor))
    hi = next(e for e in fake_floor if e["type"] == "human_intervention")
    assert hi["message"] == "Answered: EUR" and hi["human_interventions"] == 1

    log.emit("run_end", status="failed")
    assert _wait(lambda: any(e["type"] == "done" for e in fake_floor))
    done = next(e for e in fake_floor if e["type"] == "done")
    assert done["status"] == "done" and done["message"].startswith("Run failed: 1/2 tasks done")
    rep.thread.join(2)
    assert not rep.thread.is_alive()
    rep._at_exit()                                                        # atexit after done: not sent twice
    assert sum(e["type"] == "done" for e in fake_floor) == 1
    assert all(not e["_problems"] for e in fake_floor), [e for e in fake_floor if e["_problems"]]


def test_old_run_end_is_not_done_and_exit_sends_done(tmp_path, fake_floor):
    rd, log = _run(tmp_path, status="paused")
    log.emit("run_end", status="done")                                    # from an earlier segment (resume)
    rep = floor_reporter.start(rd, heartbeat_s=10, poll_s=0.05)
    assert _wait(lambda: any(e["type"] == "heartbeat" for e in fake_floor))
    assert next(e for e in fake_floor if e["type"] == "heartbeat")["status"] == "waiting_on_human"
    assert not any(e["type"] == "done" for e in fake_floor)
    rep._at_exit()                                                        # the process dies without a run_end
    done = [e for e in fake_floor if e["type"] == "done"]
    assert len(done) == 1 and done[0]["message"].startswith("Run exited")
    assert all(not e["_problems"] for e in fake_floor)


def test_supervisor_call_with_stop_event_sends_done(tmp_path, fake_floor):
    """core/supervisor.py calls start(self.rd, stop=stop) and sets stop when run() returns."""
    rd, log = _run(tmp_path)
    stop = threading.Event()
    rep = floor_reporter.start(rd, stop=stop)                             # the supervisor's exact call
    assert rep is not None
    assert _wait(lambda: any(e["type"] == "heartbeat" for e in fake_floor))
    log.emit("run_end", status="done")
    stop.set()
    rep.thread.join(10)
    assert not rep.thread.is_alive()
    done = [e for e in fake_floor if e["type"] == "done"]
    assert len(done) == 1 and done[0]["message"].startswith("Run done")

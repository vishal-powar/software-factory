"""Reports a run to the Factory Floor by READING its files (state.json, events.jsonl, questions.jsonl), so no other
module needs a hook. One line in the supervisor starts it:

    floor_reporter.start(self.rd)

What it sends (the organizers' reporting guide; core/floor.py, never raises):
  - "pipeline" once at the start: stages (our phase names, in order) + the current stage;
  - "heartbeat" every 60 s: stage, status, now, progress, tests, agents_active, human_interventions, links,
    usage (running totals per model);
  - "stage_change" at once when the stage changes, a heartbeat at once when the status changes,
    "human_intervention" at once when a person answers, stops or overrides something;
  - "done" once, when the run writes run_end (done, failed, stopped, timeout), or when the process exits
    without one (crash, Ctrl-C): an atexit hook sends it then. The Floor's finish time is the first done.

Factory state -> Floor status (the same four for everyone):
  a run_end since this reporter started   -> done
  an unanswered question, or paused       -> waiting_on_human
  the current task is stuck               -> blocked
  anything else                           -> working
"""
from __future__ import annotations

import atexit
import threading
from pathlib import Path

from core import floor, metrics
from core import state as st
from core.events import read_events
from core.questions import open_questions
from core.settings import config

HEARTBEAT_S = 60
POLL_S = 5
HUMAN = ("human", "answer")                   # the events metrics counts as human interventions


def stages() -> list[str]:
    return [str(p)[:30] for p in config("factory")["phases"]][:20]


def usage(events: list[dict]) -> dict:
    by: dict[str, dict] = {}
    calls = 0
    for e in events:
        if e["type"] == "llm_call":
            d = e.get("data") or {}
            calls += 1
            m = by.setdefault(d.get("model") or "unknown",
                              {"model": d.get("model") or "unknown", "input_tokens": 0, "output_tokens": 0})
            m["input_tokens"] += d.get("prompt_tokens") or 0
            m["output_tokens"] += d.get("completion_tokens") or 0
    return {"llm_calls": calls, "by_model": list(by.values())}      # no cost_usd: free models only


def floor_status(s: st.RunState | None, rd: Path, ended: bool) -> str:
    if ended:
        return "done"
    if open_questions(rd) or (s and s.status == "paused"):
        return "waiting_on_human"
    if s and (s.stuck_on or any(t.id == s.current_task and t.status == "stuck" for t in s.tasks)):
        return "blocked"
    return "working"


def _now_text(s: st.RunState | None) -> str:
    if not s:
        return "starting"
    task = next((t for t in s.tasks if t.id == s.current_task), None)
    if task and s.phase == "build":
        return f"Task {task.id}: {task.title}"[:200]
    return {"intake": "Reading the problem and the codebase", "requirements": "Writing acceptance criteria",
            "architecture": "Choosing the design", "scaffold": "Setting up the workspace",
            "plan": "Splitting the work into tasks", "build": "Building tasks",
            "integration": "Final tests and app check", "deliver": "Writing the report and pushing",
            }.get(s.phase or "", s.phase or "Starting the run")[:200]


def _links(s: st.RunState | None) -> dict | None:
    repo = (s.extra.get("repo") if s else None) or ""
    return {"repo": repo} if str(repo).startswith(("http://", "https://")) else None


class FloorReporter:
    def __init__(self, run_dir: Path, heartbeat_s: float = HEARTBEAT_S, poll_s: float = POLL_S,
                 run_stopped: threading.Event | None = None):
        self.rd = Path(run_dir)
        self.run_stopped = run_stopped                # set by the supervisor when its run() returns
        self.heartbeat_s, self.poll_s = heartbeat_s, poll_s
        self.stop_event = threading.Event()
        self._done_sent = False
        self._lock = threading.Lock()
        events = read_events(self.rd)
        self._start_seq = max((e.get("seq", 0) for e in events), default=0)   # older run_ends are not "done"
        self._humans_seen = sum(e["type"] in HUMAN for e in events)
        self.thread = threading.Thread(target=self._loop, name="floor-reporter", daemon=True)

    # ---- snapshot ----
    def snapshot(self) -> dict:
        events = read_events(self.rd)
        s = st.load(self.rd)
        end = next((e for e in reversed(events)
                    if e["type"] == "run_end" and e.get("seq", 0) > self._start_seq), None)
        m = metrics.compute(events)
        status = floor_status(s, self.rd, end is not None)
        passed, total = m["tests"].get("passed", 0) or 0, m["tests"].get("total", 0) or 0
        tasks = [t for t in (s.tasks if s else []) if t.status != "dropped"]
        snap = {
            "stage": s.phase if s and s.phase in stages() else None,
            "status": status,
            "now": _now_text(s),
            "progress": {"done": sum(t.status == "done" for t in tasks), "total": len(tasks)},
            "tests": {"passed": passed, "failed": max(total - passed, 0)},
            "agents_active": 1 if status == "working" else 0,     # one agent works at a time
            "human_interventions": m["human_interventions"],
            "links": _links(s),
            "usage": usage(events),
        }
        snap["_outcome"] = (end.get("data") or {}).get("status") if end else None
        snap["_humans"] = [e for e in events if e["type"] in HUMAN]
        return snap

    @staticmethod
    def _public(snap: dict) -> dict:
        return {k: v for k, v in snap.items() if not k.startswith("_")}

    # ---- sending ----
    def send_done(self, outcome: str | None = None) -> None:
        with self._lock:
            if self._done_sent:
                return
            self._done_sent = True
        try:
            snap = self.snapshot()
        except Exception:  # noqa: BLE001 - files half-written while the process dies: send what we know
            snap = {}
        outcome = outcome or snap.get("_outcome") or "exited"
        t, p = snap.get("tests") or {}, snap.get("progress") or {}
        message = (f"Run {outcome}: {p.get('done', 0)}/{p.get('total', 0)} tasks done, "
                   f"{t.get('passed', 0)}/{t.get('passed', 0) + t.get('failed', 0)} tests passing")
        body = self._public(snap)
        body.update(status="done", agents_active=0, message=message)
        floor.post_event("done", **body)

    def _send_new_humans(self, snap: dict) -> None:
        humans = snap["_humans"]
        for e in humans[self._humans_seen:]:
            d = e.get("data") or {}
            what = (f"Answered: {d.get('answer')}" if e["type"] == "answer"
                    else f"{d.get('action', 'action')}: {d.get('reason') or d.get('what') or ''}")
            floor.post_event("human_intervention", message=str(what)[:200],
                             human_interventions=snap["human_interventions"])
        self._humans_seen = len(humans)

    def _loop(self) -> None:
        try:
            first = self.snapshot()
            floor.post_event("pipeline", stages=stages(), stage=first["stage"] or stages()[0])
        except Exception:  # noqa: BLE001
            floor.post_event("pipeline", stages=stages())
        last_beat, last_status, last_stage = -1e9, None, None
        clock = 0.0
        while not self.stop_event.is_set():
            try:
                snap = self.snapshot()
                self._send_new_humans(snap)
                if snap["status"] == "done":
                    self.send_done(snap["_outcome"])
                    return
                body = self._public(snap)
                if last_stage is not None and snap["stage"] and snap["stage"] != last_stage:
                    floor.post_event("stage_change", **body)
                    last_beat, last_status = clock, snap["status"]
                elif clock - last_beat >= self.heartbeat_s or snap["status"] != last_status:
                    floor.post_event("heartbeat", **body)
                    last_beat, last_status = clock, snap["status"]
                last_stage = snap["stage"] or last_stage
            except Exception:  # noqa: BLE001 - a bad read now is retried at the next poll
                pass
            self.stop_event.wait(self.poll_s)
            clock += self.poll_s
            if self.run_stopped is not None and self.run_stopped.is_set():
                self.send_done()                      # the run is over (its run_end may be newer than our last read)
                return

    def start(self) -> "FloorReporter":
        self.thread.start()
        atexit.register(self._at_exit)
        return self

    def _at_exit(self) -> None:
        self.stop_event.set()
        if not self._done_sent:
            self.send_done()


def start(run_dir: Path, heartbeat_s: float = HEARTBEAT_S, poll_s: float = POLL_S,
          stop: threading.Event | None = None) -> FloorReporter | None:
    """Start reporting this run to the Floor. Returns None (and does nothing) when FLOOR_URL is not set.
    stop: the supervisor's event, set when its run() returns; the reporter then sends done and ends."""
    try:
        if not floor.enabled():
            return None
        return FloorReporter(run_dir, heartbeat_s, poll_s, run_stopped=stop).start()
    except Exception:  # noqa: BLE001 - never break the run that called us
        return None

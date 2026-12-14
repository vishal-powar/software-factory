"""Adapter between the factory's run folders and the dashboard UI in ui/themes/default/.

The dashboard (written by the control-screen teammate) reads a small JSON API under /api/.
This module serves that API by translating our run folder (events.jsonl, state.json,
blueprint.yaml, docs/) into the shapes the dashboard expects. The factory's own API
(/runs/..., documented at /docs) is unchanged; both are served by control/api.py.

Swapping the UI: control.theme in config/factory.yaml picks a folder in ui/themes/ (rules: ui/README.md).

Event translation (ours -> dashboard):
    phase_start -> station           llm_call -> llm_call (flat fields, seconds)
    fallback, rate_limit -> llm_error  retry (invalid JSON) -> json_retry, other retry -> retry
    test_result -> gate              review -> review         stuck -> stuck
    doc_written requirements.md -> analysis, plan.md -> plan
    run_start (resumed) -> resume    run_end -> finished
    human, override, question, answer, error -> human, override, question, answer, notice
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from core import questions as q
from core import state as st
from core.blueprint import user_minutes
from core.status import status_text
from core.events import EventLog, read_events
from core.metrics import compute
from core.settings import ROOT, config, path_setting

router = APIRouter(prefix="/api")

STATUS_MAP = {"waiting": "waiting", "building": "working", "testing": "working", "done": "done",
              "stuck": "stuck", "unverified": "partial"}
ROLE_OF_AGENT = {"requirements": "planner", "architect": "planner", "planner": "planner",
                 "test_writer": "coder", "builder": "coder", "fixer": "coder", "reviewer": "reviewer"}
PHASE_LABELS = {
    "intake": "Intake", "requirements": "Requirements", "architecture": "Architecture",
    "scaffold": "Scaffold", "plan": "Plan", "build": "Build", "integration": "Integration",
    "deliver": "Deliver", "write-tests": "Write tests", "test": "Test", "review": "Review",
    "commit": "Commit", "done": "Done",
}


# ---------------------------------------------------------------- helpers
def _runs_root() -> Path:
    import os
    if os.environ.get("CONTROL_MOCK") == "1":
        from core.settings import ROOT
        return ROOT / "practice" / "sample-runs"
    return path_setting("runs")


def _all_runs() -> list[Path]:
    root = _runs_root()
    return sorted(root.glob("r-*"), reverse=True) if root.exists() else []


def _pick(run: str | None) -> Path | None:
    runs = _all_runs()
    if not run:
        return runs[0] if runs else None
    rd = _runs_root() / run
    if ".." in run or "/" in run or "\\" in run or not rd.exists():
        raise HTTPException(404, f"run {run} not found")
    return rd


def _alive(rd: Path) -> bool:
    hb = rd / "heartbeat"
    try:
        return time.time() - float(hb.read_text(encoding="utf-8")) < 30
    except (OSError, ValueError):
        return False


def _ts(s: str) -> float:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc).timestamp()


def _local(s: str) -> str:
    """UTC event time -> local time without zone, as the dashboard shows it."""
    return datetime.fromtimestamp(_ts(s)).strftime("%Y-%m-%dT%H:%M:%S")


def _model(entry: str | None) -> str:
    return (entry or "").replace(":", "/", 1)


def _doc(rd: Path, name: str) -> str | None:
    p = rd / "docs" / name
    return p.read_text(encoding="utf-8") if p.exists() else None


def _json_doc(rd: Path, name: str) -> dict:
    t = _doc(rd, name)
    try:
        return json.loads(t) if t else {}
    except json.JSONDecodeError:
        return {}


def _active_seconds(events: list[dict], alive: bool) -> float:
    total, start = 0.0, None
    for e in events:
        if e["type"] == "run_start":
            start = _ts(e["ts"])
        elif e["type"] == "run_end" and start is not None:
            total += _ts(e["ts"]) - start
            start = None
    if start is not None:
        end = time.time() if alive else _ts(events[-1]["ts"])
        total += end - start
    return round(total, 1)


def _run_options(rd: Path) -> dict:
    """runs/<id>/options.json (the start form's options). {} when missing or unreadable (old runs)."""
    try:
        return json.loads((rd / "options.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


# ---------------------------------------------------------------- event translation
NOTICES = {
    "repo_ready": lambda d: f"Codebase ready on branch {d.get('branch')}: " + "; ".join(d.get("parts", [])),
    "change_request": lambda d: f"Change request {d['n']} received: {d.get('preview', '')}",
    "change_request_failed": lambda d: f"Change request file {d['file']} could not be read: {d['reason']}",
    "change_applied": lambda d: f"Change request {d['n']} applied: new criteria {', '.join(d['new_criteria']) or '-'}"
                                f"; edited tasks {', '.join(map(str, d.get('edited', []))) or '-'}"
                                f"; dropped {', '.join(map(str, d.get('dropped', []))) or '-'}"
                                f"; added {', '.join(map(str, d['tasks'])) or '-'}",
    "notice": lambda d: d.get("what", ""),
    "reopened": lambda d: f"Run reopened: {d.get('reason')}",
    "budget": lambda d: f"Budget: {d.get('what')}",
    "guard": lambda d: f"Guard ({d.get('guard')}): {d.get('what')}",
    "assumption": lambda d: f"{d.get('part', '')}: {d.get('text')}",
    "push": lambda d: f"Branch {d.get('branch')} pushed" if d.get("ok") else f"Push failed: {d.get('output', '')}",
}

def translate(e: dict, rd: Path) -> dict | None:
    d = dict(e.get("data") or {})
    t = e["type"]
    out = {"idx": e["seq"], "ts": _local(e["ts"]), "task": e.get("task")}
    if t == "phase_start":
        out.update(type="station", station=e["phase"])
    elif t == "station":                                      # build-loop steps (M1+)
        out.update(type="station", station=d.get("station"), attempt=d.get("attempt"))
    elif t == "llm_call":
        out.update(type="llm_call", role=d.get("role"), model=_model(d.get("model")),
                   prompt_tokens=d.get("prompt_tokens", 0), completion_tokens=d.get("completion_tokens", 0),
                   seconds=round((d.get("latency_ms") or 0) / 1000, 1))
    elif t in ("fallback", "rate_limit"):
        out.update(type="llm_error", model=_model(d.get("frm") or d.get("model") or d.get("skipped")),
                   error=d.get("reason") or f"rate limited, waited {d.get('wait_s')}s")
    elif t == "retry":
        why = d.get("why", "")
        out.update(type="json_retry" if "invalid JSON" in why else "retry", why=why, attempt=d.get("attempt"))
    elif t == "test_result" and d.get("held_back"):
        out.update(type="heldback", **d)
    elif t == "test_result":
        out.update(type="gate", **d)
    elif t in ("review", "stuck", "task_done", "task_partial", "tests_written", "edit_errors", "baseline"):
        out.update(type=t, **d)
    elif t == "doc_written" and d.get("name") == "requirements.md":
        r = _json_doc(rd, "requirements.json")
        out.update(type="analysis", summary=r.get("summary") or r.get("title", ""))
    elif t == "doc_written" and d.get("name") == "plan.md":
        p = _json_doc(rd, "plan.json")
        out.update(type="plan", tasks=[x.get("title", "") for x in p.get("tasks", [])])
    elif t == "doc_written" and d.get("name") == "blueprint.yaml":
        out.update(type="notice", what="Blueprint written")
    elif t == "run_start":
        if not d.get("resumed"):
            return None
        out.update(type="resume", safe_sha="", resumes=None)
    elif t == "health":
        out.update(type="health", ok=d.get("ok"), url=d.get("url"), image=d.get("image"), reason=d.get("reason"),
                   why=d.get("logs") or d.get("reason"))
    elif t == "commit":
        return None
    elif t == "run_end":
        out.update(type="finished", status=d.get("status"))
    elif t in ("run_option", "override"):
        out.update(type="option", key=d.get("key"), value=d.get("value"), source=d.get("source", "cli"))
    elif t in ("human", "question", "answer"):
        out.update(type=t, **d)
    elif t == "error" and (d.get("trace") or str(d.get("error", "")).startswith("all models")):
        out.update(type="fatal", error=d.get("error", ""), why=d.get("error", ""))     # the run crashed
    elif t == "error":
        out.update(type="notice", what=d.get("error", ""))
    elif t in NOTICES:                                        # M2: existing repo, change requests, budgets
        try:
            out.update(type="notice", what=NOTICES[t](d))
        except (KeyError, TypeError):
            out.update(type="notice", what=t.replace("_", " "))
    else:
        return None                                           # phase_end, task_start, ... not shown
    return out


# ---------------------------------------------------------------- tasks and state
def _tasks(rd: Path, s: st.RunState | None, events: list[dict]) -> list[dict]:
    tok: dict[int, int] = {}
    calls: dict[int, int] = {}
    gates: dict[int, list] = {}
    station: dict[int, str] = {}
    for e in events:
        tid, d = e.get("task"), e.get("data") or {}
        if tid is None:
            continue
        if e["type"] == "llm_call":
            tok[tid] = tok.get(tid, 0) + (d.get("prompt_tokens", 0) or 0) + (d.get("completion_tokens", 0) or 0)
            calls[tid] = calls.get(tid, 0) + 1
        elif e["type"] == "test_result" and not d.get("held_back"):
            gates.setdefault(tid, []).append({"attempt": d.get("attempt"), "ok": d.get("ok"),
                                              "passed": d.get("passed"), "total": d.get("total")})
        elif e["type"] == "station":
            station[tid] = d.get("station")
    out = []
    for t in (s.tasks if s else []):
        status = STATUS_MAP.get(t.status, t.status)
        out.append({
            "id": t.id, "title": t.title, "status": status, "attempts": t.attempts,
            "gates": gates.get(t.id, []), "tokens": tok.get(t.id, 0), "calls": calls.get(t.id, 0),
            "station": station.get(t.id) if status == "working" else None,
            "sha": t.sha,
            "partial": "tests written by the factory still fail" if status == "partial" else None,
            "stuck": t.stuck_reason, "criteria": t.criteria, "files": t.files, "test_files": [],
        })
    return out


def _git_log(s: st.RunState | None) -> list[str]:
    ws = (s.extra.get("workspace") if s else None)
    if not ws or not Path(ws, ".git").exists():
        return []
    from tools import git
    return git.log(Path(ws), 60)


def _app_health(ev: list[dict]) -> dict | None:
    h = [e["data"] for e in ev if e["type"] == "health"]
    return h[-1] if h else None


def _questions_md(rd: Path) -> str:
    return "\n\n".join(f"## {x['question'][:80]}\n{x['question']}" for x in q.open_questions(rd))


def _answers_text(rd: Path) -> str:
    p = rd / "answers.jsonl"
    if not p.exists():
        return ""
    return "\n".join(f"{json.loads(l)['ts'][11:19]}  {json.loads(l)['answer']}" for l in p.read_text(encoding="utf-8").splitlines() if l.strip())


def _status_text_old(run: str, s: st.RunState | None, m: dict, tasks: list[dict], active: float) -> str:
    """Previous status block (kept for reference; the control screen now uses core/status.py)."""
    done = sum(t["status"] == "done" for t in tasks)
    return "\n".join([
        f"Run: {run}",
        f"Status: {s.status if s else '?'} · phase: {s.phase if s else '-'}",
        f"Tasks: {done} of {len(tasks)} done · stuck {sum(t['status'] == 'stuck' for t in tasks)}",
        f"Tests: {m['tests']['passed']}/{m['tests']['total']} · criteria covered "
        f"{m['tests']['criteria_covered']}/{m['tests']['criteria_total']}",
        f"Tokens: {m['tokens']['total']} in {m['llm_calls']} calls · fallbacks {m['fallbacks']} · rate limits {m['rate_limits']}",
        f"Active time: {int(active // 60)}m {int(active % 60)}s",
        f"Human interventions: {m['human_interventions']} · start options (input): {m['start_options']}",
        f"Held-back tests: {m['tests']['held_back_passed']}/{m['tests']['held_back_total']}",
        f"App check: {'not run' if not m.get('health') else 'passed' if m['health'].get('ok') else 'failed'}",
        f"Loops: {m['loops']['retries']} retries · {m['loops']['repeated_errors']} repeated errors · {m['loops']['stuck']} stuck",
    ])


# ---------------------------------------------------------------- routes
@router.get("/config")
def api_config() -> dict:
    f, models = config("factory"), config("models")
    chains = {("reviewer" if k == "review" else k): [_model(x) for x in v] for k, v in models["chains"].items()}
    keys = list(f["phases"]) + ["write-tests", "test", "review", "commit", "done"]
    return {
        "team_display": f.get("control", {}).get("team_display", "Bot the Builders"),
        "phases": [{"key": k, "label": PHASE_LABELS.get(k, k.title())} for k in keys],
        "budgets": {"total_minutes": f["budgets"]["run_minutes"],
                    "max_attempts_per_task": f["budgets"]["task_attempts"]},
        "chains": chains,
        "catalog": _catalog(),
        "push_default": bool((f.get("defaults") or {}).get("push", False)),
    }


def _catalog() -> list[dict]:
    """Stacks for the start form. ready = its template folder exists (can be built today)."""
    p = path_setting("stacks") / "catalog.yaml"
    items = yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else []
    return [{"id": s["id"], "kind": s.get("kind"), "ready": (path_setting("stacks") / s["id"] / "template").exists()}
            for s in items if s["id"] != "generic"]


@router.get("/runs")
def api_runs() -> dict:
    out = []
    for rd in _all_runs():
        s, ev = st.load(rd), read_events(rd)
        m, tasks = compute(ev), _tasks(rd, st.load(rd), ev)
        spec = (rd / "spec.md").read_text(encoding="utf-8") if (rd / "spec.md").exists() else ""
        out.append({
            "run": rd.name, "status": ("running" if _alive(rd) else (s.status if s else "?")),
            "tasks": len(tasks), "done": sum(t["status"] == "done" for t in tasks),
            "partial": sum(t["status"] == "partial" for t in tasks), "stuck": sum(t["status"] == "stuck" for t in tasks),
            "tests": {"passed": m["tests"]["passed"], "total": m["tests"]["total"]} if m["tests"]["total"] else None,
            "tokens": m["tokens"]["total"], "minutes": round(_active_seconds(ev, _alive(rd)) / 60, 1) if ev else 0,
            "problem": spec.strip().splitlines()[0][:100] if spec.strip() else "",
        })
    return {"runs": out}


@router.get("/state")
def api_state(run: str | None = None) -> dict:
    rd = _pick(run)
    if rd is None:
        return {"run": None}
    s, ev = st.load(rd), read_events(rd)
    m, alive = compute(ev), _alive(rd)
    tasks = _tasks(rd, s, ev)
    active = _active_seconds(ev, alive) if ev else 0
    last_station = next((e["data"].get("station") for e in reversed(ev) if e["type"] == "station"), None)
    phase = s.phase if s else None
    if phase == "build" and last_station:
        phase = last_station
    if s and s.status == "done":
        phase = "done"
    req = _json_doc(rd, "requirements.json")
    bp = yaml.safe_load((rd / "blueprint.yaml").read_text(encoding="utf-8")) if (rd / "blueprint.yaml").exists() else {}
    latest = _all_runs()[0] == rd
    return {
        "budget_minutes": user_minutes(_run_options(rd)),           # the user's Time budget, None if not given
        "run": rd.name, "latest": latest, "running": alive, "status": ("running" if alive else (s.status if s else "?")),
        "phase": phase, "current": s.current_task if s else None, "tasks": tasks,
        "questions": _questions_md(rd), "answers": _answers_text(rd),
        "commits": m["commits"], "resumes": max(0, sum(e["type"] == "run_start" for e in ev) - 1),
        "active_seconds": active,
        "usage": {"total_tokens": m["tokens"]["total"], "prompt_tokens": m["tokens"]["prompt"],
                  "completion_tokens": m["tokens"]["completion"], "calls": m["llm_calls"],
                  "cost_usd": m["cost_usd"], "equivalent_cost_usd": m["equivalent_cost_usd"]},
        "last_tests": {"passed": m["tests"]["passed"], "total": m["tests"]["total"]},
        "baseline": {"passed": None, "total": None},
        "report": _doc(rd, "SUMMARY.md") or "",
        "status_text": status_text(rd),
        "git": _git_log(s), "repo": (s.extra.get("repo") if s else None) or (s.extra.get("workspace") if s else None),
        "problem": (rd / "spec.md").read_text(encoding="utf-8") if (rd / "spec.md").exists() else "",
        "analysis": {"summary": req.get("summary", ""),
                     "relevant_files": sorted({f for t in tasks for f in t["files"]}),
                     "conventions": (bp or {}).get("assumptions", []) + req.get("assumptions", []),
                     "risks": []},
        # extra fields for our metrics (shown by the vitals added to dashboard.js)
        "interventions": m["human_interventions"], "overrides": m["start_options"],
        "held_back": {"passed": m["tests"]["held_back_passed"], "total": m["tests"]["held_back_total"]},
        "loops": m["loops"],
        "app": _app_health(ev),
    }


@router.get("/events")
def api_events(run: str | None = None, since: int = 0) -> dict:
    rd = _pick(run)
    if rd is None:
        return {"events": [], "next": 0}
    ev = read_events(rd)
    out = [x for x in (translate(e, rd) for e in ev if e["seq"] > since) if x]
    return {"events": out, "next": ev[-1]["seq"] if ev else 0}


@router.get("/metrics")
def api_metrics(run: str | None = None) -> dict:
    rd = _pick(run)
    if rd is None:
        return {}
    ev = read_events(rd)
    if not ev:
        return {"gates": [], "timeline": [], "station_seconds": {}, "by_model": {}, "by_station": {},
                "by_role": {}, "by_task": {}}
    t0 = _ts(ev[0]["ts"])
    timeline, gates = [], []
    by_model: dict[str, dict] = {}
    by_station: dict[str, int] = {}
    by_role: dict[str, int] = {}
    by_task: dict[str, int] = {}
    cp = cc = 0
    station, station_start = None, None
    station_seconds: dict[str, float] = {}
    for e in ev:
        d = e.get("data") or {}
        now = _ts(e["ts"])
        if e["type"] in ("phase_start", "station"):
            if station and station_start is not None:
                station_seconds[station] = round(station_seconds.get(station, 0) + now - station_start, 1)
            station = d.get("station") if e["type"] == "station" else e["phase"]
            station_start = now
        elif e["type"] == "run_end" and station:
            station_seconds[station] = round(station_seconds.get(station, 0) + now - station_start, 1)
            station = None
        if e["type"] == "llm_call":
            p, c = d.get("prompt_tokens", 0) or 0, d.get("completion_tokens", 0) or 0
            cp, cc = cp + p, cc + c
            timeline.append({"t": round(now - t0, 1), "prompt": cp, "completion": cc,
                             "role": d.get("role"), "task": e.get("task")})
            name = _model(d.get("model"))
            bm = by_model.setdefault(name, {"calls": 0, "errors": 0, "prompt": 0, "completion": 0, "_lat": 0})
            bm["calls"] += 1
            bm["prompt"] += p
            bm["completion"] += c
            bm["_lat"] += (d.get("latency_ms") or 0) / 1000
            key = station or "other"
            by_station[key] = by_station.get(key, 0) + p + c
            by_role[d.get("role", "?")] = by_role.get(d.get("role", "?"), 0) + p + c
            if e.get("task") is not None:
                by_task[f"task {e['task']}"] = by_task.get(f"task {e['task']}", 0) + p + c
        elif e["type"] in ("fallback", "rate_limit"):
            name = _model(d.get("frm") or d.get("model") or d.get("skipped"))
            by_model.setdefault(name, {"calls": 0, "errors": 0, "prompt": 0, "completion": 0, "_lat": 0})["errors"] += 1
        elif e["type"] == "test_result" and not d.get("held_back"):
            gates.append({"t": round(now - t0, 1), "ok": d.get("ok"), "task": e.get("task"),
                          "attempt": d.get("attempt"), "passed": d.get("passed"), "total": d.get("total")})
    for bm in by_model.values():
        lat = bm.pop("_lat")
        bm["avg_seconds"] = round(lat / bm["calls"], 1) if bm["calls"] else None
    return {"gates": gates, "timeline": timeline, "station_seconds": station_seconds, "by_model": by_model,
            "by_station": by_station, "by_role": by_role, "by_task": by_task}


@router.get("/task/{task_id}")
def api_task(task_id: int, run: str | None = None) -> dict:
    rd = _pick(run)
    if rd is None:
        raise HTTPException(404, "no run")
    s, ev = st.load(rd), read_events(rd)
    task = next((t for t in _tasks(rd, s, ev) if t["id"] == task_id), None)
    if not task:
        raise HTTPException(404, f"task {task_id} not found")
    mine = [e for e in ev if e.get("task") == task_id]
    attempts: dict[int, dict] = {}
    for e in mine:
        d = e.get("data") or {}
        n = d.get("attempt")
        if not n:
            continue
        a = attempts.setdefault(n, {"attempt": n, "model": None, "tokens": 0, "gate": None, "review": None,
                                    "retry": None, "edit_errors": None})
        if e["type"] == "llm_call":
            a["model"] = _model(d.get("model"))
            a["tokens"] += (d.get("prompt_tokens", 0) or 0) + (d.get("completion_tokens", 0) or 0)
        elif e["type"] == "test_result":
            a["gate"] = d
        elif e["type"] == "review":
            a["review"] = d
        elif e["type"] == "retry":
            a["retry"] = d.get("why")
        elif e["type"] == "edit_errors":
            a["edit_errors"] = d.get("errors")
    events = [x for x in (translate(e, rd) for e in mine) if x]
    diffs = []
    ws = s.extra.get("workspace") if s else None
    if ws and task.get("sha") and Path(ws, ".git").exists():
        from tools import git
        diffs.append({"sha": task["sha"][:7], "text": git._git(Path(ws), "show", "--stat", "--patch", task["sha"],
                                                                check=False)[:20000]})
    task["test_files"] = (s.extra.get("test_files", {}) if s else {}).get(str(task_id), [])
    return {"task": task, "attempts": [attempts[k] for k in sorted(attempts)], "diffs": diffs, "events": events}


class StartBody(BaseModel):
    problem: str
    repo: str | None = None
    options: dict = {}       # start-form run options (part of the input, not an intervention)


class AnswerBody(BaseModel):
    text: str


@router.post("/start")
def api_start(body: StartBody) -> dict:
    from control.api import _spawn
    from core.supervisor import create_run
    if not body.problem.strip():
        return {"ok": False, "error": "Paste a problem statement first."}
    runs = _all_runs()
    if runs and _alive(runs[0]):              # one run at a time: two would share (and exhaust) the model limits
        return {"ok": False, "error": f"Run {runs[0].name} is still going. Wait for it, or stop it first."}
    repo = (body.repo or "").strip() or None
    from core.repo import is_url
    if repo and not is_url(repo) and not Path(repo).exists():
        return {"ok": False, "error": f"Repo folder not found: {repo} (give a folder path or a git URL)"}
    _stop_all_apps()                         # a running app or its database would hold ports the run needs
    run_id = create_run(body.problem, None, mode="feature" if repo else "new", repo=repo, options=body.options)
    _spawn(run_id)
    return {"ok": True, "run": run_id}


def _latest_or_error():
    runs = _all_runs()
    if not runs:
        raise HTTPException(404, "no runs yet")
    return runs[0]


@router.post("/stop")
def api_stop() -> dict:
    rd = _latest_or_error()
    if not _alive(rd):
        return {"ok": False, "error": "The latest run is not running."}
    (rd / "control.json").write_text(json.dumps({"command": "stop"}), encoding="utf-8")
    return {"ok": True}       # the Supervisor logs the stop as a human intervention


@router.post("/restart")
def api_restart() -> dict:
    from control.api import _spawn
    rd = _latest_or_error()
    if _alive(rd):
        return {"ok": False, "error": "The latest run is still running."}
    _stop_all_apps()
    (rd / "control.json").unlink(missing_ok=True)
    EventLog(rd, rd.name).emit("human", action="restart")
    _spawn(rd.name)
    return {"ok": True}


class ChangeBody(BaseModel):
    text: str


@router.post("/change")
def api_change(body: ChangeBody) -> dict:
    """A change request from the organizers while the run is going (or after it finished: it reopens the run).
    Logged as a change_request event, not a human intervention."""
    from control.api import _spawn
    from core import changes
    if not body.text.strip():
        return {"ok": False, "error": "Paste the change request first."}
    rd = _latest_or_error()
    n = changes.submit(rd, body.text, source="control screen")
    if _alive(rd):
        return {"ok": True, "n": n, "note": "The running factory picks it up before its next task."}
    if changes.reopen_if_finished(rd):
        _spawn(rd.name)
        return {"ok": True, "n": n, "note": "The run had finished: it was reopened to build the change."}
    return {"ok": True, "n": n, "note": "Saved. It is applied when the run is restarted."}


class PdfBody(BaseModel):
    name: str = ""
    data_base64: str


@router.post("/extract-pdf")
def api_extract_pdf(body: PdfBody) -> dict:
    """The text of a PDF (problem statement or change request), for the screen to show before Start / Send.
    Read locally: 0 tokens, not an intervention. JSON with base64, so no multipart dependency."""
    import base64
    import binascii

    from core import pdf_input
    if len(body.data_base64) > pdf_input.MAX_BYTES * 4 // 3 + 4:
        return {"ok": False, "error": f"This PDF is over the {pdf_input.MAX_BYTES // 1024 // 1024} MB limit. "
                                      f"Paste the text instead."}
    try:
        data = base64.b64decode(body.data_base64, validate=True)
        text, pages = pdf_input.extract(data)
    except (binascii.Error, ValueError) as e:      # PdfInputError is a ValueError
        msg = str(e) if isinstance(e, pdf_input.PdfInputError) else "The file could not be uploaded. Try again."
        return {"ok": False, "error": msg}
    return {"ok": True, "text": text, "pages": pages, "chars": len(text)}


@router.post("/answer")
def api_answer(body: AnswerBody) -> dict:
    rd = _latest_or_error()
    open_q = q.open_questions(rd)
    if not open_q:
        return {"ok": False, "error": "The factory has no open question right now."}
    q.answer(rd, EventLog(rd, rd.name), open_q[-1]["id"], body.text)
    return {"ok": True}


# ---------------------------------------------------------------- added for themes (ui/README.md)
@router.get("/status")
def api_status(run: str | None = None) -> dict:
    """The status report in the organizers' style (core/status.py), as plain text."""
    rd = _pick(run)
    return {"run": rd.name if rd else None, "text": status_text(rd) if rd else "No run yet."}


@router.get("/report")
def api_report(run: str | None = None) -> dict:
    """The run's final report (SUMMARY.md) as Markdown, plus the link of its printable page (/report)."""
    rd = _pick(run)
    if rd is None:
        return {"run": None, "markdown": "", "print_url": None}
    return {"run": rd.name, "markdown": _doc(rd, "SUMMARY.md") or "", "print_url": f"/report?run={rd.name}"}


@router.get("/themes")
def api_themes() -> dict:
    """Control-screen themes (folders in control.themes_dir) and which one is configured."""
    ctl = config("factory").get("control", {})
    d = ROOT / ctl.get("themes_dir", "ui/themes")
    names = sorted(p.name for p in d.iterdir() if (p / "index.html").exists()) if d.exists() else []
    return {"themes": names, "current": os.environ.get("CONTROL_THEME") or ctl.get("theme", "default")}


def _app_parts(rd: Path):
    from core.build_loop import part_info
    from core.supervisor import Supervisor
    sup = Supervisor(rd.name)
    for role, stack in (sup.state.extra.get("parts") or {}).items():
        pdir, prof = part_info(sup, role, stack)
        yield role, pdir, prof


@router.get("/app")
def api_app(run: str | None = None) -> dict:
    """Is the built app running (started by POST /api/app/start; the run's final check stops it again)?"""
    rd = _pick(run)
    if rd is None:
        return {"run": None, "parts": []}
    import httpx
    out = []
    for info_file in sorted(rd.glob("app_*.json")):
        info = json.loads(info_file.read_text(encoding="utf-8"))
        url = info.get("url")
        try:
            up = httpx.get(url, timeout=1.5).status_code < 500
        except httpx.HTTPError:
            up = False
        out.append({"part": info_file.stem[4:], "running": up, "url": url, "docs_url": _docs_url(url, info.get("docs")),
                    "health_url": _docs_url(url, info.get("health"))})
    return {"run": rd.name, "parts": out}


def _run_db(rd: Path) -> Path | None:
    """The workspace of a run whose app needs its own database container (existing repo with docker compose)."""
    try:
        from core.supervisor import Supervisor
        return Supervisor(rd.name)._workspace_db()
    except Exception:  # noqa: BLE001
        return None


def _stop_app(rd: Path) -> list[str]:
    """Stop what the Run app button started for this run: every part's process tree, then its database container
    (only if the button started it: the marker app_db). Returns notes."""
    from tools import localrun
    notes = []
    for pid in rd.glob("app_*.pid"):
        localrun.stop(pid)
    marker = rd / "app_db"
    if marker.exists():
        from core import database
        ws = Path(marker.read_text(encoding="utf-8").strip())
        if ws.exists():
            ok = database.stop(ws, lambda *a, **k: None)
            notes.append("database stopped (docker compose down)" if ok else "database: could not stop it")
        marker.unlink(missing_ok=True)
    return notes


def _stop_all_apps() -> None:
    """Before a new run or another run's app: apps and databases started by the button hold the usual ports
    (5432, 5173, ...), which the next one needs."""
    for rd in _all_runs():
        if any(rd.glob("app_*.pid")) or (rd / "app_db").exists():
            _stop_app(rd)


@router.post("/app/start")
def api_app_start(run: str | None = None) -> dict:
    """Start the built app of a finished run on this machine. An existing repo with a docker compose database gets
    its database started first (the run stopped it at its end); Stop stops it again. Returns its URLs."""
    from tools import localrun
    rd = _pick(run)
    if rd is None:
        return {"ok": False, "error": "no run"}
    if _alive(rd):
        return {"ok": False, "error": "The run is still going; it starts the app itself at the end."}
    others = [r for r in _all_runs() if r != rd and (any(r.glob("app_*.pid")) or (r / "app_db").exists())]
    for r in others:                                 # one app at a time: they share the usual ports
        _stop_app(r)
    db = None
    ws = _run_db(rd)
    if ws:
        from core import database
        said = []
        up = database.start(ws, lambda kind, **k: said.append(k.get("what") or k.get("error") or ""))
        if up:
            (rd / "app_db").write_text(str(ws), encoding="utf-8")
        db = {"ok": up, "note": (said[-1] if said else "")[:300]}
    out, api_url = [], None
    for role, pdir, prof in sorted(_app_parts(rd), key=lambda x: x[0] == "frontend"):
        h = localrun.start_and_check(pdir, prof, rd / f"app_{role}.pid", api_url=api_url if role == "frontend" else None)
        if h.ok and role != "frontend":
            api_url = api_url or h.url
        out.append({"part": role, "ok": h.ok, "url": h.url, "docs_url": _docs_url(h.url, prof.get("docs")),
                    "health_url": _docs_url(h.url, prof.get("health")),
                    "reason": h.reason, "logs": (h.logs or "")[-800:]})
    return {"ok": any(p["ok"] for p in out), "parts": out, "database": db}


class CallBody(BaseModel):
    part: str = "backend"
    method: str = "GET"
    path: str = "/"
    body: str | None = None


def _running_url(rd: Path, part: str) -> str | None:
    f = rd / f"app_{part}.json"
    if ".." in part or "/" in part or "\\" in part or not f.exists():
        return None
    return json.loads(f.read_text(encoding="utf-8")).get("url")


@router.get("/app/endpoints")
def api_app_endpoints(run: str | None = None, part: str = "backend") -> dict:
    """The routes found in a part's code (core/api_routes.py), for the API explorer page (/explorer)."""
    from core.api_routes import discover
    rd = _pick(run)
    if rd is None:
        return {"run": None, "endpoints": []}
    pdir = next((d for role, d, _ in _app_parts(rd) if role == part), None)
    return {"run": rd.name, "part": part, "url": _running_url(rd, part),
            "endpoints": discover(pdir) if pdir and pdir.exists() else []}


@router.post("/app/call")
def api_app_call(body: CallBody, run: str | None = None) -> dict:
    """Try one request against the RUNNING part of this run (only its own local URL; nothing else is reachable)."""
    import httpx
    rd = _pick(run)
    url = _running_url(rd, body.part) if rd else None
    method = body.method.upper()
    if not url:
        return {"ok": False, "error": "This part is not running: press Run app first."}
    if method not in ("GET", "POST", "PUT", "PATCH", "DELETE") or not body.path.startswith("/") or "//" in body.path:
        return {"ok": False, "error": "bad request"}
    payload = None
    if body.body and body.body.strip():
        try:
            payload = json.loads(body.body)
        except ValueError:
            return {"ok": False, "error": "The body is not valid JSON."}
    t0 = time.monotonic()
    try:
        r = httpx.request(method, url.rstrip("/") + body.path, json=payload, timeout=10)
    except httpx.HTTPError as e:
        return {"ok": False, "error": f"no answer: {e}"[:300]}
    return {"ok": True, "status": r.status_code, "ms": int((time.monotonic() - t0) * 1000),
            "content_type": r.headers.get("content-type", ""), "text": r.text[:20000]}


def _docs_url(url: str | None, docs: str | None) -> str | None:
    """The app's API docs page (the stack profile's `docs` path), when its stack has one."""
    return url + docs if url and docs else None


@router.post("/app/stop")
def api_app_stop(run: str | None = None) -> dict:
    rd = _pick(run)
    if rd is None:
        return {"ok": False, "error": "no run"}
    return {"ok": True, "notes": _stop_app(rd)}



# ---------------------------------------------------------------- settings (core/ui_settings.py)
class SettingsBody(BaseModel):
    changes: dict


def _run_live() -> bool:
    runs = _all_runs()
    return bool(runs) and _alive(runs[0])


@router.get("/settings")
def api_settings() -> dict:
    """Editable settings (factory.yaml + agents.yaml whitelist): value, file default, changed. Changes apply from
    the next run; run_live says whether one is going now."""
    from core import ui_settings
    return ui_settings.payload(run_live=_run_live())


@router.put("/settings")
def api_settings_save(body: SettingsBody) -> dict:
    """Validate and save {path: value}; all or nothing. A value equal to the file's removes the override."""
    from fastapi import HTTPException

    from core import ui_settings
    ok, errors = ui_settings.save(body.changes)
    if not ok:
        raise HTTPException(status_code=422, detail={"errors": errors})
    return ui_settings.payload(run_live=_run_live())


@router.delete("/settings")
def api_settings_reset(path: str | None = None) -> dict:
    """Reset one field (?path=factory.budgets.task_attempts) or, without a path, all of them."""
    from core import ui_settings
    ui_settings.reset(path)
    return ui_settings.payload(run_live=_run_live())


# ---------------------------------------------------------------- providers, models, keys (core/local_models.py)
# Keys go to .env and providers/chains to config/local.yaml, both git-ignored. No endpoint ever returns a key value,
# and these only answer requests from this machine.
class KeyBody(BaseModel):
    value: str


class ProviderBody(BaseModel):
    name: str
    base_url: str
    label: str = ""


class ChainBody(BaseModel):
    name: str
    entries: list[str]


class ModelBody(BaseModel):
    provider: str
    model: str
    tpm: int = 0
    tpd: int = 0
    chain: str = ""


def _local_only(request) -> None:
    from fastapi import HTTPException
    host = (request.client.host if request.client else "") or ""
    if host not in ("127.0.0.1", "::1", "localhost", "testclient"):
        raise HTTPException(status_code=403, detail="keys and providers can only be changed from this machine")


def _bad(e: Exception):
    from fastapi import HTTPException
    return HTTPException(status_code=404 if isinstance(e, KeyError) else 422, detail={"message": str(e).strip("'")})


@router.get("/providers")
def api_providers(request: Request) -> dict:
    """Providers with their keys (name, set, last 4 characters: never the value), chains, limits, known models."""
    _local_only(request)
    from core import local_models
    return local_models.payload()


@router.post("/providers")
def api_provider_add(body: ProviderBody, request: Request) -> dict:
    _local_only(request)
    from core import local_models
    try:
        local_models.add_provider(body.name, body.base_url, body.label)
    except (ValueError, KeyError) as e:
        raise _bad(e) from None
    return local_models.payload()


@router.delete("/providers/{name}")
def api_provider_delete(name: str, request: Request) -> dict:
    _local_only(request)
    from core import local_models
    try:
        local_models.delete_provider(name)
    except (ValueError, KeyError) as e:
        raise _bad(e) from None
    return local_models.payload()


@router.post("/providers/{name}/keys")
def api_key_add(name: str, body: KeyBody, request: Request) -> dict:
    """Save a key to .env; the reply names the variable and its last 4 characters only."""
    _local_only(request)
    from core import local_models
    try:
        return local_models.add_key(name, body.value)
    except (ValueError, KeyError) as e:
        raise _bad(e) from None


@router.delete("/keys/{var}")
def api_key_delete(var: str, request: Request) -> dict:
    _local_only(request)
    from core import local_models
    try:
        local_models.delete_key(var)
    except (ValueError, KeyError) as e:
        raise _bad(e) from None
    return {"ok": True}


@router.post("/keys/{var}/test")
def api_key_test(var: str, request: Request) -> dict:
    _local_only(request)
    from core import local_models
    return local_models.test_key(var)


@router.put("/chains")
def api_chain_save(body: ChainBody, request: Request) -> dict:
    _local_only(request)
    from core import local_models
    try:
        local_models.set_chain(body.name, body.entries)
    except (ValueError, KeyError) as e:
        raise _bad(e) from None
    return local_models.payload()


@router.delete("/chains/{name}")
def api_chain_reset(name: str, request: Request) -> dict:
    _local_only(request)
    from core import local_models
    local_models.reset_chain(name)
    return local_models.payload()


@router.post("/models")
def api_model_add(body: ModelBody, request: Request) -> dict:
    _local_only(request)
    from core import local_models
    try:
        local_models.add_model(body.provider, body.model, body.tpm, body.tpd, body.chain)
    except (ValueError, KeyError) as e:
        raise _bad(e) from None
    return local_models.payload()


# ---------------------------------------------------------------- git & github (core/git_settings.py)
class IdentityBody(BaseModel):
    name: str = ""
    email: str = ""


class GitTestBody(BaseModel):
    repo: str = ""


@router.get("/git")
def api_git(request: Request) -> dict:
    """Token status (set, last 4: never the value), commit name and email, push default."""
    _local_only(request)
    from core import git_settings
    return git_settings.status()


@router.post("/git/token")
def api_git_token(body: KeyBody, request: Request) -> dict:
    _local_only(request)
    from core import git_settings
    try:
        return git_settings.set_token(body.value)
    except ValueError as e:
        raise _bad(e) from None


@router.delete("/git/token")
def api_git_token_delete(request: Request) -> dict:
    _local_only(request)
    from core import git_settings
    git_settings.delete_token()
    return {"ok": True}


@router.put("/git/identity")
def api_git_identity(body: IdentityBody, request: Request) -> dict:
    _local_only(request)
    from core import git_settings
    try:
        return git_settings.set_identity(body.name, body.email)
    except ValueError as e:
        raise _bad(e) from None


@router.post("/git/test")
def api_git_test(body: GitTestBody, request: Request) -> dict:
    _local_only(request)
    from core import git_settings
    return git_settings.test(body.repo)


@router.post("/git/login")
def api_git_login(request: Request) -> dict:
    """Browser sign-in for the GitHub CLI: returns the one-time code to enter at github.com/login/device."""
    _local_only(request)
    from core import git_settings
    try:
        return git_settings.start_login()
    except ValueError as e:
        raise _bad(e) from None


@router.get("/git/login")
def api_git_login_state(request: Request) -> dict:
    _local_only(request)
    from core import git_settings
    return git_settings.login_state()


@router.delete("/git/login")
def api_git_login_cancel(request: Request) -> dict:
    _local_only(request)
    from core import git_settings
    git_settings.cancel_login()
    return {"ok": True}


@router.post("/git/use-gh")
def api_git_use_gh(request: Request) -> dict:
    """git uses the GitHub CLI's login for github.com (gh auth setup-git): only on an explicit click."""
    _local_only(request)
    from core import git_settings
    try:
        return {"git_helper": git_settings.use_gh_for_git()}
    except ValueError as e:
        raise _bad(e) from None

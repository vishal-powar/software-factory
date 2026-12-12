"""The status report: a short block in the organizers' style, built from the event log (no model call).

    # status · team Bot the Builders · 14:45
    task: 3 of 7 · cleaning costs
    station: test (try 2)
    tests: 14 of 16 passing
    commits: 23 so far
    cost: $0.00 (free models; $0.84 at paid prices) · 182,340 tokens
    stuck on: nothing
    changes: 1 received · 1 delivered
    interventions: 0
    time: 38 min so far · deadline 16:20

Used by the control screen (GET /api/status), `python factory.py status <run-id>`, runs/<id>/status.md
(rewritten every minute while a run is going) and the top of SUMMARY.md.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from core import state as st
from core.events import read_events
from core.metrics import compute
from core.settings import config


def _local(ts: str) -> datetime:
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc).astimezone()


def status_text(rd: Path) -> str:
    rd = Path(rd)
    events = read_events(rd)
    s = st.load(rd)
    m = compute(events)
    team = config("factory").get("control", {}).get("team_display", "factory")
    tasks = [t for t in (s.tasks if s else []) if t.status != "dropped"]
    done = sum(t.status == "done" for t in tasks)

    cur = next((t for t in tasks if s and t.id == s.current_task), None)
    if cur:
        task_line = f"{tasks.index(cur) + 1} of {len(tasks)} · {cur.title}"
    elif tasks:
        task_line = f"{done} of {len(tasks)} done"
    else:
        task_line = "not planned yet"

    station = "-"
    for e in reversed(events):
        if e["type"] == "station":
            d = e.get("data") or {}
            station = str(d.get("station")) + (f" (try {d['attempt']})" if d.get("attempt") else "")
            break
        if e["type"] == "phase_start":
            station = e.get("phase") or "-"
            break
    if s and s.status in ("done", "timeout", "failed", "stopped"):
        station = f"finished ({s.status})"

    tests = "-"
    finished = bool(s and s.status in ("done", "timeout", "failed", "stopped"))
    if (finished or (s and s.phase in ("integration", "deliver"))) and m["tests"]["total"]:
        t = m["tests"]                                 # final results, all parts added up
        tests = f"{t['passed']} of {t['total']} passing"
        if t.get("already_failing"):
            tests += f" ({t['already_failing']} failing before we started)"
    for e in ([] if tests != "-" else reversed(events)):
        if e["type"] == "test_result" and not (e.get("data") or {}).get("held_back"):
            d = e["data"]
            tests = f"{d.get('passed')} of {d.get('total')} passing"
            if d.get("already_failing"):
                tests += f" ({d['already_failing']} failing before we started)"
            break

    stuck = [t for t in tasks if t.status == "stuck"]
    stuck_line = "nothing" if not stuck else "; ".join(f"task {t.id} ({t.stuck_reason})" for t in stuck)
    commits = sum(1 for e in events if e["type"] == "commit")
    changes = f"{m.get('change_requests', 0)} received · {m.get('changes_applied', 0)} applied"
    delivered = sum(1 for c in m.get("change_timeline", []) if c.get("delivered"))
    if m.get("change_requests"):
        changes += f" · {delivered} delivered"

    elapsed = m["time"]["elapsed_seconds"] or 0
    active = m["time"].get("active_seconds") or elapsed
    time_line = f"{int(active // 60)} min working"
    if elapsed - active > 60:
        time_line += f" ({int(elapsed // 60)} min since the start, including waiting for a change request)"
    opts = rd / "options.json"
    if opts.exists():
        import json
        dl = json.loads(opts.read_text(encoding="utf-8")).get("deadline")
        if dl:
            time_line += f" · deadline {dl}"
    now = datetime.now().strftime("%H:%M")
    lines = [
        f"# status · team {team} · {now}",
        f"task: {task_line}",
        f"station: {station}",
        f"tests: {tests}",
        f"commits: {commits} so far",
        f"cost: ${m['cost_usd']:.2f} (free models; ${m['equivalent_cost_usd']:.2f} at paid prices) · "
        f"{m['tokens']['total']:,} tokens",
        f"stuck on: {stuck_line}",
    ]
    if m.get("change_requests"):
        lines.append(f"changes: {changes}")
    lines += [f"interventions: {m['human_interventions']}", f"time: {time_line}"]
    if m.get("health") and m["health"].get("ok"):
        lines.append("app: check passed (it started and answered, then was stopped; Run app starts it)")
    return "\n".join(lines)


def write_status(rd: Path) -> None:
    try:
        (Path(rd) / "status.md").write_text(status_text(rd) + "\n", encoding="utf-8")
    except Exception:  # noqa: BLE001 - a status file must never break a run
        pass

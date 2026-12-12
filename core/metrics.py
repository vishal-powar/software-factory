"""Computes every control-screen number from the event log.

To add a metric: emit a new event type somewhere, then add a few lines here.
The output is written to runs/<id>/metrics.json and served by the Control API.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

from core.events import read_events
from core.settings import config


def _ts(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S.%fZ")


def _cr_timeline(crs: dict, done_at: dict) -> list[dict]:
    out = []
    for n, c in sorted(crs.items(), key=lambda x: x[0] or 0):
        tasks = c.get("tasks", [])
        delivered = max((done_at[t] for t in tasks if t in done_at), default=None) \
            if tasks and all(t in done_at for t in tasks) else None
        if c.get("applied") and not tasks:
            delivered = c["applied"]                   # nothing to build (e.g. folded into the problem)
        mins = round((_ts(delivered) - _ts(c["received"])).total_seconds() / 60, 1) \
            if delivered and c.get("received") else None
        out.append({"n": n, "received": c.get("received"), "applied": c.get("applied"), "delivered": delivered,
                    "minutes_to_deliver": mins, "tasks": tasks, "dropped": c.get("dropped", []),
                    "new_criteria": c.get("new_criteria", []), "replaced": c.get("replaced", [])})
    return out


def _status(events: list[dict]) -> str:
    """The run's status from its log: the last run_end's status, unless a new segment started after it."""
    for e in reversed(events):
        if e["type"] == "run_end":
            return (e.get("data") or {}).get("status") or "done"
        if e["type"] == "run_start":
            return "running"
    return "running" if events else "empty"


def compute(events: list[dict]) -> dict:
    tokens_in = tokens_out = 0
    by_role: dict[str, int] = defaultdict(int)
    by_model: dict[str, int] = defaultdict(int)
    phase_start: dict[str, datetime] = {}
    phase_secs: dict[str, float] = {}
    counts: Counter = Counter()
    error_hashes: Counter = Counter()
    tests = {"passed": 0, "total": 0, "criteria_covered": 0, "criteria_total": 0,
             "held_back_passed": None, "held_back_total": None}
    health = None
    stuck: list[dict] = []
    review = {"tasks": 0, "approved": 0, "blockers": 0, "majors": 0, "minors": 0, "ai_reviews": 0,
              "fixed_by_builder": 0}
    final_parts: dict[str, dict] = {}              # last final test result of each part (backend, frontend)
    held_parts: dict[str, dict] = {}
    crs: dict[int, dict] = {}                      # change request timeline: received -> applied -> delivered
    task_done_at: dict = {}

    for e in events:
        t, d = e["type"], e.get("data") or {}
        counts[t] += 1
        if t == "llm_call":
            pi, po = d.get("prompt_tokens", 0) or 0, d.get("completion_tokens", 0) or 0
            tokens_in += pi
            tokens_out += po
            by_role[d.get("role", "?")] += pi + po
            by_model[d.get("model", "?")] += pi + po
        elif t == "phase_start":
            phase_start[e["phase"]] = _ts(e["ts"])
        elif t == "phase_end" and e["phase"] in phase_start:
            phase_secs[e["phase"]] = round((_ts(e["ts"]) - phase_start[e["phase"]]).total_seconds(), 1)
        elif t == "retry" and d.get("error_hash"):
            error_hashes[(e.get("task"), d["error_hash"])] += 1
        elif t == "test_result":
            if d.get("part") and (d.get("final") or d.get("held_back")):
                (held_parts if d.get("held_back") else final_parts)[d["part"]] = d   # latest per part
            if d.get("held_back"):
                tests["held_back_passed"], tests["held_back_total"] = d.get("passed"), d.get("total")
            else:
                tests["passed"], tests["total"] = d.get("passed", 0), d.get("total", 0)
                tests["already_failing"] = d.get("already_failing", 0)
                if "criteria_total" in d:
                    tests["criteria_covered"] = d.get("criteria_covered", 0)
                    tests["criteria_total"] = d["criteria_total"]
        elif t == "health":
            parts = [p for p in (health or {}).get("parts", []) if p["part"] != d.get("part")]
            parts.append({"part": d.get("part"), "ok": d.get("ok"), "url": d.get("url"), "image": d.get("image")})
            front = next((p for p in parts if p["part"] == "frontend" and p["ok"]), None)
            health = {"ok": all(p["ok"] for p in parts), "url": (front or next((p for p in parts if p["ok"]),
                      parts[-1]))["url"], "parts": parts}
        elif t == "review" and "blockers" in d:
            if d.get("final"):
                review["tasks"] += 1
                review["approved"] += int(bool(d.get("approve")))
                review["blockers"] += d.get("blockers", 0)
                review["majors"] += d.get("majors", 0)
                review["minors"] += d.get("minors", 0)
                review["ai_reviews"] += int(bool(d.get("ai")))
            else:
                review["fixed_by_builder"] += 1          # blockers sent back to the builder
        elif t == "change_request":
            crs.setdefault(d.get("n"), {})["received"] = e["ts"]
        elif t == "change_applied":
            c = crs.setdefault(d.get("n"), {})
            c.update(applied=e["ts"], tasks=sorted(set(d.get("tasks", [])) | set(d.get("edited", []))),
                     dropped=d.get("dropped", []), new_criteria=d.get("new_criteria", []),
                     replaced=d.get("replaced", []))
        elif t == "task_done":
            task_done_at[e.get("task")] = e["ts"]
        elif t == "stuck":
            stuck.append({"task": e.get("task"), "reason": d.get("reason")})

    if final_parts:      # an app of several parts: add them up (each part used to overwrite the other)
        fp = list(final_parts.values())
        tests["passed"] = sum(p.get("passed", 0) for p in fp)
        tests["total"] = sum(p.get("total", 0) for p in fp)
        tests["already_failing"] = sum(p.get("already_failing", 0) for p in fp)
        ctotal = max(p.get("criteria_total", 0) for p in fp)
        unc = None
        for p in fp:                                   # uncovered = not covered by ANY part
            u = set(p.get("uncovered", []))
            unc = u if unc is None else unc & u
        tests["criteria_total"], tests["criteria_covered"] = ctotal, ctotal - len(unc or set())
    if held_parts:
        tests["held_back_passed"] = sum(p.get("passed", 0) for p in held_parts.values())
        tests["held_back_total"] = sum(p.get("total", 0) for p in held_parts.values())

    # time: from the first start to now/the last end. A reopened run (change request after it finished) has
    # several start..end segments; "active" adds up only the segments (not the wait in between).
    elapsed, active, seg_start = None, 0.0, None
    for e in events:
        if e["type"] == "run_start":
            seg_start = _ts(e["ts"])
        elif e["type"] == "run_end" and seg_start:
            active += (_ts(e["ts"]) - seg_start).total_seconds()
            seg_start = None
    if events and any(e["type"] == "run_start" for e in events):
        first = next(e for e in events if e["type"] == "run_start")
        elapsed = round((_ts(events[-1]["ts"]) - _ts(first["ts"])).total_seconds(), 1)
        if seg_start:                                  # still going (or writing its report right now)
            active += (_ts(events[-1]["ts"]) - seg_start).total_seconds()
    active = round(active, 1)

    price = config("factory").get("price_table_usd_per_million", {}).get("default", {"input": 0, "output": 0})
    equiv_cost = tokens_in / 1e6 * price["input"] + tokens_out / 1e6 * price["output"]

    repeated_errors = sum(1 for n in error_hashes.values() if n >= 2)
    return {
        "tokens": {"prompt": tokens_in, "completion": tokens_out, "total": tokens_in + tokens_out,
                   "by_role": dict(by_role), "by_model": dict(by_model)},
        "cost_usd": 0.0,                                   # free models only
        "equivalent_cost_usd": round(equiv_cost, 4),       # what it would cost at the price table
        "time": {"elapsed_seconds": elapsed, "active_seconds": active, "by_phase_seconds": phase_secs},
        "llm_calls": counts["llm_call"],
        "human_interventions": counts["human"] + counts["answer"],
        "review": review,
        "guards": [{"guard": (e.get("data") or {}).get("guard"), "what": (e.get("data") or {}).get("what")}
                   for e in events if e["type"] == "guard"],
        "change_requests": counts["change_request"],     # organizer input, not interventions
        "change_timeline": _cr_timeline(crs, task_done_at),
        "changes_applied": counts["change_applied"],
        "start_options": counts["run_option"] + counts["override"],      # input, not interventions
        "pre_run_overrides": counts["run_option"] + counts["override"],  # old name, kept for compatibility
        "loops": {"retries": counts["retry"], "repeated_errors": repeated_errors,
                  "stuck": counts["stuck"]},
        "fallbacks": counts["fallback"],
        "rate_limits": counts["rate_limit"],
        "commits": counts["commit"],
        "reverts": counts["revert"],
        "tests": tests,
        "health": health,
        "stuck_tasks": stuck,
        "status": _status(events),
    }


def compute_for_run(run_dir: Path) -> dict:
    return compute(read_events(run_dir))

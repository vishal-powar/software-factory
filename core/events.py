"""The event log: one JSON line per thing that happens in a run.

Every metric on the control screen is computed from this file (runs/<id>/events.jsonl),
so the numbers are honest and adding a metric only needs a new event type + a query.

Event shape:
    {"ts": "...Z", "run": "r-...", "seq": 12, "phase": "build", "task": 3,
     "type": "retry", "data": {...}}

Event types used by the factory (keep this list in sync with docs/handbook/04-events.md):
    run_start, run_end, phase_start, phase_end, doc_written,
    llm_call, fallback, rate_limit, retry, stuck, task_start, task_done,
    test_result, commit, revert, health, question, answer, human, override, error
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.settings import mask

_lock = threading.Lock()


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


class EventLog:
    def __init__(self, run_dir: Path, run_id: str):
        self.path = Path(run_dir) / "events.jsonl"
        self.run_id = run_id
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._seq = self._last_seq()

    def _last_seq(self) -> int:
        if not self.path.exists():
            return 0
        last = 0
        with open(self.path, encoding="utf-8") as f:
            for line in f:
                try:
                    last = json.loads(line).get("seq", last)
                except json.JSONDecodeError:
                    continue
        return last

    def emit(self, type: str, phase: str | None = None, task: int | None = None, **data: Any) -> dict:
        with _lock:
            self._seq += 1
            event = {
                "ts": now_iso(),
                "run": self.run_id,
                "seq": self._seq,
                "phase": phase,
                "task": task,
                "type": type,
                "data": data,
            }
            line = mask(json.dumps(event, default=str, ensure_ascii=False))
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
            if os.environ.get("FACTORY_CONSOLE") == "1":
                _print(event)
            return event


def _print(e: dict) -> None:
    """One short line per step in the terminal (python factory.py run/resume). The dashboard shows more."""
    d, t = e.get("data") or {}, e["type"]
    task = f"task {e['task']} " if e.get("task") is not None else ""
    msg = {
        "phase_start": lambda: f"== {e['phase']}",
        "station": lambda: f"{task}{d.get('station')}" + (f" (try {d['attempt']})" if d.get("attempt") else ""),
        "llm_call": lambda: f"{task}{d.get('role')} · {d.get('model')} · "
                            f"{(d.get('prompt_tokens') or 0) + (d.get('completion_tokens') or 0)} tokens · "
                            f"{round((d.get('latency_ms') or 0) / 1000)}s",
        "test_result": lambda: f"{task}gate {'PASS' if d.get('ok') else 'FAIL'} {d.get('passed')}/{d.get('total')} tests"
                               + (f", {d.get('regressions')} regressions" if d.get("regressions") else "")
                               + ("" if d.get("lint_ok", True) else ", lint errors")
                               + (" (held-back)" if d.get("held_back") else "")
                               + (f", {d['already_failing']} already failing before the factory"
                                  if d.get("already_failing") else ""),
        "retry": lambda: f"{task}retry: {str(d.get('why', ''))[:90].splitlines()[0] if d.get('why') else ''}",
        "fallback": lambda: f"{task}fallback: {d.get('frm') or d.get('skipped')} -> {d.get('to', 'next')} "
                            f"({str(d.get('reason', ''))[:60].splitlines()[0] if d.get('reason') else ''})",
        "task_done": lambda: f"{task}DONE {str(d.get('sha', ''))[:7]}",
        "task_partial": lambda: f"{task}PARTIAL ({d.get('failing')} new tests failing)",
        "stuck": lambda: f"{task}STUCK: {d.get('reason')}",
        "health": lambda: f"app {'RUNNING at ' + str(d.get('url')) if d.get('ok') else 'check: ' + str(d.get('reason'))}",
        "change_request": lambda: f"CHANGE REQUEST {d.get('n')} received: {str(d.get('preview', ''))[:80]}",
        "change_applied": lambda: f"change {d.get('n')} applied: new criteria {d.get('new_criteria') or '-'}, "
                                  f"replaced {d.get('replaced') or '-'}, edited tasks {d.get('edited') or '-'}, "
                                  f"dropped {d.get('dropped') or '-'}, added (next) {d.get('tasks') or '-'}",
        "notice": lambda: f"{task}{d.get('what')}",
        "reopened": lambda: f"run reopened: {d.get('reason')}",
        "budget": lambda: f"{task}BUDGET: {d.get('what')}",
        "guard": lambda: f"{task}GUARD ({d.get('guard')}): {d.get('what')}",
        "run_end": lambda: f"== run {d.get('status')}",
        "error": lambda: f"{task}note: {str(d.get('error', ''))[:100]}",
    }.get(t)
    if msg:
        try:
            local = datetime.strptime(e["ts"], "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc).astimezone()
            print(f"{local:%H:%M:%S}  {msg()}", flush=True)
        except Exception:  # noqa: BLE001 - printing must never break a run
            pass


def read_events(run_dir: Path) -> list[dict]:
    path = Path(run_dir) / "events.jsonl"
    if not path.exists():
        return []
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return out

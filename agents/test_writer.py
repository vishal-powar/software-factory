"""The Test Writer: writes tests for one task BEFORE the code exists.

Two sets per task (see docs/handbook/05-quality.md, held-back tests):
- visible tests, written into the app's tests/ folder; the Builder works against them;
- held-back tests, stored in runs/<id>/held_back/ and NEVER shown to the Builder; they run once at the end
  as our stand-in for the judges' hidden tests.

Every test is named after the acceptance criterion it checks (test_ac_3_...), which gives traceability.
"""
from __future__ import annotations

from pathlib import Path

from agents.base import run_agent
from core.events import EventLog


def write_tests(part_dir: Path, task: dict, criteria: list[dict], example_test: str, conventions: str,
                *, log: EventLog, feedback: str = "", existing_tests: str = "") -> dict:
    """Returns {"visible": [{"path","content"}], "held_back": [{"path","content"}]}.
    feedback: errors from the previous attempt's tests (lint / import / collection), so the writer can fix them."""
    out = run_agent("test_writer", {
        "task": task, "criteria": criteria, "example_test": example_test, "conventions": conventions,
        "existing_tests": existing_tests or "(none found)",
        "feedback": ("Your previous tests must be fixed before anything is built. Fix exactly this (and import "
                     "everything you use):\n" + feedback) if feedback else "",
    }, log=log, phase="build", task=task["id"])
    visible = [f for f in out.get("files", []) if _safe(f.get("path", ""))]
    held = [f for f in out.get("held_back", []) if _safe(f.get("path", ""))]
    return {"visible": visible, "held_back": held}


def _safe(path: str) -> bool:
    p = Path(path)
    return bool(path) and not p.is_absolute() and ".." not in p.parts      # the factory picks the real file name

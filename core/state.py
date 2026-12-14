"""Run state, saved to runs/<id>/state.json after every change.

If the process dies, `factory.py resume <run-id>` loads this file and continues
from the first phase that is not done, and inside Build from the first task not done.
Writes are atomic (write a temp file, then rename) so a crash never leaves half a file.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class Task(BaseModel):
    id: int
    title: str
    criteria: list[str] = Field(default_factory=list)   # acceptance-criterion ids, e.g. ["AC-1"]
    files: list[str] = Field(default_factory=list)
    part: str = "backend"                                # which blueprint part it belongs to
    status: str = "waiting"          # waiting | building | testing | done | stuck | unverified | dropped
    attempts: int = 0
    stuck_reason: str | None = None
    sha: str | None = None                               # commit that delivered the task
    changes: list[int] = Field(default_factory=list)     # change requests that added or edited this task
    depends_on: list[int] = Field(default_factory=list)    # tasks whose code this one needs (checked: sizing.py)
    soft_depends_on: list[int] = Field(default_factory=list)  # other parts it talks to through the API contract:
                                                         # built even when they fail (sizing.verify_deps)
    update_tests: list[str] = Field(default_factory=list)  # existing test files this task may change
                                                         # (a change request replaced the behaviour they check)


class RunState(BaseModel):
    run_id: str
    mode: str = "new"                     # new | feature
    status: str = "created"               # created | running | paused | stopped | done | failed
    phase: str | None = None              # current phase
    phases_done: list[str] = Field(default_factory=list)
    tasks: list[Task] = Field(default_factory=list)
    current_task: int | None = None
    green_sha: str | None = None          # last commit where everything passed
    baseline_tests: list[str] = Field(default_factory=list)
    stuck_on: str | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


def save(run_dir: Path, state: RunState) -> None:
    path = Path(run_dir) / "state.json"
    tmp = path.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(state.model_dump_json(indent=2))
    # Windows refuses to replace a file another program has open at that instant (the control screen reads
    # state.json every few seconds, antivirus scans it): retry for up to ~3 s instead of crashing the run.
    for i in range(30):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if i == 29:
                raise
            time.sleep(0.1)


def load(run_dir: Path) -> RunState | None:
    path = Path(run_dir) / "state.json"
    if not path.exists():
        return None
    for i in range(20):                       # the writer may be replacing the file right now (Windows)
        try:
            with open(path, encoding="utf-8") as f:
                return RunState.model_validate(json.load(f))
        except (PermissionError, json.JSONDecodeError):
            if i == 19:
                raise
            time.sleep(0.1)
    return None

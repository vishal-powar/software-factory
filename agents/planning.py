"""The three planning agents: Requirements, Architect, Planner.

Each turns the previous phase's output into a document the next phase reads:
    problem statement -> requirements.md (+ requirements.json)
    requirements      -> blueprint.yaml + design.md
    requirements + blueprint -> plan.md (+ tasks in state.json)
"""
from __future__ import annotations


import yaml

from agents.base import run_agent
from core.events import EventLog
from core.settings import config
from core.settings import path_setting


def requirements(spec_text: str, *, log: EventLog, context: str = "") -> dict:
    return run_agent("requirements", {"spec": spec_text, "context": context or "(none: a new app)"},
                     log=log, phase="requirements")


def architect(spec_text: str, reqs: dict, *, log: EventLog) -> dict:
    catalog = (path_setting("stacks") / "catalog.yaml").read_text(encoding="utf-8")
    patterns_dir = path_setting("standards") / "ui-patterns"
    patterns = sorted(p.stem for p in patterns_dir.glob("*.md")) if patterns_dir.exists() else []
    return run_agent("architect", {"spec": spec_text, "requirements": reqs, "catalog": catalog,
                                   "ui_patterns": ", ".join(patterns) or "generic"},
                     log=log, phase="architecture")


def planner(reqs: dict, blueprint: dict, *, log: EventLog, context: str = "") -> dict:
    from tools.runner import load_profile
    provided = []
    for part in blueprint.get("parts", []):
        try:
            provided += [f"{part['role']}: {p}" for p in load_profile(part["stack"]).get("provides", [])]
        except (OSError, KeyError):
            pass
    return run_agent("planner", {"requirements": reqs, "blueprint": blueprint,
                                 "provided": "\n".join(f"- {p}" for p in provided) or "- (nothing)",
                                 "max_tasks": str(config("factory")["budgets"].get("max_tasks", 6)),
                                 "context": context or "(none: a new app from templates)"},
                     log=log, phase="plan")


# ---------- documents written for judges and for the next phase ----------

def requirements_md(r: dict) -> str:
    lines = [f"# Requirements: {r.get('title', 'App')}", "", r.get("summary", ""), "", "## User stories", ""]
    for s in r.get("stories", []):
        lines.append(f"- {s}")
    lines += ["", "## Acceptance criteria", "", "| Id | Criterion |", "| --- | --- |"]
    for c in r.get("criteria", []):
        note = (f" *(replaced by {c['superseded_by']})*" if c.get("superseded_by") else
                f" *(from change request {c['from_change']})*" if c.get("from_change") else "")
        text = f"~~{c['text']}~~" if c.get("superseded_by") else c["text"]
        lines.append(f"| {c['id']} | {text}{note} |")
    if r.get("ui"):
        lines += ["", "## UI specification", ""] + [f"- {u}" for u in r["ui"]]
    if r.get("non_functional"):
        lines += ["", "## Non-functional", ""] + [f"- {n}" for n in r["non_functional"]]
    if r.get("assumptions"):
        lines += ["", "## Assumptions", ""] + [f"- {a}" for a in r["assumptions"]]
    return "\n".join(lines) + "\n"


def design_md(bp: dict, arch: dict) -> str:
    lines = ["# Design", "", "## Blueprint", "", "```yaml", yaml.safe_dump(bp, sort_keys=False).rstrip(), "```"]
    if arch.get("data_model"):
        lines += ["", "## Data model", ""] + [f"- {d}" for d in arch["data_model"]]
    if arch.get("endpoints"):
        lines += ["", "## API", "", "| Method | Path | Purpose |", "| --- | --- | --- |"]
        for e in arch["endpoints"]:
            lines.append(f"| {e.get('method','')} | `{e.get('path','')}` | {e.get('purpose','')} |")
    return "\n".join(lines) + "\n"


def plan_md(plan: dict) -> str:
    lines = ["# Plan", "", "| # | Task | Part | Criteria | Files | Needs |", "| --- | --- | --- | --- | --- | --- |"]
    for t in plan.get("tasks", []):
        lines.append(f"| {t['id']} | {t['title']} | {t.get('part','backend')} | "
                     f"{', '.join(t.get('criteria', []))} | {', '.join(t.get('files', []))} | "
                     f"{', '.join(str(d) for d in t.get('depends_on') or []) or '-'}"
                     + (f" (talks to {', '.join(map(str, t['soft_depends_on']))} via the API contract)"
                        if t.get("soft_depends_on") else "") + " |")
    return "\n".join(lines) + "\n"

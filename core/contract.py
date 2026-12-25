"""The API contract step (existing-repo mode, right after the plan): one small call decides the method, path, request
and reply of every new endpoint, and restates backend criteria as API behaviour.

Final run fc61: nothing decided the new API. The test writer invented POST /voyages/:id/auto-plan with
{selectedOrderIds} and a {plan: {safetySatisfied}} reply, the builder had to guess the same shape, and a UI criterion
("Clicking Generate plan ...") was handed to a backend task as it was. Now the test writer, the builder and the
frontend tasks all read docs/contract.md. The step never stops a run: a failed call means no contract, as before.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from core.settings import config


def enabled() -> bool:
    return bool(((config("factory").get("quality") or {}).get("contract", True)))


def make(sup) -> dict:
    """Run the contract agent for the plan in sup.state.tasks; write docs/contract.json + contract.md. {} on failure."""
    if not (sup.existing_repo and enabled()):
        return {}
    roles = {t.part for t in sup.state.tasks}
    if "backend" not in roles:
        return {}
    from agents.base import run_agent
    from core import test_context as tc
    from core.build_loop import part_info
    try:
        pdir, _ = part_info(sup, "backend", "existing")
        reqs = sup.read_json("requirements.json")
        files = [f for t in sup.state.tasks if t.part == "backend" for f in t.files]
        out = run_agent("contract", {
            "routes": tc.route_index(pdir, files, 2400) or "(none found)",
            "plan": json.dumps([{"id": t.id, "part": t.part, "title": t.title, "criteria": t.criteria,
                                 "files": t.files} for t in sup.state.tasks], indent=1),
            "criteria": "\n".join(f"- {c['id']}: {c['text']}" for c in reqs.get("criteria", [])),
            # the types of ids and fields: without them the contract said string for integer ids (rerun 309a)
            "data": tc.data_model(pdir, " ".join([" ".join([t.title, *t.files]) for t in sup.state.tasks]
                                                 + [c["text"] for c in reqs.get("criteria", [])])) or "(none found)",
            "context": sup.repo_context()[:3000] or "(none)"}, log=sup.log, phase="plan")
    except Exception as e:  # noqa: BLE001 - optional step
        sup.log.emit("notice", phase="plan", what=f"API contract skipped: {e}"[:300])
        return {}
    c = {"endpoints": [e for e in out.get("endpoints") or [] if isinstance(e, dict) and e.get("path")],
         "api_criteria": {str(k): str(v) for k, v in (out.get("api_criteria") or {}).items() if v}}
    (sup.rd / "docs").mkdir(exist_ok=True)
    (sup.rd / "docs" / "contract.json").write_text(json.dumps(c, indent=2), encoding="utf-8")
    sup.doc("contract.md", to_md(c), "plan")
    return c


def load(rd: Path) -> dict:
    p = Path(rd) / "docs" / "contract.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except ValueError:
        return {}


def to_md(c: dict) -> str:
    lines = ["# API contract", "", "Decided once after the plan; tests, backend and frontend tasks follow it.", ""]
    for e in c.get("endpoints") or []:
        lines += [f"## {e.get('method', '?')} {e.get('path')}" + (f" (task {e['task']})" if e.get("task") else ""),
                  f"- request: {e.get('request') or '-'}", f"- response: {e.get('response') or '-'}"]
        if e.get("errors"):
            lines.append(f"- errors: {e['errors']}")
        if e.get("notes"):
            lines.append(f"- notes: {e['notes']}")
        lines.append("")
    if c.get("api_criteria"):
        lines += ["## Criteria as API behaviour", ""] + [f"- {k}: {v}" for k, v in c["api_criteria"].items()]
    return "\n".join(lines) + "\n"


def routes(rd: Path) -> list[tuple[str, str]]:
    """[(METHOD, path)] of the endpoints the contract plans: routes the tasks will add, not missing ones."""
    out = []
    for e in load(rd).get("endpoints") or []:
        m, p = str(e.get("method", "")).upper().strip(), str(e.get("path", "")).strip()
        if m and p.startswith("/"):
            out.append((m, p))
    return out


def text_for(rd: Path, task=None) -> str:
    """The contract as a block for a prompt ("" when there is none). With a task: only what it builds or calls."""
    c = for_task(load(rd), task) if task is not None else load(rd)
    if not c.get("endpoints") and not c.get("api_criteria"):
        return ""
    return "API CONTRACT (decided for this feature: use exactly these paths, fields and statuses):\n" + to_md(c)


def words(text: str) -> str:
    return " " + re.sub(r"[^a-z0-9]+", " ", str(text).lower()) + " "


def last_part(path: str) -> str:
    """The path's last fixed part, as words: /voyages/:id/auto-plan -> " auto plan " ("" when there is none)."""
    last = next((s for s in reversed(str(path).split("/")) if s and not s.startswith((":", "{"))), "")
    return words(last) if last else ""


def named_in(path: str, text: str) -> bool:
    return bool(last_part(path)) and last_part(path) in words(text)


def builders(c: dict, api_text: str) -> set[int]:
    """Tasks that build an endpoint this text names as METHOD /path (the exact route: one path may start another)."""
    from core.test_context import _matches, _norm
    calls = [(m, _norm(p.rstrip(".:"))) for m, p in re.findall(r"\b(GET|POST|PUT|PATCH|DELETE)\s+(/[^\s,;)]*)", api_text or "")]
    return {n for e in c.get("endpoints") or [] if (n := task_of(e)) and any(
        m == str(e.get("method", "")).upper() and _matches(str(e.get("path", "")), p) for m, p in calls)}


def task_of(endpoint: dict) -> int | None:
    n = str(endpoint.get("task", ""))
    return int(n) if n.isdigit() else None


def for_task(c: dict, task) -> dict:
    """The part of the contract one task needs: endpoints it builds, endpoints the tasks it depends on build, and
    endpoints its title or criteria name; the API behaviour of its own criteria. A frontend task got the whole
    contract or, on a small model, none of it (rerun ebdf, 14 Dec: ~430 tokens, left out). The whole contract when
    nothing matches."""
    ids = {task.id, *(getattr(task, "depends_on", None) or []), *(getattr(task, "soft_depends_on", None) or [])}
    ac = c.get("api_criteria") or {}
    text = " ".join([task.title] + [str(ac.get(k, "")) for k in task.criteria])
    eps = [e for e in c.get("endpoints") or [] if task_of(e) in ids or named_in(e.get("path", ""), text)]
    if not eps:
        return c
    return {"endpoints": eps, "api_criteria": {k: v for k, v in ac.items() if k in task.criteria}}


def api_criteria(rd: Path, criteria: list[dict]) -> list[dict]:
    """Backend tasks: each criterion with its API restatement appended, when the contract has one."""
    ac = load(rd).get("api_criteria") or {}
    return [{**c, "text": c["text"] + (f"\nAs API behaviour: {ac[c['id']]}" if ac.get(c["id"]) else "")}
            for c in criteria]

"""The design step (after the plan, when the plan has frontend tasks): one small call writes a design brief, so a new
app looks finished even when the problem statement says nothing about the look.

The brief turns what the app is for into a visual direction (a back-office tool: dense, calm tables; a consumer
app: roomier cards), names its screens with their layout and the components to use, and the details that make it
feel finished. Every frontend task's builder gets it, plus the fixed polish bar (standards/design-system/polish.md).
Existing apps: the brief keeps their look and only plans where new screens go.

Like the API contract step it never stops a run: a failed call means no brief, and the polish bar still applies.
Config: quality.design_step (default true).
"""
from __future__ import annotations

import json
from pathlib import Path

from core.settings import ROOT, config

POLISH = ROOT / "standards" / "design-system" / "polish.md"
MAX_TEXT = 1600


def enabled() -> bool:
    return bool((config("factory").get("quality") or {}).get("design_step", True))


def _style_card(sup) -> str:
    try:
        from core import ui_libs
        from core.build_loop import part_info
        stack = (sup.state.extra.get("parts") or {}).get("frontend", "existing")
        pdir, prof = part_info(sup, "frontend", stack)
        return ui_libs.style_card(pdir, str(prof.get("framework", stack)))[:900]
    except Exception:  # noqa: BLE001 - the brief works without it
        return ""


def make(sup) -> dict:
    """Run the designer for the plan's frontend tasks; write docs/design.json + design.md. {} when skipped/failed."""
    if not enabled():
        return {}
    ui_tasks = [t for t in sup.state.tasks if t.part == "frontend"]
    if not ui_tasks:
        return {}
    from agents.base import run_agent
    try:
        reqs = sup.read_json("requirements.json")
        try:
            app_type = sup.blueprint().app_type
        except Exception:  # noqa: BLE001
            app_type = "generic"
        out = run_agent("designer", {
            "mode": "existing app: keep its current look, plan only the new screens" if sup.existing_repo
                    else "new app: no design yet",
            "app_type": app_type,
            "summary": str(reqs.get("summary") or reqs.get("goal") or "")[:800] or "(see criteria)",
            "criteria": "\n".join(f"- {c['id']}: {c['text']}" for c in reqs.get("criteria", []))[:3000],
            "tasks": json.dumps([{"id": t.id, "title": t.title, "files": t.files} for t in ui_tasks], indent=1)[:2000],
            "ui": _style_card(sup) or "(the app's own styles)"}, log=sup.log, phase="plan")
    except Exception as e:  # noqa: BLE001 - optional step
        sup.log.emit("notice", phase="plan", what=f"design brief skipped: {e}"[:300])
        return {}
    d = {"direction": str(out.get("direction") or "")[:400], "density": str(out.get("density") or "comfortable"),
         "navigation": str(out.get("navigation") or "")[:200],
         "screens": [s for s in out.get("screens") or [] if isinstance(s, dict) and s.get("name")][:8],
         "details": [str(x)[:160] for x in out.get("details") or []][:8]}
    if not d["direction"] and not d["screens"]:
        return {}
    (sup.rd / "docs").mkdir(exist_ok=True)
    (sup.rd / "docs" / "design.json").write_text(json.dumps(d, indent=2), encoding="utf-8")
    sup.doc("design.md", to_md(d), "plan")
    return d


def load(rd: Path) -> dict:
    p = Path(rd) / "docs" / "design.json"
    try:
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    except ValueError:
        return {}


def to_md(d: dict) -> str:
    lines = ["# Design brief", "", "Written once after the plan; every frontend task follows it.", ""]
    if d.get("direction"):
        lines += [f"**Direction:** {d['direction']}", ""]
    lines += [f"**Density:** {d.get('density', 'comfortable')}"]
    if d.get("navigation"):
        lines += [f"**Navigation:** {d['navigation']}"]
    lines.append("")
    for s in d.get("screens") or []:
        lines += [f"## {s.get('name')}", f"- purpose: {s.get('purpose', '-')}", f"- layout: {s.get('layout', '-')}"]
        if s.get("components"):
            comps = s["components"] if isinstance(s["components"], list) else [s["components"]]
            lines.append("- components: " + ", ".join(str(c) for c in comps))
        if s.get("states"):
            lines.append(f"- states: {s['states']}")
        lines.append("")
    if d.get("details"):
        lines += ["## Finishing details", ""] + [f"- {x}" for x in d["details"]]
    return "\n".join(lines) + "\n"


def polish() -> str:
    try:
        return POLISH.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def text_for(rd: Path) -> str:
    """Design brief + polish bar as one block for a frontend builder prompt (polish bar alone without a brief)."""
    d = load(rd)
    parts = []
    if d:
        body = to_md(d).replace("# Design brief\n\nWritten once after the plan; every frontend task follows it.\n", "")
        parts.append("DESIGN BRIEF (follow it for layout, components and feel):\n" + body.strip()[:MAX_TEXT])
    p = polish()
    if p:
        parts.append(p)
    return "\n\n".join(parts)

"""Change requests: new or changed requirements that arrive WHILE a run is going (contest: "3:30 change request
lands mid-run"), or after it finished.

A change request is input from the organizers, like the problem statement: it is logged as a `change_request`
event and counted on its own, never as a human intervention.

Ways in: the control screen (Change request button), `python factory.py change <run-id>`, or a file dropped in
the factory's `change-requests/` folder (picked up by the running factory; renamed *.done afterwards).

Strategy (docs/handbook/09-change-requests.md): spend as few tokens as possible.

| When / what the change touches     | What the factory does                                         |
|------------------------------------|---------------------------------------------------------------|
| before requirements are written    | add it to the problem statement (no extra model call)          |
| before the plan exists             | new criteria only; the planner plans everything once           |
| a task not started yet             | EDIT that task (its tests are not written yet: free)           |
| a task that is no longer wanted    | DROP it (saves its whole build cycle)                          |
| the task being built               | never interrupt a model call; between attempts, edit the task  |
|                                    | and rewrite only its tests                                     |
| a finished task                    | ADD one change task; tests of replaced criteria are retired;   |
|                                    | it may update the existing test files the change names         |
| something new                      | ADD a task (or edit the nearest waiting task)                  |
| after the run finished             | reopen it (build, integration, deliver again)                  |
| several pending changes            | one model call for all of them                                 |

Change tasks go NEXT (right after the task being built), because the change is what the judges check.
ONE model call (agent `change_request`) returns an edit plan; the factory checks every operation against the
real task states (an edit or drop of a task that already started becomes an added task).
"""
from __future__ import annotations

import json
import re
import shutil
from datetime import datetime
from pathlib import Path

from agents.base import run_agent
from core import state as st
from core.events import EventLog
from core.settings import ROOT

REOPEN_FROM = ("build", "integration", "deliver")
OPEN = ("waiting",)                                 # tasks an edit/drop may still change for free
INBOX = ROOT / "change-requests"


# ------------------------------------------------------------------ ways in
def submit(rd: Path, text: str, source: str = "organizers") -> int:
    folder = Path(rd) / "changes"
    folder.mkdir(exist_ok=True)
    n = len(list(folder.glob("cr-*.md"))) + 1
    (folder / f"cr-{n}.md").write_text(text.strip() + "\n", encoding="utf-8")
    EventLog(rd, Path(rd).name).emit("change_request", n=n, source=source, chars=len(text),
                                     preview=text.strip()[:200])
    return n


def ingest_inbox(rd: Path) -> int:
    """Files dropped in change-requests/ (.md, .txt or a typed .pdf) become change requests of the running run.
    A PDF that cannot be read is renamed *.failed and shown as a notice; the run goes on."""
    from core.pdf_input import PdfInputError, extract_text
    if not INBOX.exists():
        return 0
    got = 0
    for f in sorted(INBOX.glob("*")):
        if not f.is_file() or f.name.lower() == "readme.txt":
            continue
        if f.suffix.lower() in (".md", ".txt"):
            submit(rd, f.read_text(encoding="utf-8", errors="replace"), source=f"file {f.name}")
        elif f.suffix.lower() == ".pdf":
            try:
                text = extract_text(f)
            except PdfInputError as e:
                EventLog(rd, Path(rd).name).emit("change_request_failed", file=f.name, reason=str(e))
                f.rename(f.with_name(f"{f.name}.{Path(rd).name}.failed"))
                continue
            n = submit(rd, text, source=f"file {f.name}")
            shutil.copyfile(f, Path(rd) / "changes" / f"cr-{n}.pdf")
        else:
            continue
        f.rename(f.with_name(f"{f.name}.{Path(rd).name}.done"))
        got += 1
    return got


def reopen_if_finished(rd: Path) -> bool:
    """A change after the run finished: mark build/integration/deliver as not done, so `resume` redoes them."""
    s = st.load(rd)
    if not s or s.status not in ("done", "timeout", "failed") or "plan" not in s.phases_done:
        return False
    s.phases_done = [p for p in s.phases_done if p not in REOPEN_FROM]
    s.status = "created"
    st.save(rd, s)
    EventLog(rd, Path(rd).name).emit("reopened", reason="change request after the run finished")
    return True


def pending(rd: Path, s: st.RunState) -> list[int]:
    done = set(s.extra.get("changes_applied", []))
    return sorted(n for n in (int(p.stem.split("-")[1]) for p in (Path(rd) / "changes").glob("cr-*.md"))
                  if n not in done)


# ------------------------------------------------------------------ applying
def apply_pending(sup) -> int:
    """Called between phases, between tasks and between attempts. Returns how many changes were applied."""
    ingest_inbox(sup.rd)
    todo = pending(sup.rd, sup.state)
    if not todo:
        return 0
    texts = {n: (sup.rd / "changes" / f"cr-{n}.md").read_text(encoding="utf-8").strip() for n in todo}
    if "requirements" not in sup.state.phases_done:
        spec = sup.rd / "spec.md"
        spec.write_text(spec.read_text(encoding="utf-8") + "".join(
            f"\n\n## Change request {n}\n\n{t}" for n, t in texts.items()), encoding="utf-8")
        for n in todo:
            _record(sup, n, how="added to the problem statement before requirements were written")
        return len(todo)
    try:
        _apply_with_model(sup, texts)
    except Exception as e:  # noqa: BLE001 - e.g. all models rate-limited right now: try again at the next checkpoint
        tries = sup.state.extra.get("change_tries", 0) + 1
        sup.state.extra["change_tries"] = tries
        sup.save()
        sup.log.emit("error", phase=sup.state.phase, error=f"change request not applied yet (try {tries}): {e}"[:400])
        if tries >= 3:                                   # give up on the model: build it as one plain task
            _fallback_task(sup, texts)
        return 0
    return len(todo)


def _fallback_task(sup, texts: dict[int, str]) -> None:
    """Last resort after 3 failed analyses: one task carrying the change text as its criterion."""
    reqs = sup.read_json("requirements.json")
    crit = reqs.get("criteria", [])
    cid = f"AC-{max([_num(c['id']) for c in crit] + [0]) + 1}"
    text = " ".join(texts.values())[:400]
    reqs["criteria"] = crit + [{"id": cid, "text": text, "from_change": sorted(texts)}]
    sup.doc("requirements.json", json.dumps(reqs, indent=2), "change")
    roles = list((sup.state.extra.get("parts") or {}).keys()) or ["backend"]
    added = []
    if "plan" in sup.state.phases_done:
        tid = max([t.id for t in sup.state.tasks] + [0]) + 1
        sup.state.tasks.insert(_insert_position(sup), st.Task(id=tid, title=f"Change request {min(texts)}",
                                                             criteria=[cid], part=roles[0], changes=sorted(texts)))
        added = [tid]
    for n in sorted(texts):
        _record(sup, n, how="model analysis failed 3 times: built as one task from the change text", new=[cid],
                added=added)


def _num(cid: str) -> int:
    return int(re.sub(r"\D", "", cid) or 0)


def _apply_with_model(sup, texts: dict[int, str]) -> None:
    reqs = sup.read_json("requirements.json")
    crit = reqs.get("criteria", [])
    active = {c["id"]: c for c in crit if not c.get("superseded_by")}
    planned = "plan" in sup.state.phases_done
    roles = list((sup.state.extra.get("parts") or {}).keys()) or \
        [p.role for p in (sup.blueprint().parts if sup.blueprint() else [])] or ["backend"]
    ns = sorted(texts)
    change_text = "\n\n".join(f"Change request {n}:\n{t}" for n, t in texts.items())
    tasks_view = [{"id": t.id, "title": t.title, "status": t.status, "criteria": t.criteria, "files": t.files[:6]}
                  for t in sup.state.tasks if t.status != "dropped"] if planned else "(not planned yet)"
    out = run_agent("change_request", {
        "change": change_text, "criteria": [{"id": c["id"], "text": c["text"]} for c in active.values()],
        "tasks": tasks_view, "parts": ", ".join(roles),
        "context": sup.repo_context()[:2500] or "(a new app built by the factory)",
    }, log=sup.log, phase=sup.state.phase or "build")

    # 1. criteria: our own numbering; replaced ones are superseded (their tests are retired by the gate)
    next_id = max([_num(c["id"]) for c in crit] + [0]) + 1
    idmap, new = {}, []
    for c in out.get("new_criteria", []):
        if not str(c.get("text", "")).strip():
            continue
        cid = f"AC-{next_id}"
        next_id += 1
        idmap[str(c.get("id", cid))] = cid
        new.append({"id": cid, "text": c["text"].strip(), "from_change": ns[0] if len(ns) == 1 else ns})
    replaced = [r for r in out.get("replaced", []) if r in active]
    for c in crit:
        if c["id"] in replaced:
            c["superseded_by"] = "change request " + ", ".join(map(str, ns))
    reqs["criteria"] = crit + new
    valid = {c["id"] for c in reqs["criteria"] if not c.get("superseded_by")}
    sup.doc("requirements.json", json.dumps(reqs, indent=2), "change")
    from agents import planning
    sup.doc("requirements.md", planning.requirements_md(reqs), "change")

    def ids(lst) -> list[str]:
        return [x for x in (idmap.get(str(c), str(c)) for c in (lst or [])) if x in valid]

    if not planned:                          # the planner will plan the new criteria with everything else
        for n in ns:
            _record(sup, n, how=out.get("summary", "criteria added before planning"),
                    new=[c["id"] for c in new], replaced=replaced)
        return

    # 2. edit plan, checked against the real task states
    tasks = {t.id: t for t in sup.state.tasks}
    edited, dropped, added, notes = [], [], [], []
    insert_at = _insert_position(sup)
    next_task = max(list(tasks) + [0]) + 1
    for op in out.get("ops", []):
        kind, tid = op.get("op"), op.get("task")
        t = tasks.get(tid) if isinstance(tid, int) else None
        if kind == "drop" and t and t.status in OPEN:
            t.status, t.stuck_reason = "dropped", f"dropped by change request: {op.get('why', '')}"[:200]
            t.changes += ns
            dropped.append(t.id)
            continue
        if kind == "drop":
            notes.append(f"drop of task {tid} ignored (already {t.status if t else 'unknown'})")
            continue
        if kind == "amend" and t and (t.status in OPEN or t.id == sup.state.current_task and t.status != "done"):
            # a waiting task (free) or the task being built (applied between attempts by the build loop)
            t.criteria = [c for c in t.criteria if c not in set(op.get("remove_criteria") or []) and c in valid]
            t.criteria += [c for c in ids(op.get("add_criteria")) if c not in t.criteria]
            t.title = (op.get("title") or t.title)[:120]
            t.files += [f for f in op.get("files", []) if f not in t.files]
            t.changes += ns
            edited.append(t.id)
            continue
        if kind == "amend" and t:            # already finished: the change needs its own task
            # named after what the change asks for, not the old task (rehearsal 136d: "Change: Add search UI, stock
            # badges..." for "hide out-of-stock products")
            what = str(out.get("summary") or "").strip().rstrip(".")
            title = (op.get("title") if op.get("title") and op.get("title") != t.title else "") or what or t.title
            op = {"op": "add", "title": f"Change {ns[0]}: {title}"[:120], "part": t.part,
                  "criteria": op.get("add_criteria") or [], "files": t.files, "update_tests": op.get("update_tests")}
            notes.append(f"task {t.id} was already {t.status}: added a change task instead of editing it")
        if op.get("op") == "add":
            nt = st.Task(id=next_task, title=str(op.get("title") or f"Change request {ns[0]}")[:120],
                         criteria=ids(op.get("criteria")), files=op.get("files") or [],
                         part=op.get("part") if op.get("part") in roles else roles[0], changes=list(ns),
                         update_tests=_part_paths(sup, op.get("part") if op.get("part") in roles else roles[0],
                                                  op.get("update_tests"))[:5])
            nt.update_tests += [f for f in _factory_tests_near(sup, nt) if f not in nt.update_tests]
            sup.state.tasks.insert(insert_at, nt)
            insert_at += 1
            added.append(nt.id)
            next_task += 1

    # 3. every new criterion must be built by some task
    live = [t for t in sup.state.tasks if t.status in OPEN or t.id in added]
    for c in new:
        if not any(c["id"] in t.criteria for t in sup.state.tasks if t.status != "dropped"):
            target = next((t for t in sup.state.tasks if t.id in added), None) or (live[0] if live else None)
            if target is None:
                target = st.Task(id=next_task, title=f"Change request {ns[0]}", part=roles[0], changes=list(ns))
                sup.state.tasks.insert(insert_at, target)
                added.append(target.id)
                next_task += 1
            target.criteria.append(c["id"])
    sup.save()
    from core import guards
    guards.route_criteria(sup)
    plan = {"tasks": [t.model_dump() for t in sup.state.tasks]}
    sup.doc("plan.json", json.dumps(plan, indent=2), "change")
    sup.doc("plan.md", planning.plan_md(plan), "change")
    for n in ns:
        _record(sup, n, how=out.get("summary", "applied"), new=[c["id"] for c in new], replaced=replaced,
                edited=edited, dropped=dropped, added=added, notes=notes)


def _part_paths(sup, part: str, paths) -> list[str]:
    """Test paths relative to the part's folder, as the build loop uses them. The model often writes them from the
    repo root ("backend/tests/products.test.js" for part dir "backend"), which matched nothing: the builder's
    update was then undone and the change could never pass (rehearsal 2aa1, change request: 2 tasks stuck)."""
    pdir = str((sup.state.extra.get("part_dirs") or {}).get(part) or ".").replace("\\", "/").strip("/")
    out = []
    for f in paths or []:
        if not isinstance(f, str) or not f.strip():
            continue
        f = f.replace("\\", "/").strip().lstrip("./") if not f.startswith("../") else f
        if pdir not in ("", ".") and f.startswith(pdir + "/"):
            f = f[len(pdir) + 1:]
        if f not in out:
            out.append(f)
    return out


def _factory_tests_near(sup, task: st.Task) -> list[str]:
    """Test files the factory wrote for earlier finished tasks of the same part that touch the same files.
    A change task may update them: they check the behaviour the change is changing (rehearsal 11 Dec: the old
    "Out of stock badge shown" test blocked "hide out-of-stock by default" as a regression)."""
    files = set(task.files)
    out: list[str] = []
    written = sup.state.extra.get("test_files") or {}
    for t in sup.state.tasks:
        if t.part == task.part and t.status in ("done", "unverified") and (not files or files & set(t.files)):
            out += [f for f in written.get(str(t.id), []) if f not in out]
    return out[:5]


def _insert_position(sup) -> int:
    """Change tasks go right after the task being built (or before the first waiting task)."""
    tasks = sup.state.tasks
    cur = sup.state.current_task
    for i, t in enumerate(tasks):
        if t.id == cur:
            return i + 1
    for i, t in enumerate(tasks):
        if t.status in OPEN:
            return i
    return len(tasks)


def _record(sup, n: int, *, how: str, new=(), replaced=(), edited=(), dropped=(), added=(), notes=()) -> None:
    sup.state.extra.setdefault("changes_applied", []).append(n)
    sup.save()
    sup.log.emit("change_applied", n=n, how=str(how)[:300], new_criteria=list(new), replaced=list(replaced),
                 edited=list(edited), dropped=list(dropped), tasks=list(added), notes=list(notes))
    md = sup.rd / "docs" / "changes.md"
    head = "" if md.exists() else "# Change requests\n\n"
    text = (sup.rd / "changes" / f"cr-{n}.md").read_text(encoding="utf-8").strip()
    j = lambda xs: ", ".join(map(str, xs)) or "-"                                    # noqa: E731
    with open(md, "a", encoding="utf-8") as f:
        f.write(f"{head}## Change request {n} (applied {datetime.now():%H:%M:%S})\n\n> "
                + text.replace("\n", "\n> ") + f"\n\n- {how}\n- New criteria: {j(new)}\n- Replaced criteria "
                f"(their tests retired): {j(replaced)}\n- Tasks edited: {j(edited)}\n- Tasks dropped: {j(dropped)}"
                f"\n- Tasks added (built next): {j(added)}\n" + "".join(f"- Note: {x}\n" for x in notes) + "\n")


def retired_numbers(reqs: dict) -> set[int]:
    """Numbers of superseded criteria: their test_ac_<n>_ tests check old behaviour and no longer count."""
    return {_num(c["id"]) for c in reqs.get("criteria", []) if c.get("superseded_by")}


def is_retired(test_id: str, retired: set[int]) -> bool:
    m = re.search(r"test_ac_(\d+)_", test_id.lower())
    return bool(m and int(m.group(1)) in retired)

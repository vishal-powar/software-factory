"""`factory.py smoke <run> <task>`: rebuild one task of a saved run with real models, through the real build step
(builder, gate, review), to check a builder change for a few thousand tokens instead of a full run.

The run's own workspace is used, because it holds the installed project (node_modules and the like are too big to
copy). It is borrowed safely: the workspace must be clean, the task's tests commit is checked out on a side branch
`smoke/<id>` (the run's branch is never moved), and the run's branch is checked out again at the end, whatever
happens. Events go to a copy of the run folder (`runs/<run>-smoke-<task>-<time>`), so the saved run's log is not
touched. Push is off; nothing is pushed. The run's database is reset and seeded for the gate, then stopped."""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

from core import state as st
from core.settings import path_setting
from tools import git

SKIP = {"events.jsonl", "process.log", "prompts", "metrics.json", "status.md", "questions.jsonl"}


def tests_commit(ws: Path, title: str) -> str | None:
    """The commit that added a task's tests ("test: <title> (...)"), also when a later revert removed it from the
    branch: git keeps it in the reflog."""
    out = git._git(ws, "log", "-g", "--format=%H%x09%gs", check=False)
    for line in out.splitlines():                          # newest first
        sha, _, what = line.partition("\t")
        if what.startswith(f"commit: test: {title}"):
            return sha
    return None


def test_files_of(rd: Path, task_id: int) -> list[str]:
    """The task's test files, from the run's last tests_written event for it."""
    files: list[str] = []
    for line in (rd / "events.jsonl").read_text(encoding="utf-8").splitlines():
        e = json.loads(line)
        if e.get("type") == "tests_written" and e.get("task") == task_id:
            files = e.get("data", {}).get("files") or []
    return files


def copy_run(rd: Path, task_id: int) -> Path:
    """A fresh run folder for the smoke run: the saved run's documents and state, no log; push off."""
    new = rd.parent / f"{rd.name}-smoke-{task_id}-{time.strftime('%H%M%S')}"
    shutil.copytree(rd, new, ignore=lambda d, names: [n for n in names if Path(d) == rd and n in SKIP])
    opts = new / "options.json"
    o = json.loads(opts.read_text(encoding="utf-8")) if opts.exists() else {}
    o["push"] = "no"
    o.pop("deadline", None)                  # a fresh time budget: the saved run's end time is long past
    opts.write_text(json.dumps(o, indent=2), encoding="utf-8")
    s = st.load(new)
    s.extra.pop("deadline", None)
    st.save(new, s)
    return new


def run(run_id: str, task_id: int, attempts: int = 1, model: str | None = None, out=print) -> int:
    from core import build_loop, database
    from core.settings import config
    from core.supervisor import Supervisor, run_dir_for
    rd = run_dir_for(run_id)
    s = st.load(rd)
    task = next((t for t in (s.tasks if s else []) if t.id == task_id), None)
    if not task:
        out(f"{run_id}: no task {task_id}")
        return 1
    ws = Path(s.extra.get("workspace", path_setting("workspaces") / run_id))
    if git._git(ws, "status", "--porcelain", check=False).strip():
        out(f"{ws} has uncommitted changes: smoke borrows this workspace and needs it clean")
        return 1
    sha, files = tests_commit(ws, task.title), test_files_of(rd, task_id)
    if not sha or not files:
        out(f"task {task_id}: its tests commit or test files are not in the run (tests never written?)")
        return 1
    config("factory").setdefault("human_help", {})["mode"] = "off"    # nobody waits for a person's hint here
    if model:                                   # this model first in the builder's chain, for this process only
        chain = config("models")["chains"]["coder"]
        chain[:] = [model] + [m for m in chain if m != model]
    new = copy_run(rd, task_id)
    branch = git._git(ws, "rev-parse", "--abbrev-ref", "HEAD").strip()
    out(f"smoke run {new.name}: task {task_id} '{task.title}' from {sha[:7]}, tests {files}, {attempts} attempt(s)")
    git._git(ws, "checkout", "-q", "-B", f"smoke/{new.name}", sha)
    try:
        sup = Supervisor(new.name)
        t = next(x for x in sup.state.tasks if x.id == task_id)
        t.status, t.attempts, t.stuck_reason, t.sha = "waiting", 0, None, None
        sup.state.run_id, sup.state.green_sha = new.name, sha
        build_loop.unmark_known_failing(sup, t.part, task_id)      # or the gate ignores the tests this task must pass
        sup.save()
        if database.compose_file(ws):
            database.prepare(ws, list((s.extra.get("part_dirs") or {}).values()), sup.log.emit)
        build_loop.build_one(sup, ws, t, s.extra["parts"][t.part], sup.guard, retry_tests=files, attempts=attempts)
        ev = new / "events.jsonl"
        events = [json.loads(x) for x in (ev.read_text(encoding="utf-8").splitlines() if ev.exists() else [])]
        calls = [e["data"] for e in events if e.get("type") == "llm_call"]
        why = [e["data"].get("why", "") for e in events if e.get("type") == "retry"]
        out(f"\nresult: {t.status}" + (f" ({t.stuck_reason})" if t.stuck_reason else ""))
        if why and t.status != "done":
            out("last failure:\n" + why[-1][:1500])
        out(f"model calls: {len(calls)}, tokens: {sum(c.get('prompt_tokens', 0) + c.get('completion_tokens', 0) for c in calls):,}"
            f" ({', '.join(sorted({c['model'] for c in calls}))})")
        out(f"changes kept on branch smoke/{new.name}:\n" + git._git(ws, "diff", "--stat", sha, check=False))
        out(f"log: {new / 'process.log'}")
        return 0 if t.status == "done" else 2
    finally:
        git._git(ws, "checkout", "-q", "-f", branch, check=False)
        git._git(ws, "clean", "-q", "-fd", check=False)        # only files this smoke made: the workspace was clean
        if database.compose_file(ws):
            database.stop(ws, lambda *a, **k: None)

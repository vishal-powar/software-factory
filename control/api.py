"""Control API: the only thing the control screen talks to.

Run it:  uvicorn control.api:app --port 8080      (from the factory root)
Docs:    http://localhost:8080/docs   (FastAPI's interactive API page)

It never imports the Supervisor into its own process: it starts each run as a separate
process (python factory.py resume <id>) and reads the run folder. So the screen keeps working
even if a run crashes, and a run keeps going if the screen is closed.

Mock mode: set CONTROL_MOCK=1 to serve practice/sample-run/ as if it were a live run,
so the screen can be built before the factory produces real runs.
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

import yaml
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel

from core import questions as q
from core import state as st
from core.events import EventLog, read_events
from core.metrics import compute
from core.settings import ROOT, config, load_env, mask, path_setting
from core.supervisor import create_run, run_dir_for
from llm.gateway import provider_health

load_env()
app = FastAPI(title="Software Factory Control API", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

# ---- the control screen (swappable) ----------------------------------------------------
# The screen is a theme folder in ui/themes/ (control.theme in config/factory.yaml; rules: ui/README.md):
# its index.html is served at "/", the rest under /static/. ?theme=<name> previews another theme.
# The dashboard's JSON API (/api/...) lives in control/dashboard_api.py; the factory's own
# API (/runs/...) stays below, and FastAPI's interactive API page stays at /docs.
from control.dashboard_api import router as dashboard_router  # noqa: E402

_ctl = config("factory").get("control", {})
THEMES_DIR = ROOT / _ctl.get("themes_dir", "ui/themes")
THEME = os.environ.get("CONTROL_THEME") or _ctl.get("theme", "default")
app.include_router(dashboard_router)


def _theme_dir(name: str) -> Path:
    d = (THEMES_DIR / name).resolve()
    if THEMES_DIR.resolve() not in d.parents or not (d / "index.html").exists():
        raise HTTPException(404, f"control-screen theme not found: {name} (folders in {THEMES_DIR}, see ui/README.md)")
    return d


@app.get("/explorer", include_in_schema=False)
def explorer() -> FileResponse:
    """API explorer: the backend's routes (read from its code) with a Try button. Opened from the backend button."""
    return FileResponse(ROOT / "control" / "explorer.html")


@app.get("/", include_in_schema=False)
def control_screen(theme: str | None = None):
    """The configured theme's index.html. ?theme=<name> previews another theme without changing the config."""
    return FileResponse(_theme_dir(theme or THEME) / "index.html")


@app.get("/report", include_in_schema=False)
def report_page(run: str | None = None):
    """Printable final report (SUMMARY.md as a page). The browser's Print -> Save as PDF makes the PDF;
    ?print=1 opens the print dialog straight away (for a "Download PDF" button)."""
    from fastapi.responses import HTMLResponse

    from control.dashboard_api import _doc, _pick
    rd = _pick(run)
    if rd is None:
        raise HTTPException(404, "no run yet")
    md = _doc(rd, "SUMMARY.md") or "# Report\n\nThe run has not written its report yet."
    from control.mdhtml import to_html                   # no dependency: the page always renders (11 Dec)
    body = to_html(md)
    team = _ctl.get("team_display", "Software Factory")
    return HTMLResponse(REPORT_HTML.replace("{{body}}", body).replace("{{team}}", team)
                        .replace("{{run}}", rd.name))


REPORT_HTML = """<!doctype html><html><head><meta charset="utf-8"><title>Report {{run}}</title>
<style>
 body{font:14px/1.55 Inter,Segoe UI,Arial,sans-serif;color:#171717;max-width:960px;margin:32px auto;padding:0 24px}
 header{display:flex;justify-content:space-between;align-items:baseline;border-bottom:3px solid #4F46E5;margin-bottom:16px}
 header b{font:700 20px Inter,Segoe UI,sans-serif;color:#4F46E5} header span{color:#64748B}
 h1{font-size:24px;margin:.6em 0 .3em} h2{font-size:18px;margin:1.4em 0 .4em;color:#7C3AED}
 table{border-collapse:collapse;width:100%;margin:8px 0} th,td{border:1px solid #E2E8F0;padding:5px 8px;text-align:left;vertical-align:top}
 th{background:#f5f5f5} pre{background:#f5f5f5;padding:10px 12px;border-radius:6px;white-space:pre-wrap}
 code{font-family:Consolas,monospace;font-size:12.5px} blockquote{border-left:3px solid #E2E8F0;margin:8px 0;padding:2px 12px;color:#64748B}
 td:last-child{white-space:nowrap} pre code{font-size:12px}
 .noprint{position:fixed;top:12px;right:12px} button{background:#4F46E5;color:#fff;border:0;border-radius:8px;padding:8px 14px;cursor:pointer}
 @media print{.noprint{display:none} body{margin:0;max-width:none} h2{break-after:avoid} tr{break-inside:avoid}}
</style></head><body>
<div class="noprint"><button onclick="window.print()">Save as PDF</button></div>
<header><b>{{team}}</b><span>Software Factory report · {{run}}</span></header>
{{body}}
<script>if (new URLSearchParams(location.search).get('print') === '1') setTimeout(() => window.print(), 300);</script>
</body></html>"""


@app.get("/static/{path:path}", include_in_schema=False)
def theme_file(path: str, theme: str | None = None, request: Request = None):
    """Files of the theme (CSS, JS, images). A page opened with ?theme=x loads x's files (via the Referer)."""
    name = theme or THEME
    ref = (request.headers.get("referer") or "") if request else ""
    if not theme and "theme=" in ref:
        name = ref.split("theme=", 1)[1].split("&")[0]
    d = _theme_dir(name)
    f = (d / path).resolve()
    if d not in f.parents or not f.is_file():
        raise HTTPException(404, "not found")
    return FileResponse(f)

DOC_NAMES = {"requirements.md", "design.md", "plan.md", "test-report.md", "review.md", "SUMMARY.md",
             "requirements.json", "plan.json"}


def _runs_root() -> Path:
    if os.environ.get("CONTROL_MOCK") == "1":
        return ROOT / "practice" / "sample-runs"
    return path_setting("runs")


def _rd(run_id: str) -> Path:
    rd = _runs_root() / run_id
    if not rd.exists() or ".." in run_id or "/" in run_id or "\\" in run_id:
        raise HTTPException(404, f"run {run_id} not found")
    return rd


class NewRun(BaseModel):
    spec: str                      # the problem statement (plain text or Markdown)
    mode: str = "new"              # new | feature
    repo: str | None = None        # feature mode: path of the existing repo
    overrides: dict = {}           # raw blueprint keys; logged as start options (input)
    options: dict = {}             # start-form options: backend, frontend, database, auth, minutes, max_attempts, app_name
    start: bool = True
    mock_llm: bool = False         # canned model replies (testing)


class Answer(BaseModel):
    question_id: str
    answer: str


@app.get("/health/providers")
def health_providers() -> dict:
    return {"providers": provider_health()}


@app.get("/runs")
def list_runs() -> list[dict]:
    root = _runs_root()
    out = []
    for rd in sorted(root.glob("r-*"), reverse=True) if root.exists() else []:
        s = st.load(rd)
        m = compute(read_events(rd))
        out.append({"run_id": rd.name, "status": s.status if s else "?", "phase": s.phase if s else None,
                    "tokens": m["tokens"]["total"], "elapsed_seconds": m["time"]["elapsed_seconds"],
                    "human_interventions": m["human_interventions"]})
    return out


@app.post("/runs")
def new_run(body: NewRun) -> dict:
    run_id = create_run(body.spec, body.overrides, mode=body.mode, repo=body.repo, options=body.options)
    if body.start:
        _spawn(run_id, body.mock_llm)
    return {"run_id": run_id}


def _spawn(run_id: str, mock_llm: bool = False) -> None:
    env = dict(os.environ)
    if mock_llm:
        env["FACTORY_MOCK_LLM"] = "1"
    log_file = open(run_dir_for(run_id) / "process.log", "a", encoding="utf-8")
    subprocess.Popen([sys.executable, "factory.py", "resume", run_id], cwd=ROOT, env=env,
                     stdout=log_file, stderr=subprocess.STDOUT)


@app.get("/runs/{run_id}")
def get_run(run_id: str) -> dict:
    rd = _rd(run_id)
    s = st.load(rd)
    bp = yaml.safe_load((rd / "blueprint.yaml").read_text(encoding="utf-8")) if (rd / "blueprint.yaml").exists() else None
    return {"state": s.model_dump() if s else None, "blueprint": bp}


@app.post("/runs/{run_id}/{action}")
def control(run_id: str, action: str) -> dict:
    rd = _rd(run_id)
    log = EventLog(rd, run_id)
    if action in ("pause", "stop"):
        (rd / "control.json").write_text(json.dumps({"command": action}), encoding="utf-8")
    elif action == "resume":
        (rd / "control.json").unlink(missing_ok=True)
    elif action in ("start", "restart"):
        (rd / "control.json").unlink(missing_ok=True)
        _spawn(run_id)
    else:
        raise HTTPException(400, f"unknown action {action}")
    if action not in ("start", "stop"):       # the Supervisor itself logs the stop
        log.emit("human", action=action)      # counted as a human intervention
    return {"ok": True, "action": action}


@app.get("/runs/{run_id}/metrics")
def get_metrics(run_id: str) -> dict:
    return compute(read_events(_rd(run_id)))


@app.get("/runs/{run_id}/events")
async def stream_events(run_id: str, since: int = 0):
    """Server-Sent Events: every new event line as it is written."""
    rd = _rd(run_id)
    path = rd / "events.jsonl"

    async def gen():
        seq = since
        while True:
            if path.exists():
                for e in read_events(rd):
                    if e.get("seq", 0) > seq:
                        seq = e["seq"]
                        yield f"data: {json.dumps(e)}\n\n"
                        if e["type"] == "run_end":
                            return
            await asyncio.sleep(1)

    return StreamingResponse(gen(), media_type="text/event-stream")


@app.get("/runs/{run_id}/docs/{name}", response_class=PlainTextResponse)
def get_doc(run_id: str, name: str) -> str:
    if name not in DOC_NAMES:
        raise HTTPException(404, "unknown document")
    p = _rd(run_id) / "docs" / name
    if not p.exists():
        raise HTTPException(404, "not written yet")
    return mask(p.read_text(encoding="utf-8"))


@app.get("/runs/{run_id}/questions")
def get_questions(run_id: str) -> list[dict]:
    return q.open_questions(_rd(run_id))


@app.post("/runs/{run_id}/answers")
def post_answer(run_id: str, body: Answer) -> dict:
    rd = _rd(run_id)
    q.answer(rd, EventLog(rd, run_id), body.question_id, body.answer)
    return {"ok": True}

r"""Software Factory command line.

    python factory.py run --spec practice/specs/todo.md [--mock] [--override auth=mock]
    python factory.py run --spec problem.md --repo C:\work\their-repo      (change an existing codebase)
    python factory.py resume <run-id>
    python factory.py doctor
    python factory.py metrics <run-id>
    python factory.py quota [--live]

--mock uses canned model replies (no keys, no network): good for testing the pipeline.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from core.settings import ROOT, load_env


def _parse_overrides(items: list[str]) -> dict:
    out = {}
    for item in items or []:
        k, _, v = item.partition("=")
        try:
            out[k] = json.loads(v)
        except json.JSONDecodeError:
            out[k] = v
    return out


def cmd_run(args) -> int:
    from core.pdf_input import PdfInputError, read_instructions
    from core.supervisor import Supervisor, create_run, run_dir_for
    try:
        spec = read_instructions(args.spec)
    except PdfInputError as e:
        print(f"{args.spec}: {e}")
        return 2
    run_id = create_run(spec, _parse_overrides(args.override), mode=args.mode, repo=args.repo,
                        options=_parse_overrides(args.option))
    if Path(args.spec).suffix.lower() == ".pdf":              # keep the original next to the text read from it
        (run_dir_for(run_id) / "input").mkdir(exist_ok=True)
        shutil.copyfile(args.spec, run_dir_for(run_id) / "input" / Path(args.spec).name)
    print(f"run {run_id} created")
    status = Supervisor(run_id).run()
    print(f"run {run_id} finished: {status}")
    print(f"  docs:    runs/{run_id}/docs/")
    print(f"  metrics: runs/{run_id}/metrics.json")
    return 0 if status == "done" else 1


def cmd_resume(args) -> int:
    from core.supervisor import Supervisor
    status = Supervisor(args.run_id).run()
    print(f"run {args.run_id} finished: {status}")
    return 0 if status == "done" else 1


def cmd_metrics(args) -> int:
    from core.metrics import compute_for_run
    from core.supervisor import run_dir_for
    print(json.dumps(compute_for_run(run_dir_for(args.run_id)), indent=2))
    return 0


def _version(cmd: list[str]) -> str | None:
    exe = shutil.which(cmd[0])
    if not exe:
        return None
    try:
        out = subprocess.run([exe, *cmd[1:]], capture_output=True, text=True, timeout=20, check=False)
        if out.returncode != 0:
            return None
        return ((out.stdout or out.stderr).strip().splitlines() or ["ok"])[0][:80]
    except Exception:  # noqa: BLE001
        return "found, but did not answer"


def cmd_models(args) -> int:
    """Ping every model in config/models.yaml chains. Use it after the organizers announce the allowed models."""
    from core.settings import config
    from llm.gateway import check_model
    chains = config("models")["chains"]
    seen, bad = set(), 0
    for chain, entries in chains.items():
        print(f"{chain}:")
        for e in entries:
            if e in seen:
                print(f"     {e}  (checked above)")
                continue
            seen.add(e)
            if e.startswith("ollama:"):
                from agents.builder import ollama_running
                if not ollama_running():
                    print(f"  --  {e}  skipped: Ollama is not running (optional local fallback)")
                    continue
            ok, detail = check_model(e)
            bad += not ok
            print(f"  {'OK ' if ok else 'XX '} {e}  {detail}")
    print("all models answer" if not bad else f"{bad} model(s) not working: edit config/models.yaml")
    return 0 if not bad else 1


def cmd_change(args) -> int:
    """Hand a change request to a run. A running factory picks it up before its next task; a finished run is
    reopened and resumed here. Counted as organizer input, not as a human intervention."""
    import time

    from core import changes
    from core.pdf_input import PdfInputError, read_instructions
    from core.supervisor import run_dir_for
    rd = run_dir_for(args.run_id)
    try:
        text = read_instructions(args.file) if args.file else (args.text or "")
    except PdfInputError as e:
        print(f"{args.file}: {e}")
        return 2
    if not text.strip():
        print("give the change with --text or --file")
        return 2
    n = changes.submit(rd, text, source="cli")
    if args.file and Path(args.file).suffix.lower() == ".pdf":
        shutil.copyfile(args.file, rd / "changes" / f"cr-{n}.pdf")
    hb = rd / "heartbeat"
    if hb.exists() and time.time() - hb.stat().st_mtime < 30:
        print(f"change request {n} saved; the running factory applies it before its next task")
        return 0
    if changes.reopen_if_finished(rd):
        print(f"change request {n} saved; the run had finished, resuming it now")
        args.mock = getattr(args, "mock", False)
        return cmd_resume(args)
    print(f"change request {n} saved; run `python factory.py resume {args.run_id}` to apply it")
    return 0


def cmd_practice(args) -> int:
    """The factory's own check: the shop rehearsal, unattended, then a PASS/FAIL list.
    Real models (~50K tokens): practice/repos/shop + practice/specs/shop-feature.md, then the change request
    practice/changes/shop-cr1.md after the first finish. --mock: the todo problem on the FastAPI template (0 tokens)."""
    import json as _json

    from core import changes
    from core.events import read_events
    from core.metrics import compute
    from core.settings import ROOT
    from core.supervisor import Supervisor, create_run, run_dir_for
    if args.mock:
        spec, repo, cr = ROOT / "practice/specs/todo.md", ROOT / "stacks/python-fastapi/template", \
            "Users must be able to list only finished todos (filter by done status)."
    else:
        spec, repo = ROOT / "practice/specs/shop-feature.md", ROOT / "practice/repos/shop"
        cr = (ROOT / "practice/changes/shop-cr1.md").read_text(encoding="utf-8")
    rid = create_run(spec.read_text(encoding="utf-8"), None, mode="feature", repo=str(repo),
                     options={"app_name": "practice"})
    print(f"practice run {rid}: {'mock' if args.mock else 'real models'} · repo {repo.name}")
    Supervisor(rid).run()
    rd = run_dir_for(rid)
    if not args.no_change:
        changes.submit(rd, cr, source="practice")
        if changes.reopen_if_finished(rd):
            Supervisor(rid).run()
    m = compute(read_events(rd))
    s = Supervisor(rid).state
    t = m["tests"]
    checks = [
        ("app starts (every part)", bool((m.get("health") or {}).get("ok"))),
        ("tests all passing", t["total"] > 0 and t["passed"] + t.get("already_failing", 0) == t["total"]),
        ("criteria covered", t["criteria_total"] > 0 and t["criteria_covered"] == t["criteria_total"]),
        ("held-back tests", not t["held_back_total"] or t["held_back_passed"] == t["held_back_total"]),
        ("no stuck task", not any(x.status == "stuck" for x in s.tasks)),
        ("change request delivered", args.no_change or any(c.get("delivered") for c in m.get("change_timeline", []))),
        ("no human interventions", m["human_interventions"] == 0),
    ]
    print()
    for name, ok in checks:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}")
    secs = m["time"].get("active_seconds") or 0
    print(f"\n  tokens {m['tokens']['total']:,} · {int(secs // 60)} min working · guards fired: "
          f"{len(m.get('guards', []))} · report: runs/{rid}/docs/SUMMARY.md")
    (rd / "practice.json").write_text(_json.dumps({"checks": dict(checks), "tokens": m["tokens"]["total"]}),
                                      encoding="utf-8")
    return 0 if all(ok for _, ok in checks) else 1


def cmd_status(args) -> int:
    """Print the status report (organizers' format) of a run; the latest run if no id is given."""
    from core.settings import path_setting
    from core.status import status_text
    from core.supervisor import run_dir_for
    if args.run_id:
        rd = run_dir_for(args.run_id)
    else:
        runs = sorted((p for p in path_setting("runs").glob("r-*") if p.is_dir()), reverse=True)
        if not runs:
            print("no runs yet")
            return 1
        rd = runs[0]
    print(status_text(rd))
    return 0


def cmd_quota(args) -> int:
    """Free-tier budget left per model. Reads local run logs (no tokens); --live adds one 1-token call per model."""
    from core.quota import runs_left, usage
    from core.settings import config
    u = usage()
    print(f"{'model':28} {'used 24h':>9} {'used since 00:00 UTC':>21} {'limit/day':>10} {'left':>8}")
    for model, m in sorted(u["models"].items()):
        lim = f"{m['tpd']:,}" if m.get("tpd") else "-"
        left = f"{m['tokens_left']:,}" if m.get("tokens_left") is not None else "-"
        print(f"{model:28} {m['tokens_24h']:>9,} {m['tokens_today_utc']:>21,} {lim:>10} {left:>8}")
    n = runs_left(u)
    if n is not None:
        typical = (config("models").get("quota") or {}).get("typical_run_tokens", 150000)
        print(f"last run used {u['last_run_tokens'] or 0:,} tokens; a typical run ~{typical:,} -> about {n} full "
              f"run(s) left on the build models")
    print(f"midnight UTC (05:30 IST) is in {u['utc_midnight_in']}. Counts this machine's runs with the keys set "
          f"now only.")
    if u.get("other_keys_tokens"):
        print(f"(not counted: {u['other_keys_tokens']:,} tokens spent with other keys, or before 11 Dec when keys "
              f"were not tracked)")
    if args.live:
        from llm.gateway import live_limits
        print("\nlive check (1 token per model):")
        for model in u["models"]:
            if model.startswith("groq:"):
                print(f"  {model:28} {live_limits(model)}")
    return 0


def _organizers_report() -> list[str]:
    from core.settings import ROOT
    o = ROOT / "organizers"
    skills = [p.name for p in sorted((o / "skills").glob("*.md"))
              if p.read_text(encoding="utf-8").strip() and not p.read_text(encoding="utf-8").startswith("<!--")]
    import yaml as _y
    rules = _y.safe_load((o / "rules.yaml").read_text(encoding="utf-8")) if (o / "rules.yaml").exists() else []
    return [f"  organizers' skills : {', '.join(skills) or 'none'}",
            f"  organizers' rules  : {len(rules or [])}",
            f"  config/contest.yaml: {'yes' if (ROOT / 'config' / 'contest.yaml').exists() else 'no'}"]


def cmd_doctor(args) -> int:
    """Preflight check: every tool and key the factory needs. Never prints a key."""
    from llm.gateway import provider_health
    checks = []
    ok_py = sys.version_info >= (3, 11)
    checks.append(("Python >= 3.11", ok_py, sys.version.split()[0]))
    for name, cmd, required in [
        ("git", ["git", "--version"], True),
        ("Docker", ["docker", "--version"], False),          # optional: without it the app is checked locally
        ("Docker running", ["docker", "info", "--format", "{{.ServerVersion}}"], False),
        ("Node.js", ["node", "--version"], True),
        ("Aider", ["aider", "--version"], False),
        ("GitHub CLI", ["gh", "--version"], False),
        ("Ollama", ["ollama", "--version"], False),
    ]:
        v = _version(cmd)
        detail = v or ("not found" if required else "not found (fine: optional)")
        if name.startswith("Docker") and not v:
            detail = "not found (fine: the app is checked locally instead)"
        if name == "Aider" and v:
            from agents.builder import AIDER_VERSION
            if AIDER_VERSION not in v:
                detail = f"{v} (expected {AIDER_VERSION}: uv tool install --force aider-chat=={AIDER_VERSION})"
        checks.append((name + ("" if required else " (optional)"), bool(v) or not required, detail))
    try:
        import pypdf
        checks.append(("pypdf (PDF input)", True, pypdf.__version__))
    except ImportError:
        checks.append(("pypdf (PDF input)", False, "missing: uv pip install -r requirements.txt"))
    for prov, has_key in provider_health().items():
        if prov == "ollama":
            continue                                   # local, no key; checked as a tool above
        checks.append((f"{prov} key", has_key, "set" if has_key else "missing"))
    if not (ROOT / ".env").exists():
        checks.append((".env file", False, "copy .env.example to .env and fill it"))
    free = shutil.disk_usage(ROOT).free // (1024 ** 3)
    checks.append(("Free disk >= 10 GB", free >= 10, f"{free} GB"))
    width = max(len(c[0]) for c in checks)
    all_ok = True
    for name, ok, detail in checks:
        all_ok &= ok
        print(f"  {'OK ' if ok else 'XX '} {name.ljust(width)}  {detail}")
    print("\n".join(["", "organizers (docs/CONTEST-DAY.md):"] + _organizers_report()))
    print("ready" if all_ok else "not ready: fix the XX lines")
    return 0 if all_ok else 1


def cmd_sizecheck(args) -> int:
    """The builder's size check on every open task of a planned run, on the run's workspace: FITS or NO FIT per
    task, and where a big file moves the new code. No model calls, nothing written."""
    from types import SimpleNamespace
    from core import build_loop, state as st
    from core.settings import config, path_setting
    from core.supervisor import run_dir_for
    rd = run_dir_for(args.run_id)
    state = st.load(rd)
    if not state or not state.tasks:
        print(f"{args.run_id}: no planned tasks (plan the run first)")
        return 1
    for p in config("models")["providers"].values():     # no calls are made: a provider counts as having a key
        if (p or {}).get("key_env"):
            os.environ.setdefault(p["key_env"], "sizecheck")
    sup = SimpleNamespace(rd=rd, run_id=args.run_id, state=state, existing_repo=bool(state.extra.get("detected")),
                          read_json=lambda n: json.loads((rd / "docs" / n).read_text(encoding="utf-8")))
    ws = Path(state.extra.get("workspace", path_setting("workspaces") / args.run_id))
    parts, bad = state.extra.get("parts", {}), 0
    for t in state.tasks:
        if t.status in ("done", "dropped") or t.part not in parts:
            continue
        before = list(t.files)
        r = build_loop.size_report(sup, ws, t, parts[t.part])
        bad += not (r["fits"] or r["region"])
        how = "FITS" if r["fits"] else "REGION" if r["region"] else "NO FIT"
        print(f"task {t.id} {t.part:8} {how:6} ~{r['tokens']:,} tokens  {', '.join(r['files'])}")
        if r["region"]:
            print("    the files do not fit whole: the model edits the lines it picks (region edit)")
        if r["moved"]:
            print(f"    new code moves to a new file: {before} -> {t.files}")
        if r["fits"]:
            print(f"    fits: {', '.join(r['fits'])}")
    return 1 if bad else 0


def main(argv: list[str] | None = None) -> int:
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    load_env()
    p = argparse.ArgumentParser(prog="factory")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="start a new run")
    r.add_argument("--spec", required=True, help="problem statement file (text, Markdown or a typed PDF)")
    r.add_argument("--mode", default="new", choices=["new", "feature"])
    r.add_argument("--repo", help="existing codebase to change: a folder or a git URL (it is cloned; the original "
                                  "is not touched)")
    r.add_argument("--option", action="append",
                   help="run option, same as the start form: backend=python-fastapi frontend=none database=sqlite "
                        "auth=mock minutes=60 max_attempts=3 app_name=my-app (input, not an intervention)")
    r.add_argument("--override", action="append", help="raw blueprint key=value (advanced)")
    r.add_argument("--mock", action="store_true", help="use canned model replies")
    rs = sub.add_parser("resume", help="continue a stopped or crashed run")
    rs.add_argument("run_id")
    rs.add_argument("--mock", action="store_true")
    m = sub.add_parser("metrics", help="print a run's metrics")
    m.add_argument("run_id")
    sub.add_parser("doctor", help="check that this machine is ready")
    sub.add_parser("models", help="ping every model in config/models.yaml")
    c = sub.add_parser("change", help="give a running (or finished) run a change request")
    c.add_argument("run_id")
    c.add_argument("--text", help="the change request text")
    c.add_argument("--file", help="a file with the change request (text, Markdown or a typed PDF)")
    c.add_argument("--mock", action="store_true")
    pr = sub.add_parser("practice", help="the factory's own check: shop rehearsal + change request, PASS/FAIL")
    pr.add_argument("--mock", action="store_true", help="canned replies on the todo problem (0 tokens)")
    pr.add_argument("--no-change", action="store_true", help="skip the change request")
    sp = sub.add_parser("status", help="status report of a run (default: the latest)")
    sp.add_argument("run_id", nargs="?")
    sz = sub.add_parser("sizecheck", help="would each planned task's smallest builder prompt fit a model? "
                                          "(no tokens; run it before a real run on a big repo)")
    sz.add_argument("run_id")
    sm = sub.add_parser("smoke", help="rebuild one task of a saved run with real models, through the gate "
                                      "(a few thousand tokens; push off; the run's workspace is restored)")
    sm.add_argument("run_id")
    sm.add_argument("task", type=int)
    sm.add_argument("--attempts", type=int, default=1)
    sm.add_argument("--model", help="put this provider:model first in the builder's chain")
    q = sub.add_parser("quota", help="free-tier tokens left per model (reads local logs, no tokens)")
    q.add_argument("--live", action="store_true", help="also ask Groq (one 1-token call per model)")
    args = p.parse_args(argv)
    if getattr(args, "mock", False):
        os.environ["FACTORY_MOCK_LLM"] = "1"
    if args.cmd in ("run", "resume", "change", "practice", "smoke"):
        os.environ.setdefault("FACTORY_CONSOLE", "1")      # one line per step in the terminal
    return {"run": cmd_run, "resume": cmd_resume, "metrics": cmd_metrics, "doctor": cmd_doctor,
            "models": cmd_models, "quota": cmd_quota, "change": cmd_change, "status": cmd_status,
            "practice": cmd_practice, "sizecheck": cmd_sizecheck,
            "smoke": lambda a: __import__("core.smoke", fromlist=["run"]).run(a.run_id, a.task, a.attempts, a.model)
            }[args.cmd](args)


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")   # redirected on Windows it is cp1252: "?" instead of a crash
    sys.exit(main())

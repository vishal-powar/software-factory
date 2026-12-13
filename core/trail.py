"""The trail the judges read: factory-logs/ and FACTORY.md in the app's repo, committed with every push.

- Every model call (prompt + reply) is saved to runs/<id>/prompts/ as it happens (save_prompt), secrets masked.
- commit(sup, ws) copies the run's events, prompts, documents and screenshots into <repo>/factory-logs/, writes
  FACTORY.md (how the factory works, how it tested its work, the decisions it made and why, where it got stuck and
  what a person did) and a short README section, all from the run's own records: no model call, nothing invented.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

from core.settings import mask

STAGES = ["intake", "requirements", "architecture", "scaffold", "plan", "build", "integration", "deliver"]
DOCS = ("spec.md", "docs/requirements.md", "docs/plan.md", "docs/changes.md", "docs/review.md", "docs/SUMMARY.md",
        "docs/repo.md", "docs/design.md", "docs/contract.md", "metrics.json", "status.md", "ui_check.json")
README_MARK = "<!-- software-factory -->"


# ------------------------------------------------------------------ prompts
def save_prompt(log, agent: str, task, model: str, messages: list[dict] | str, reply: str) -> None:
    """runs/<id>/prompts/<n>-<agent>.md: what was sent and what came back. Never raises."""
    try:
        d = Path(log.path).parent / "prompts"
        d.mkdir(parents=True, exist_ok=True)
        n = len(list(d.glob("*.md"))) + 1
        if isinstance(messages, str):
            body = messages
        else:
            body = "\n\n".join(f"### {m.get('role', '?')}\n\n{m.get('content', '')}" for m in messages)
        text = (f"# {agent}" + (f" · task {task}" if task else "") + f" · {model}\n\n## Prompt\n\n{body}\n\n"
                f"## Reply\n\n{reply}\n")
        (d / f"{n:04d}-{re.sub(r'[^a-z0-9_-]', '', agent.lower()) or 'agent'}.md").write_text(
            mask(text)[:200_000], encoding="utf-8")
    except Exception:                                    # noqa: BLE001 - the trail never stops a run
        pass


# ------------------------------------------------------------------ FACTORY.md
def _events(rd: Path) -> list[dict]:
    out = []
    p = rd / "events.jsonl"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out


def _d(e: dict) -> dict:
    return e.get("data") or e


def factory_md(sup) -> str:
    from core.metrics import compute
    rd = sup.rd
    ev = _events(rd)
    m = compute(ev)
    reqs = sup.read_json("requirements.json") or {}
    t = m.get("tests", {})
    lines = ["# FACTORY.md", "",
             "This app was changed by an autonomous software factory. Everything below is generated from the run's own "
             "event log (`factory-logs/events.jsonl`); every prompt and reply is in `factory-logs/prompts/`.", "",
             "## How the factory works", "",
             "Stations, in order: " + " → ".join(STAGES) + ".",
             "",
             "- **requirements**: the problem becomes numbered acceptance criteria (AC-n), with assumptions written down.",
             "- **plan**: small tasks, each owning some criteria and files, split by part (API / web).",
             "- **build**, per task: a test writer writes tests for the task's criteria first (plus hidden held-back "
             "tests the builder never sees); a builder (Aider + an open model) changes the code; a gate runs "
             "lint, typecheck/build and the FULL test suite; only a green result is committed, otherwise the change is "
             "reverted and retried with the failure as feedback.",
             "- **review**: a second model (not the builder's) and rule checks read every task's diff before commit.",
             "- **integration**: the database is reset, the full suites run again, the app is started and its health "
             "checked; then the work is pushed to `main`.",
             "- New GitHub issues and change requests arriving during the run go through the same path.", "",
             "## How it tested its own work", "",
             f"- Final test run: **{t.get('passed', 0)} of {t.get('total', 0)}** tests passing"
             + (f" ({t.get('already_failing')} already failing before the factory)" if t.get("already_failing") else "")
             + ".",
             f"- Acceptance criteria with a passing test: **{t.get('criteria_covered', 0)} of {t.get('criteria_total', 0)}**.",
             f"- Held-back tests (written first, never shown to the builder): {t.get('held_back_passed', 0)} of "
             f"{t.get('held_back_total', 0)} passing.",
             f"- Commits: {m.get('commits', 0)} (each one after a green gate); reverted attempts: {m.get('reverts', 0)}.",
             f"- App started and answered: {'yes' if (m.get('health') or {}).get('ok') else 'no / not checked'}."]
    fc = sup.state.extra.get("fresh_check") or {}
    if fc:
        lines.append(f"- Fresh-clone check (install, database reset, build, tests in an empty folder): "
                     f"{'all OK' if fc.get('ok') else 'not all OK'} " + json.dumps(fc.get("parts") or {}))
    rv = m.get("review") or {}
    if rv:
        lines.append(f"- Review: {json.dumps(rv)[:300]}")
    lines += ["", "## Decisions it made, and why", ""]
    decisions = [f"- {a}" for a in (reqs.get("assumptions") or [])]
    bp = sup.blueprint()
    decisions += [f"- {a}" for a in (getattr(bp, "assumptions", None) or []) if f"- {a}" not in decisions]
    for e in ev:
        d, typ = _d(e), e.get("type")
        if typ == "guard":
            decisions.append(f"- Guard **{d.get('guard')}**: {str(d.get('what', ''))[:300]}")
        elif typ == "change_applied":
            decisions.append(f"- Change request applied: {str(d.get('summary') or d.get('how') or '')[:300]}")
        elif typ == "decision":
            pass                                         # already in the assumptions ("Unclear: ... -> ...")
        elif typ == "question":
            decisions.append(f"- Asked a person: {str(d.get('question', ''))[:300]}")
        elif typ == "answer":
            decisions.append(f"- Answer received: {str(d.get('answer') or d.get('text') or '')[:300]}")
    lines += decisions or ["- No assumptions were needed beyond the problem statement."]
    lines += ["", "## Where it got stuck, and what a person did", ""]
    stuck = []
    for task in sup.state.tasks:
        if task.status in ("stuck", "unverified", "partial"):
            stuck.append(f"- Task {task.id} \"{task.title}\": {task.status}"
                         + (f" ({task.stuck_reason})" if getattr(task, "stuck_reason", None) else ""))
    lines += stuck or ["- No task got stuck."]
    lines += tests_section(sup, ev)
    lines += look_section(sup, ev)
    hi = m.get("human_interventions", 0)
    people = [f"- {e.get('ts', '')[11:19]} {e.get('type')}: {str(_d(e).get('text') or _d(e).get('what') or _d(e).get('answer') or '')[:200]}"
              for e in ev if e.get("type") in ("human", "answer", "stop", "restart", "resume")]
    lines += ["", f"Human interventions: **{hi}**."] + people
    tok = m.get("tokens") or {}
    lines += ["", "## Models and cost", "",
              f"- Model calls: {m.get('llm_calls', 0)}; tokens: {tok.get('total', 0)} "
              f"(prompt {tok.get('prompt', 0)}, completion {tok.get('completion', 0)}); cost: ${m.get('cost_usd', 0)}."]
    lines += [f"- {k}: {v} tokens" for k, v in (tok.get("by_model") or {}).items()]
    return mask("\n".join(lines)) + "\n"


TEST_GUARDS = ("test judge", "test doctor", "end-of-run test check", "tests parked", "known failing")


def look_section(sup, ev: list[dict]) -> list[str]:
    """How the frontend was made to look finished: UI library, design brief, and what the UI checks found."""
    lib = sup.state.extra.get("ui_library")
    brief = (Path(sup.rd) / "docs" / "design.md").exists()
    checks = [_d(e) for e in ev if e.get("type") == "ui_check"]
    if not (lib or brief or checks):
        return []
    lines = ["", "## Look and feel", ""]
    if lib:
        lines.append(f"- UI library: **{lib}** (set up by code at scaffold; `standards/design-system/`).")
    if brief:
        lines.append("- Design brief written after the plan and given to every frontend task: "
                     "[`factory-logs/design.md`](factory-logs/design.md).")
    for c in checks[-1:]:
        found = c.get("problems") or []
        lines.append(f"- UI checks (static{' + browser at 1280px and 360px' if c.get('browser') else ''}): "
                     + ("no problems found." if not found else f"{len(found)} to look at:"))
        lines += [f"  - {p}" for p in found[:10]]
        if not c.get("browser") and c.get("why"):
            lines.append(f"  - browser check not run: {c['why']}")
        elif c.get("browser"):
            lines.append("  - screenshots: `factory-logs/screenshots/ui-desktop.png`, `ui-phone.png`")
    return lines


def tests_section(sup, ev: list[dict]) -> list[str]:
    """Every test the factory judged, changed or parked, and why: tests are the baseline the code is graded on, so a
    person must be able to see each change to them."""
    lines = ["", "## Tests the factory judged, changed or parked", ""]
    verdicts = sup.state.extra.get("test_verdicts") or {}
    for key, vs in verdicts.items():
        role, rel = key.split(":", 1)
        rounds = {1: "before the build", 2: "after the one rewrite", 3: "at the end of the run"}
        for v in vs:
            lines.append(f"- `{rel}` ({role}){' :: ' + v['test'] if v.get('test') else ''}: **{v['verdict']}** "
                         f"{rounds.get(v.get('round'), '')}: {v.get('evidence', '')}")
    acts = [f"- {e.get('ts', '')[11:19]} task {e.get('task', '-')} [{_d(e).get('guard')}]: {str(_d(e).get('what', ''))[:300]}"
            for e in ev if e.get("type") == "guard" and _d(e).get("guard") in TEST_GUARDS]
    lines += acts
    parked = sup.state.extra.get("parked_tests") or []
    if parked:
        lines += ["", "Parked tests (not in the project; kept with the reason in `factory-logs/pending-tests/`):"]
        lines += [f"- task {p['task']} ({p['role']}): `{p['file']}`: {p['why'][:200]}" for p in parked]
    if len(lines) == 3:
        lines.append("- No test was judged unfair, changed or parked.")
    else:
        lines.append("\nA test rewritten before the build replaced the first version, which is in `factory-logs/prompts/` "
                     "(test writer replies); a test doctor correction is its own commit (`test: corrected by the test "
                     "doctor`).")
    return lines


def readme_section(sup) -> str:
    reqs = sup.read_json("requirements.json") or {}
    crit = [c for c in reqs.get("criteria", []) if not c.get("superseded_by")]
    lines = [README_MARK, "## What the software factory added", "",
             (reqs.get("summary") or "").strip() or "Changes made by an autonomous software factory run.", ""]
    lines += [f"- {c['id']}: {c.get('text', '')}" for c in crit[:30]]
    lines += ["", "How it was built and tested: see [FACTORY.md](FACTORY.md) and `factory-logs/`.", ""]
    return "\n".join(lines)


# ------------------------------------------------------------------ commit
def commit(sup, ws: Path) -> str | None:
    """Copy the trail into the repo and commit it (called before every push). Never raises."""
    try:
        from tools import git
        ws = Path(ws)
        out = ws / "factory-logs"
        out.mkdir(exist_ok=True)
        rd = sup.rd
        for name in DOCS:
            src = rd / name
            if src.exists():
                (out / Path(name).name).write_text(mask(src.read_text(encoding="utf-8", errors="replace")),
                                                   encoding="utf-8")
        if (rd / "events.jsonl").exists():
            (out / "events.jsonl").write_text(mask((rd / "events.jsonl").read_text(encoding="utf-8")), encoding="utf-8")
        if (rd / "prompts").is_dir():
            dst = out / "prompts"
            dst.mkdir(exist_ok=True)
            for p in (rd / "prompts").glob("*.md"):
                if not (dst / p.name).exists():
                    shutil.copyfile(p, dst / p.name)
        pend = rd / "pending_tests"
        if pend.is_dir():                        # parked tests, renamed so no test runner picks them up
            for f in pend.rglob("*"):
                if f.is_file():
                    dst = out / "pending-tests" / f.relative_to(pend)
                    dst = dst.with_name(dst.name if dst.name.endswith(".why.md") else dst.name + ".txt")
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    dst.write_text(mask(f.read_text(encoding="utf-8", errors="replace")), encoding="utf-8")
        (ws / "FACTORY.md").write_text(factory_md(sup), encoding="utf-8")
        readme = ws / "README.md"
        text = readme.read_text(encoding="utf-8") if readme.exists() else ""
        if sup.state.tasks and any(t.status == "done" for t in sup.state.tasks):
            sec = readme_section(sup)
            text = text.split(README_MARK)[0].rstrip() + "\n\n" + sec if README_MARK in text else \
                text.rstrip() + "\n\n" + sec
            readme.write_text(text, encoding="utf-8")
        git._git(ws, "add", "-f", "factory-logs", "FACTORY.md")
        if readme.exists():
            git._git(ws, "add", "README.md")
        if git._git(ws, "diff", "--cached", "--name-only", check=False):
            git._git(ws, "commit", "-q", "-m", "docs: factory trail (factory-logs/, FACTORY.md, README)")
            return git.head(ws)
    except Exception as e:                               # noqa: BLE001
        try:
            sup.log.emit("notice", phase="deliver", what=f"trail not committed: {e}"[:300])
        except Exception:                                # noqa: BLE001
            pass
    return None

"""The Reviewer: code standards checked on every task, cheapest checks first (token rule T2).

1. Rule checks (free): every rule in standards/rules.yaml with `check: {type: regex}` is run on the lines the
   task ADDED (from `git diff`), only in files its `applies_to` globs match. `type: script` rules run a command
   when the tool is installed (skipped and logged otherwise).
2. AI review (one call per task, small model, on the final diff only): the rules with `check: {type: reviewer}`
   that apply to the changed files, plus "does the diff do what the criteria ask". Off, advisory or blocking:
   `quality.review.ai` in config/factory.yaml. Advisory by default: an AI reviewer's opinion should not throw
   away code that passes every test, but its findings go in the report.

Blockers from the rule checks fail the attempt: the builder gets the findings and fixes them in place (no revert,
the tests already pass). Findings are written to docs/review.md and counted on the scorecard.

Rules are meant to be edited on contest morning (the organizers share their code standards at 10:00).
"""
from __future__ import annotations

import fnmatch
import re
import shutil
import subprocess
from pathlib import Path

import yaml

from core.settings import config, path_setting
from tools import git

SEVERITIES = ("blocker", "major", "minor")
TEST_LIKE = re.compile(r"(^|/)(tests?|__tests__|spec|specs)/|(^|/)test_[^/]*$|_test\.[a-z]+$|\.(test|spec)\.[jt]sx?$"
                       r"|Tests?\.(java|cs|kt)$", re.I)


def load_rules() -> list[dict]:
    """Our rules (standards/rules.yaml) + the organizers' (organizers/rules.yaml), theirs added on top. A rule of
    theirs with the same id as one of ours replaces ours; everything else of ours stays."""
    from core.settings import ROOT
    rules: list[dict] = []
    for p in (path_setting("standards") / "rules.yaml", ROOT / "organizers" / "rules.yaml"):
        if p.exists():
            for r in yaml.safe_load(p.read_text(encoding="utf-8")) or []:
                if isinstance(r, dict) and r.get("id"):
                    rules = [x for x in rules if x.get("id") != r["id"]] + [r]
    return rules


def _matches(path: str, globs: list[str]) -> bool:
    if not globs:
        return False
    for g in globs:
        if fnmatch.fnmatch(path, g) or (g.startswith("**/") and fnmatch.fnmatch(path, g[3:])):
            return True
    return False


def added_lines(diff_text: str) -> list[tuple[str, int, str]]:
    """(file, line number, text) for every line added in a unified diff."""
    out, path, line = [], None, 0
    for raw in diff_text.splitlines():
        if raw.startswith("+++ "):
            path = raw[6:] if raw.startswith("+++ b/") else None
        elif raw.startswith("@@"):
            m = re.search(r"\+(\d+)", raw)
            line = int(m.group(1)) if m else 0
        elif path and raw.startswith("+"):
            out.append((path, line, raw[1:]))
            line += 1
        elif path and not raw.startswith("-"):
            line += 1
    return out


def rule_checks(ws: Path, base: str, rules: list[dict] | None = None) -> list[dict]:
    """Free checks on the lines added since `base`. Returns findings."""
    rules = load_rules() if rules is None else rules
    git._git(ws, "add", "--intent-to-add", ".", check=False)       # new files must show up in the diff too
    diff_text = git._git(ws, "diff", base, "--unified=0", check=False)
    lines = added_lines(diff_text)
    findings: list[dict] = []
    for r in rules:
        chk = r.get("check") or {}
        if chk.get("type") == "regex":
            pat = re.compile(chk["pattern"], re.I if chk.get("ignore_case", True) else 0)
            hits = 0
            for path, n, text in lines:
                if not _matches(path, r.get("applies_to") or ["**/*"]):
                    continue
                if r.get("skip_tests") and TEST_LIKE.search(path):
                    continue
                if any(_matches(path, [x]) for x in r.get("exclude") or []):
                    continue
                if pat.search(text):
                    findings.append({"rule_id": r["id"], "severity": r.get("severity", "minor"), "file": path,
                                     "line": n, "issue": r["rule"], "code": text.strip()[:120], "by": "rules"})
                    hits += 1
                    if hits >= 5:                                  # enough to fix the pattern
                        break
        elif chk.get("type") == "script" and not str(chk.get("run", "")).startswith("builtin:"):
            exe = str(chk.get("run", "")).split()[0] if chk.get("run") else ""
            if not exe or not shutil.which(exe):
                continue                                           # tool not installed: skipped (logged by caller)
            from core.settings import project_env
            p = subprocess.run(chk["run"], cwd=ws, shell=True, capture_output=True, text=True, timeout=180,
                               check=False, env=project_env())
            if p.returncode != 0:
                findings.append({"rule_id": r["id"], "severity": r.get("severity", "minor"), "file": "-",
                                 "line": 0, "issue": r["rule"], "code": (p.stdout + p.stderr)[-200:], "by": "rules"})
    return findings


def ai_review(sup, ws: Path, base: str, task, criteria: list[dict]) -> list[dict]:
    """One small-model call on the task's final diff. Returns findings (severity-tagged)."""
    from agents.base import run_agent
    cfg = (config("factory").get("quality") or {}).get("review") or {}
    git._git(ws, "add", "--intent-to-add", ".", check=False)
    diff_text = git._git(ws, "diff", base, check=False)
    files = sorted({p for p, _, _ in added_lines(git._git(ws, "diff", base, "--unified=0", check=False))})
    rules = [r for r in load_rules() if (r.get("check") or {}).get("type") == "reviewer"
             and (not r.get("applies_to") or any(_matches(f, r["applies_to"]) for f in files))]
    limit = int(cfg.get("max_diff_chars", 6000))
    out = run_agent("reviewer", {
        "rules": "\n".join(f"- {r['id']} ({r.get('severity', 'minor')}): {r['rule']}" for r in rules) or
                 "- (no extra rules for these files)",
        "criteria": "\n".join(f"- {c['id']}: {c['text']}" for c in criteria) or "- (none)",
        "task": task.title,
        "diff": diff_text[:limit] + ("\n... (diff trimmed)" if len(diff_text) > limit else ""),
    }, log=sup.log, phase="build", task=task.id)
    found = []
    for f in out.get("findings", []) or []:
        sev = f.get("severity") if f.get("severity") in SEVERITIES else "minor"
        found.append({"rule_id": f.get("rule_id", "AI"), "severity": sev, "file": f.get("file", "-"),
                      "line": f.get("line", 0), "issue": f.get("issue") or f.get("fix") or "", "by": "ai"})
    return found


def feedback_text(findings: list[dict]) -> str:
    lines = ["Code review found problems that must be fixed (keep the tests passing):"]
    for f in findings[:12]:
        lines.append(f"- {f['rule_id']} [{f['severity']}] {f['file']}:{f['line']}: {f['issue']}"
                     + (f"  -> `{f['code']}`" if f.get("code") else ""))
    return "\n".join(lines)


def write_doc(sup, task, findings: list[dict], ai_ran: bool) -> None:
    md = sup.rd / "docs" / "review.md"
    head = "" if md.exists() else ("# Code review\n\nRule checks (free) on every task; AI review on the final diff "
                                   "(see standards/rules.yaml).\n\n")
    rows = "".join(f"| {f['rule_id']} | {f['severity']} | {f['by']} | `{f['file']}:{f['line']}` | {f['issue']} |\n"
                   for f in findings)
    with open(md, "a", encoding="utf-8") as fh:
        fh.write(f"{head}## Task {task.id}: {task.title}\n\n"
                 + (f"| Rule | Severity | By | Where | Issue |\n| --- | --- | --- | --- | --- |\n{rows}\n" if findings
                    else "No findings.\n\n")
                 + ("" if ai_ran else "_AI review off for this task._\n\n"))

"""Runs a stack's commands (install, lint, test, build) inside one part of the generated app.

Commands come from stacks/<stack>/profile.yaml. `{python}` is replaced by that part's own
virtual-environment Python (created on first use), so generated apps never share packages
with the factory or with each other. Works on Windows and Linux.

run_step(part_dir, profile, "test") -> StepResult(ok, output, passed, total, tests)
"""
from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from core.settings import path_setting, project_env
from tools.junit import parse_junit

TIMEOUTS = {"install": 900, "lint": 180, "test": 600, "test_one": 600, "build": 600}


@dataclass
class StepResult:
    ok: bool
    output: str = ""
    seconds: float = 0.0
    passed: int = 0
    total: int = 0
    tests: dict[str, bool] = field(default_factory=dict)   # test id -> passed
    ran: bool = True                                        # False when the command could not run at all


def load_profile(stack: str) -> dict:
    with open(path_setting("stacks") / stack / "profile.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def venv_python(part_dir: Path) -> Path:
    v = part_dir / ".venv"
    return v / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def ensure_venv(part_dir: Path) -> Path:
    py = venv_python(part_dir)
    if not py.exists():
        subprocess.run([sys.executable, "-m", "venv", str(part_dir / ".venv")], check=True,
                       capture_output=True, timeout=300)
    return py


CHANGED_EXT = {"{changed_py}": (".py",), "{changed_js}": (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue"),
               "{changed}": ()}


def changed_files(part_dir: Path) -> list[str]:
    """Files changed since the last commit (tracked and new), relative to part_dir. Existing-repo mode lints
    only these, so old lint errors in code we never touched cannot fail our gate."""
    out: list[str] = []
    for args in (["diff", "--name-only", "--relative", "HEAD"], ["ls-files", "--others", "--exclude-standard"]):
        p = subprocess.run(["git", *args], cwd=part_dir, capture_output=True, text=True, check=False)
        out += [l.strip() for l in (p.stdout or "").splitlines() if l.strip()]
    return sorted({f for f in out if (Path(part_dir) / f).exists()})


class _Skip(Exception):
    pass


def _command(profile: dict, step: str, part_dir: Path, files: list[str] | None) -> list[str] | str | None:
    cmd = profile.get(step)
    if not cmd:
        return None
    if "{python}" in cmd:
        py = ensure_venv(part_dir) if profile.get("venv") else Path(sys.executable)
        cmd = cmd.replace("{python}", f'"{py}"')
    cmd = cmd.replace("{files}", " ".join(f'"{f}"' for f in (files or [])))
    cmd = cmd.replace("{include_files}", " ".join(f'--include "{f}"' for f in (files or [])))   # ng test
    for ph, exts in CHANGED_EXT.items():
        if ph in cmd:
            ch = [f for f in changed_files(part_dir) if not exts or f.endswith(exts)]
            if not ch:
                raise _Skip(f"no changed files for {step}")
            cmd = cmd.replace(ph, " ".join(f'"{f}"' for f in ch))
    if os.name == "nt" or "&&" in cmd or "||" in cmd:
        return cmd                                   # run through the shell (Windows, or chained commands)
    return shlex.split(cmd)


def trim(text: str, limit: int = 4000) -> str:
    """Keep the end of long output (where errors are), so retries don't waste tokens."""
    text = text or ""
    return text if len(text) <= limit else "...(trimmed)...\n" + text[-limit:]


# a file with a line number (a.ts(12,3), a.py:3:1, A.java:[12,5], File "a.py", line 3), or the word error
_ERROR_LINE = re.compile(r"""\berror\b|[\w)\]]\.\w+(?:\(|:\[?)\d+|File ".+", line \d+""", re.I)


def first_errors(text: str, limit: int) -> str:
    """A compiler's or linter's output from its first error on, cut at `limit`. The end can hold no place at all: one
    long type message filled it in 17 of 29 saved build failures. Very long lines keep their start and end, and
    each error keeps only as many of its detail lines as lets the most errors in: every place counts."""
    text = text or ""
    if len(text) <= limit:
        return text
    lines = text.splitlines()
    at = next((i for i, ln in enumerate(lines) if _ERROR_LINE.search(ln)
               and not re.search(r"\bwarning\b", ln, re.I)), None)
    if at is None:
        return trim(text, limit)
    while at and lines[at][:1].isspace():               # eslint names the file above its errors
        at -= 1
    lines = [ln if len(ln) <= 320 else f"{ln[:200]} ... {ln[-110:]}" for ln in lines[at:]]
    kept = ""
    for most in (len(lines), 8, 4, 2):                  # detail lines per error
        n, rows = 0, []
        for ln in lines:
            n = n + 1 if ln[:1].isspace() and not re.match(r"\s+\d+:\d+", ln) else 0      # eslint indents its errors
            rows += [ln] if n <= most else []
        kept = "\n".join(rows)
        if len(kept) <= limit:
            return kept
    return kept[:limit].rsplit("\n", 1)[0] + "\n...(more errors cut)..."


def run_step(part_dir: Path, profile: dict, step: str, files: list[str] | None = None) -> StepResult:
    part_dir = Path(part_dir)
    try:
        cmd = _command(profile, step, part_dir, files)
    except _Skip as e:
        return StepResult(ok=True, output=f"({e})", ran=False)
    if cmd is None:
        return StepResult(ok=True, output=f"(no '{step}' command in profile)", ran=False)
    junit_glob = profile.get("junit") or ".factory/junit.xml"
    if step.startswith("test"):
        (part_dir / ".factory").mkdir(parents=True, exist_ok=True)
        for old in part_dir.glob(junit_glob):
            old.unlink(missing_ok=True)
    t0 = time.monotonic()
    try:
        p = subprocess.run(cmd, cwd=part_dir, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=TIMEOUTS.get(step, 300), shell=isinstance(cmd, str),
                           env=project_env({"PYTHONDONTWRITEBYTECODE": "1", "CI": "1",
                                            "NO_COLOR": "1", "FORCE_COLOR": "0",   # no colour codes: waste tokens
                                            **{k: str(v) for k, v in (profile.get("env") or {}).items()}}))
        out, code = (p.stdout or "") + (p.stderr or ""), p.returncode
    except subprocess.TimeoutExpired as e:
        out, code = f"TIMEOUT after {e.timeout}s\n{e.stdout or ''}", -1
    except OSError as e:
        return StepResult(ok=False, output=f"could not run {step}: {e}", ran=False)
    out = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", out)    # strip any colour codes left
    res = StepResult(ok=code == 0, output=first_errors(out, 20_000) if step in ("lint", "build", "typecheck") else trim(out),
                     seconds=round(time.monotonic() - t0, 1))
    if step.startswith("test") and profile.get("results") == "exit":
        # this project's test tool gives no per-test report: the whole suite counts as one test
        res.tests = {"(whole test suite)": code == 0}
        res.total, res.passed = 1, int(code == 0)
        return res
    if step.startswith("test"):
        res.tests = {}
        for f in sorted(part_dir.glob(junit_glob)):
            res.tests.update(parse_junit(f))
        if profile.get("test_ext") in (".java", ".kt"):
            from tools.junit import map_class_ids
            res.tests = map_class_ids(res.tests, part_dir)
        res.total = len(res.tests)
        res.passed = sum(res.tests.values())
        if not res.tests:                         # collection error, syntax error, no tests found
            res.ran = code in (0, 5) and "error" not in out.lower()
            res.ok = False if code not in (0, 5) else res.ok
    return res

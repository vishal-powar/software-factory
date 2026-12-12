"""Git operations on a generated app's workspace (workspaces/<run-id>/ is its own repo).

The factory commits after every green step and reverts to the last green commit on failure,
so the workspace is never left broken. Commit messages follow Conventional Commits.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from core.settings import env

AUTHOR = ["-c", "user.name={}", "-c", "user.email={}"]


def auth_args() -> list[str]:
    """GITHUB_TOKEN (or GH_TOKEN) in .env -> an HTTP header for github.com, so a private repo can be cloned and
    pushed without the token ever being written into a remote URL, .git/config or a log."""
    import base64
    tok = env("GITHUB_TOKEN") or env("GH_TOKEN")
    if not tok:
        return []
    b64 = base64.b64encode(f"x-access-token:{tok}".encode()).decode()
    return ["-c", f"http.https://github.com/.extraheader=AUTHORIZATION: basic {b64}"]


def identity() -> tuple[str, str]:
    """The factory's own git name (rule: only the factory commits, with its own name)."""
    return (env("GIT_AUTHOR_NAME") or "Software Factory",
            env("GIT_AUTHOR_EMAIL") or "software-factory@users.noreply.github.com")


def _git(ws: Path, *args: str, check: bool = True) -> str:
    name, email = identity()
    net = args[0] in ("clone", "push", "fetch", "pull", "ls-remote") if args else False
    p = subprocess.run(["git", "-c", f"user.name={name}", "-c", f"user.email={email}",
                        "-c", "core.autocrlf=input", *(auth_args() if net else []), *args],
                       cwd=ws, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
                       env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if check and p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {p.stderr.strip()[-500:]}")
    return p.stdout.strip()


def init(ws: Path) -> None:
    if not (Path(ws) / ".git").exists():
        _git(ws, "init", "-q", "-b", "main")


def head(ws: Path) -> str | None:
    out = _git(ws, "rev-parse", "HEAD", check=False)
    return out if out and " " not in out else None


def commit(ws: Path, message: str) -> str | None:
    """Stage everything and commit. Returns the new sha, or None if nothing changed."""
    _git(ws, "add", "-A")
    if not _git(ws, "status", "--porcelain"):
        return None
    _git(ws, "commit", "-q", "-m", message)
    return head(ws)


def revert_to(ws: Path, sha: str) -> None:
    """Throw away every change since `sha` (tracked and untracked; ignored files like .venv stay)."""
    _git(ws, "reset", "-q", "--hard", sha)
    _git(ws, "clean", "-q", "-fd")


def diff(ws: Path, since: str | None = None, limit: int = 12000) -> str:
    out = _git(ws, "diff", since, "--", ".") if since else _git(ws, "diff", "HEAD")
    return out[:limit]


def changed_files(ws: Path, since: str) -> list[str]:
    _git(ws, "add", "-A")
    return [l for l in _git(ws, "diff", "--cached", "--name-only", since).splitlines() if l]


def push_to(ws: Path, branch: str, tries: int = 3) -> tuple[bool, str]:
    """Push HEAD to origin/<branch>. Rejected (someone else pushed, e.g. a new issue's commit elsewhere)? Fetch,
    rebase our commits on top, push again. A rebase conflict is aborted (nothing is lost locally) and reported."""
    last = ""
    for _ in range(tries):
        try:
            _git(ws, "push", "origin", f"HEAD:refs/heads/{branch}")
            return True, ""
        except RuntimeError as e:
            last = str(e)
            if "rejected" not in last and "fetch first" not in last and "non-fast-forward" not in last:
                return False, last
        try:
            _git(ws, "fetch", "-q", "origin", branch)
            _git(ws, "rebase", "-q", "-X", "theirs", f"origin/{branch}")
        except RuntimeError as e:
            # final run fc61: a conflict in FACTORY.md / factory-logs left every later push failing. "theirs" in a
            # rebase = our own commits win on conflicting lines; if even that fails, abort and report.
            _git(ws, "rebase", "--abort", check=False)
            return False, f"push rejected and rebase failed: {e}"[:500]
    return False, last


def log(ws: Path, n: int = 50) -> list[str]:
    return _git(ws, "log", f"-{n}", "--pretty=format:%h %s", check=False).splitlines()

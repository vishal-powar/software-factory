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


def _git(ws: Path, *args: str, check: bool = True) -> str:
    name = env("GIT_AUTHOR_NAME") or "Software Factory"
    email = env("GIT_AUTHOR_EMAIL") or "factory@users.noreply.github.com"
    p = subprocess.run(["git", "-c", f"user.name={name}", "-c", f"user.email={email}",
                        "-c", "core.autocrlf=false", *args],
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


def log(ws: Path, n: int = 50) -> list[str]:
    return _git(ws, "log", f"-{n}", "--pretty=format:%h %s", check=False).splitlines()

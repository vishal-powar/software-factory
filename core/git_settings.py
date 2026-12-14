"""Git & GitHub on the control screen (Settings > Git & GitHub). Same rules as the model keys (core/local_models.py):
the token goes to the factory's `.env` only, is never returned by any function here (status shows "set" and its last
4 characters), and a test sends it only to api.github.com and to git as an HTTP header (tools/git.py: auth_args).

- GITHUB_TOKEN: clone private repos and push the run's branch. Without it git uses this machine's own credentials
  (Git Credential Manager, gh auth), exactly as before.
- GIT_AUTHOR_NAME / GIT_AUTHOR_EMAIL: the name the factory commits under (default "Software Factory").
- Whether runs push by default is factory.defaults.push (a normal setting, core/ui_settings.py).
"""
from __future__ import annotations

import os
import re
import subprocess

from core import local_models as lm
from core.settings import config

TOKEN = "GITHUB_TOKEN"
NAME, EMAIL = "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL"
DEFAULT_NAME, DEFAULT_EMAIL = "Software Factory", "software-factory@users.noreply.github.com"
EMAIL_RX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
REPO_RX = re.compile(r"(?:github\.com[/:])?([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$")
TOKEN_URL = "https://github.com/settings/personal-access-tokens/new"


def _token() -> str:
    return lm._env_value(TOKEN) or lm._env_value("GH_TOKEN")


def status() -> dict:
    tok = {**lm.key_status(TOKEN)}
    if not tok["set"] and lm._env_value("GH_TOKEN"):
        tok = {**lm.key_status("GH_TOKEN")}
    return {
        "token": tok,
        "name": lm._env_value(NAME) or "", "email": lm._env_value(EMAIL) or "",
        "default_name": DEFAULT_NAME, "default_email": DEFAULT_EMAIL,
        "push_default": bool((config("factory").get("defaults") or {}).get("push", False)),
        "token_url": TOKEN_URL,
    }


def set_token(value: str) -> dict:
    value = (value or "").strip()
    if len(value) < 20 or any(c.isspace() for c in value) or "=" in value:
        raise ValueError("that does not look like a GitHub token (ghp_..., github_pat_..., 20+ characters)")
    lm.set_env(TOKEN, value)
    return lm.key_status(TOKEN)


def delete_token() -> None:
    lm.unset_env(TOKEN)


def set_identity(name: str, email: str) -> dict:
    name, email = (name or "").strip(), (email or "").strip()
    if len(name) > 60 or any(c in name for c in "\r\n<>\"="):
        raise ValueError("name: up to 60 characters, no line breaks or < > \" =")
    if email and (len(email) > 100 or not EMAIL_RX.match(email)):
        raise ValueError("email: give an address like name@example.com, or leave it empty")
    for var, val in ((NAME, name), (EMAIL, email)):
        if val:
            lm.set_env(var, val)
        else:
            lm.unset_env(var)
    return status()


def parse_repo(repo: str) -> tuple[str, str] | None:
    m = REPO_RX.search((repo or "").strip())
    return (m.group(1), m.group(2)) if m else None


def test(repo: str = "") -> dict:
    """Who the token belongs to and, for a repo (owner/name or a GitHub URL), whether it can read and push it.
    Without a token: whether this machine's own git credentials can read the repo (git ls-remote)."""
    import httpx
    tok, lines, ok = _token(), [], True
    target = parse_repo(repo) if repo else None
    if repo and not target:
        return {"ok": False, "lines": ["give the repo as owner/name or a github.com URL"]}
    if tok:
        h = {"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"}
        try:
            r = httpx.get("https://api.github.com/user", headers=h, timeout=10)
        except httpx.HTTPError as e:
            return {"ok": False, "lines": [f"could not reach GitHub ({type(e).__name__})"]}
        if r.status_code != 200:
            return {"ok": False, "lines": [{401: "GitHub rejected the token (401: wrong or expired)"}.get(
                r.status_code, f"GitHub answered {r.status_code}")]}
        lines.append(f"token belongs to {r.json().get('login', '?')}")
        if target:
            try:
                rr = httpx.get(f"https://api.github.com/repos/{target[0]}/{target[1]}", headers=h, timeout=10)
            except httpx.HTTPError as e:
                return {"ok": False, "lines": lines + [f"could not reach GitHub ({type(e).__name__})"]}
            if rr.status_code == 200:
                perms = rr.json().get("permissions") or {}
                can_push = bool(perms.get("push") or perms.get("admin"))
                lines.append(f"{target[0]}/{target[1]}: read yes, push {'yes' if can_push else 'NO'}")
                ok = can_push
            else:
                ok = False
                lines.append(f"{target[0]}/{target[1]}: " + ("not found, or the token has no access to it (404)"
                                                            if rr.status_code == 404 else f"GitHub answered {rr.status_code}"))
    elif target:
        lines.append("no token: checking with this machine's own git credentials (read only)")
    else:
        return {"ok": False, "lines": ["no token set; add one, or give a repo to test this machine's own git login"]}
    if target:
        from tools.git import auth_args
        url = f"https://github.com/{target[0]}/{target[1]}.git"
        try:
            p = subprocess.run(["git", *auth_args(), "ls-remote", "--heads", url], capture_output=True, text=True,
                               timeout=30, env={**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"})
            read = p.returncode == 0
        except (OSError, subprocess.SubprocessError):
            read = False
        lines.append("git can read it" if read else "git could not read it (no access, or a login would be needed)")
        ok = ok and read
    return {"ok": ok, "lines": lines}

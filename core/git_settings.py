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
import shutil
import subprocess
import threading
import time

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


# ---------------------------------------------------------------- the machine's own GitHub login (no token needed)
ACCOUNT_RX = re.compile(r"Logged in to github\.com (?:account|as) ([A-Za-z0-9-]+)")
CODE_RX = re.compile(r"\b([A-Z0-9]{4}-[A-Z0-9]{4})\b")
DEVICE_URL = "https://github.com/login/device"
_login: dict = {}                          # the one browser sign-in in progress: proc, code, url, started, output
_lock = threading.Lock()


def _quiet_env() -> dict:
    return {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "GH_PROMPT_DISABLED": "1"}


def gh_accounts() -> dict:
    """GitHub CLI: installed? which accounts are signed in, which one is active. Never reads a token."""
    if not shutil.which("gh"):
        return {"installed": False, "accounts": [], "active": ""}
    try:
        p = subprocess.run(["gh", "auth", "status", "--hostname", "github.com"], capture_output=True, text=True,
                           timeout=20, env=_quiet_env())
        out = (p.stdout or "") + (p.stderr or "")
    except (OSError, subprocess.SubprocessError):
        return {"installed": True, "accounts": [], "active": ""}
    accounts, active = [], ""
    found = list(ACCOUNT_RX.finditer(out))
    for i, m in enumerate(found):                # each account's lines run up to the next "Logged in"
        block = out[m.end():found[i + 1].start() if i + 1 < len(found) else len(out)]
        is_active = "Active account: true" in block or "Active account" not in block
        accounts.append({"name": m.group(1), "active": is_active})
        active = active or (m.group(1) if is_active else "")
    return {"installed": True, "accounts": accounts, "active": active}


def git_helper() -> str:
    """What git uses for github.com passwords on this machine: 'Git Credential Manager', 'GitHub CLI', ... or ''."""
    try:
        p = subprocess.run(["git", "config", "--get-all", "credential.helper"], capture_output=True, text=True, timeout=10)
        helpers = [h.strip() for h in p.stdout.splitlines() if h.strip()]
        p2 = subprocess.run(["git", "config", "--get-all", "credential.https://github.com.helper"], capture_output=True,
                            text=True, timeout=10)
        helpers = [h.strip() for h in p2.stdout.splitlines() if h.strip()] + helpers
    except (OSError, subprocess.SubprocessError):
        return ""
    for h in helpers:
        if "gh" in h and "auth" in h:
            return "GitHub CLI"
        if "manager" in h:
            return "Git Credential Manager"
    return helpers[0] if helpers else ""


def _read_login(proc) -> None:
    for line in proc.stdout:
        with _lock:
            _login["output"] = (_login.get("output", "") + line)[-2000:]
            m = CODE_RX.search(line)
            if m and not _login.get("code"):
                _login["code"] = m.group(1)
            if "https://" in line and "/login/device" in line:
                _login["url"] = DEVICE_URL


def start_login() -> dict:
    """Sign the GitHub CLI in through the browser (`gh auth login --web`): returns the one-time code to enter at
    github.com/login/device. Nothing is stored by the factory; gh keeps the login in the system keyring."""
    if not shutil.which("gh"):
        raise ValueError("the GitHub CLI (gh) is not installed: https://cli.github.com, or use a token below")
    with _lock:
        proc = _login.get("proc")
        if proc and proc.poll() is None and time.time() - _login.get("started", 0) < 900:
            return {"code": _login.get("code", ""), "url": _login.get("url", DEVICE_URL), "running": True}
    proc = subprocess.Popen(["gh", "auth", "login", "--web", "--hostname", "github.com", "--git-protocol", "https",
                             "--skip-ssh-key"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, env={**os.environ, "GH_BROWSER": "none"})
    with _lock:
        _login.clear()
        _login.update(proc=proc, started=time.time(), output="", code="", url=DEVICE_URL)
    threading.Thread(target=_read_login, args=(proc,), daemon=True).start()
    for _ in range(100):                       # the code comes within a second or two
        with _lock:
            if _login.get("code") or proc.poll() is not None:
                break
        time.sleep(0.1)
    with _lock:
        if not _login.get("code"):
            out = _login.get("output", "").strip()[-300:]
            proc.kill()
            raise ValueError("the GitHub CLI did not give a sign-in code" + (f": {out}" if out else ""))
        return {"code": _login["code"], "url": _login["url"], "running": True}


def login_state() -> dict:
    with _lock:
        proc = _login.get("proc")
        if not proc:
            return {"running": False, "done": False}
        rc = proc.poll()
        if rc is None and time.time() - _login["started"] > 900:      # GitHub's device codes last 15 minutes
            proc.kill()
            rc = -1
        return {"running": rc is None, "done": rc == 0, "failed": rc not in (None, 0),
                "code": _login.get("code", ""), "url": _login.get("url", DEVICE_URL)}


def cancel_login() -> None:
    with _lock:
        proc = _login.get("proc")
        if proc and proc.poll() is None:
            proc.kill()
        _login.clear()


def use_gh_for_git() -> str:
    """`gh auth setup-git`: git then uses the GitHub CLI's login for github.com (instead of asking or of another
    helper). Changes this machine's global git config, so only on an explicit click."""
    p = subprocess.run(["gh", "auth", "setup-git", "--hostname", "github.com"], capture_output=True, text=True,
                       timeout=30, env=_quiet_env())
    if p.returncode != 0:
        raise ValueError(((p.stderr or p.stdout or "gh auth setup-git failed").strip())[:300])
    return git_helper()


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
        "gh": gh_accounts(),
        "git_helper": git_helper(),
        "login": login_state(),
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
        gh = gh_accounts()
        if gh["active"]:
            lines.append(f"no token: using the GitHub CLI login ({gh['active']})")
            try:
                p = subprocess.run(["gh", "api", f"repos/{target[0]}/{target[1]}", "--jq", ".permissions.push"],
                                   capture_output=True, text=True, timeout=30, env=_quiet_env())
                if p.returncode == 0:
                    can_push = p.stdout.strip() == "true"
                    lines.append(f"{target[0]}/{target[1]}: read yes, push {'yes' if can_push else 'NO'}")
                    ok = can_push
                else:
                    ok = False
                    lines.append(f"{target[0]}/{target[1]}: not found, or {gh['active']} has no access to it")
            except (OSError, subprocess.SubprocessError):
                lines.append("the GitHub CLI did not answer")
        else:
            lines.append("no token and no GitHub CLI login: checking with this machine's own git credentials (read only)")
    else:
        gh = gh_accounts()
        if gh["active"]:
            return {"ok": True, "lines": [f"signed in with the GitHub CLI as {gh['active']}; give a repo to check it"]}
        return {"ok": False, "lines": ["no token and no GitHub CLI login; sign in, or give a repo to test git's own login"]}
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

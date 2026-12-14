"""Runtime check without Docker: start the generated app from its own environment and wait for /health.

Used by the Integration phase when Docker is not available, so the "the app really runs" proof still works.
The app keeps running after the check; its process id is written to runs/<id>/app_<role>.pid and the previous one
is stopped on the next start of the same part. The Integration phase stops it right after the check; the
dashboard's "Run app" (POST /api/app/start) starts it again and leaves it running until "Stop app".
"""
from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import time
from pathlib import Path

from core.settings import project_env

import httpx

from tools.docker import Health, free_port
from tools.runner import ensure_venv


API_ENV = ("VITE_API_URL", "REACT_APP_API_URL", "NEXT_PUBLIC_API_URL", "NG_APP_API_URL", "API_URL")


def _port_free(port: int) -> bool:
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def start_and_check(part_dir: Path, profile: dict, pid_file: Path, wait_s: int | None = None,
                    api_url: str | None = None) -> Health:
    """api_url: the backend's address, handed to a frontend through the usual env names (VITE_API_URL, ...),
    so the started UI talks to the started API instead of a default port."""
    wait_s = wait_s or int(profile.get("start_seconds", 45))
    cmd = profile.get("run_local")
    if not cmd:
        return Health(False, reason="no run_local command in profile")
    stop(pid_file)
    # the app's usual port when it is free (apps and dev proxies often hard-code it), else any free port; if the
    # app ignores PORT and listens on its usual port anyway, that one is checked too (independent review 11 Dec)
    usual = int(profile.get("port") or 0)
    port = usual if usual and _port_free(usual) else free_port()
    candidates = [port] + ([usual] if usual and usual != port and _port_free(usual) else [])
    py = ensure_venv(part_dir) if profile.get("venv") else None
    cmd = cmd.replace("{python}", f'"{py}"' if py else "python").replace("{port}", str(port))
    (part_dir / ".factory").mkdir(exist_ok=True)
    log = open(part_dir / ".factory" / "app.log", "w", encoding="utf-8")  # noqa: SIM115 - the app keeps it
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    p = subprocess.Popen(cmd, cwd=part_dir, shell=True, stdout=log, stderr=subprocess.STDOUT,
                         creationflags=flags, start_new_session=(os.name != "nt"),
                         env=project_env({"DATABASE_PATH": str(part_dir / "app.db"), "PORT": str(port),
                                          "BROWSER": "none", **{k: str(v) for k, v in (profile.get("env") or {}).items()},
                                          **({k: api_url for k in API_ENV} if api_url else {})}))
    pid_file.write_text(str(p.pid), encoding="utf-8")
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        for said in _ports_said(part_dir / ".factory" / "app.log"):
            if said not in candidates:              # the app chose its own port (API_PORT=4000, rerun 041f, 14 Dec)
                candidates.append(said)
        if p.poll() is not None:
            return Health(False, reason=f"the app exited with code {p.returncode}",
                          logs=_tail(part_dir / ".factory" / "app.log"))
        for cand in candidates:
            url = f"http://localhost:{cand}"
            try:
                code = httpx.get(url + profile.get("health", "/health"), timeout=2).status_code
                # detected apps may have no health endpoint: any answer below 500 proves the app is up
                if code == 200 or (profile.get("health_any") and code < 500):
                    pid_file.with_suffix(".json").write_text(json.dumps({"url": url, "docs": profile.get("docs"),
                                                                         "health": profile.get("health")}),
                                                             encoding="utf-8")
                    return Health(True, url=url, image="(local, no Docker)")
            except httpx.HTTPError:
                pass
        time.sleep(1)
    stop(pid_file)
    return Health(False, reason=f"no 200 from {profile.get('health')} within {wait_s}s",
                  logs=_tail(part_dir / ".factory" / "app.log"))


LISTEN_RX = re.compile(r"(?:listening|running|started|ready|serving|available|local:)[^\n]{0,40}?"
                       r"https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1?\])"
                       r":(\d{2,5})", re.I)


def _ports_said(log: Path) -> list[int]:
    """Ports the app says it listens on ("Server listening at http://127.0.0.1:4000"): an app that ignores PORT."""
    try:
        text = log.read_text(encoding="utf-8", errors="replace")[-6000:]
    except OSError:
        return []
    return list(dict.fromkeys(int(m.group(1)) for m in LISTEN_RX.finditer(text)))


def stop(pid_file: Path) -> None:
    try:
        pid = int(pid_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=20)
        else:
            os.killpg(pid, signal.SIGTERM)
            for _ in range(50):                     # wait until it is really gone (graceful shutdown takes a moment)
                try:
                    os.killpg(pid, 0)
                except OSError:
                    break
                time.sleep(0.1)
            else:
                os.killpg(pid, signal.SIGKILL)      # still there after 5 s: force it
    except (OSError, subprocess.SubprocessError):
        pass
    pid_file.unlink(missing_ok=True)
    pid_file.with_suffix(".json").unlink(missing_ok=True)


def _tail(p: Path, n: int = 2000) -> str:
    try:
        return p.read_text(encoding="utf-8", errors="replace")[-n:]
    except OSError:
        return ""

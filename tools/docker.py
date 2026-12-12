"""Docker checks for a generated app: build the image, start it, wait for /health, collect logs, stop it.

Works with Docker Desktop and with Rancher Desktop (dockerd engine): both give the `docker` command.
If Docker is not installed or not running, `available()` is False and the Integration phase reports
the runtime check as skipped instead of failing the whole run.
"""
from __future__ import annotations

import shutil
import socket
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import httpx


@dataclass
class Health:
    ok: bool
    url: str | None = None
    image: str | None = None
    logs: str = ""
    reason: str = ""


def _docker(*args: str, timeout: int = 600) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout)


def available() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        return _docker("info", "--format", "{{.ServerVersion}}", timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def build(part_dir: Path, tag: str) -> tuple[bool, str]:
    p = _docker("build", "-t", tag, str(part_dir), timeout=900)
    return p.returncode == 0, (p.stdout + p.stderr)[-4000:]


def run_and_check(tag: str, container_port: int, health_path: str, keep: bool = True,
                  wait_s: int = 60) -> Health:
    host_port = free_port()
    name = tag.replace(":", "-").replace("/", "-")
    _docker("rm", "-f", name, timeout=30)
    p = _docker("run", "-d", "--name", name, "-p", f"{host_port}:{container_port}", tag, timeout=60)
    if p.returncode != 0:
        return Health(False, image=tag, reason=p.stderr[-1000:])
    url = f"http://localhost:{host_port}"
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        try:
            if httpx.get(url + health_path, timeout=3).status_code == 200:
                logs = _docker("logs", "--tail", "50", name, timeout=30)
                if not keep:
                    _docker("rm", "-f", name, timeout=30)
                return Health(True, url=url, image=tag, logs=(logs.stdout + logs.stderr)[-2000:])
        except httpx.HTTPError:
            pass
        time.sleep(2)
    logs = _docker("logs", "--tail", "80", name, timeout=30)
    _docker("rm", "-f", name, timeout=30)
    return Health(False, image=tag, logs=(logs.stdout + logs.stderr)[-3000:],
                  reason=f"no 200 from {health_path} within {wait_s}s")


def stop(tag: str) -> None:
    _docker("rm", "-f", tag.replace(":", "-").replace("/", "-"), timeout=30)

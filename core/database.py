"""The app's database, for an existing repo that runs one in Docker Compose (e.g. PostgreSQL 17).

API tests need the database, so before the baseline: start it, wait until it answers, create missing .env files from
their .env.example, then run the repo's own setup scripts (migrate, seed). Before the final check the database is
reset the same way, as a fresh clone would be ("install -> reset the database -> test -> build").

Everything uses the repo's own commands; nothing here is model-generated. Every step is logged and never raises:
a repo without a database (or a machine without Docker) simply skips it.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from core.settings import project_env

COMPOSE = ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml")
# script names, in the order a repo usually expects them; the first group found wins
SETUP = [("db:setup",), ("db:reset",), ("db:migrate", "db:seed"), ("migrate", "seed"), ("db:push", "db:seed")]
RESET = [("db:reset",), ("db:setup",), ("db:migrate", "db:seed"), ("migrate", "seed"), ("db:push", "db:seed")]


def _run(cmd: str, cwd: Path, timeout: int = 300) -> tuple[bool, str]:
    try:
        p = subprocess.run(cmd, cwd=cwd, shell=True, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, env=project_env({"CI": "1", "NO_COLOR": "1"}))
        return p.returncode == 0, ((p.stdout or "") + (p.stderr or ""))[-1500:]
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)[-500:]


def compose_file(ws: Path) -> Path | None:
    return next((Path(ws) / f for f in COMPOSE if (Path(ws) / f).exists()), None)


def _db_service(compose: Path) -> str | None:
    """The compose service that runs postgres (or mysql/mariadb)."""
    try:
        import yaml
        services = (yaml.safe_load(compose.read_text(encoding="utf-8")) or {}).get("services") or {}
    except Exception:                                    # noqa: BLE001
        return None
    for name, svc in services.items():
        if re.search(r"postgres|mysql|mariadb", str((svc or {}).get("image", "")), re.I):
            return name
    return None


def _pm(d: Path) -> str:
    if (d / "pnpm-lock.yaml").exists() or (d / "pnpm-workspace.yaml").exists():
        return "pnpm" if shutil.which("pnpm") else "npx -y pnpm"
    if (d / "yarn.lock").exists():
        return "yarn" if shutil.which("yarn") else "npx -y yarn"
    return "npm"


def _scripts(d: Path) -> dict:
    try:
        return json.loads((d / "package.json").read_text(encoding="utf-8")).get("scripts") or {}
    except (OSError, ValueError):
        return {}


def env_files(ws: Path, dirs: list[str]) -> list[str]:
    """Create .env from .env.example where it is missing (the repo's documented local settings)."""
    made = []
    for d in ["."] + list(dirs):
        p = Path(ws) / d
        if (p / ".env.example").exists() and not (p / ".env").exists():
            shutil.copyfile(p / ".env.example", p / ".env")
            made.append((Path(d) / ".env").as_posix())
    return made


RUN_PROJECT = re.compile(r"^r-\d{8}-\d{6}-[0-9a-f]{4}$")     # compose projects of factory runs (workspace names)


def host_ports(compose: Path, svc: str) -> list[int]:
    """The host ports the database service publishes ("5432:5432", "${DB_PORT:-5432}:5432", long syntax)."""
    try:
        import yaml
        ports = ((yaml.safe_load(compose.read_text(encoding="utf-8")) or {}).get("services") or {}).get(svc, {}) \
            .get("ports") or []
    except Exception:                                    # noqa: BLE001
        return []
    out = []
    for p in ports:
        if isinstance(p, dict) and p.get("published"):
            raw = str(p["published"])
        else:
            bits = re.sub(r"\$\{[^}:]*:-?([^}]*)\}", r"\1", str(p)).split(":")
            raw = bits[-2] if len(bits) >= 2 else ""
        if raw.split("/")[0].isdigit():
            out.append(int(raw.split("/")[0]))
    return out


def free_port_from_old_runs(ws: Path, compose: Path, svc: str, emit) -> None:
    """A database container of an EARLIER factory run still holding the port (rerun 041f, 14 Dec: fc61's container,
    up for 42 hours, held 5432 and the run's database never started). Such a container is stopped with
    `docker compose down` (its data volume is kept); anything else on the port is only named, never touched."""
    for port in host_ports(compose, svc):
        try:                                             # an argument list: no shell quoting of the template
            p = subprocess.run(["docker", "ps", "--filter", f"publish={port}", "--format",
                                '{{.Names}}|{{.Label "com.docker.compose.project"}}'],
                               capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            continue
        if p.returncode != 0:
            continue
        out = p.stdout
        for line in out.splitlines():
            name, _, project = line.strip().partition("|")
            if not name or project == Path(ws).name:
                continue
            if RUN_PROJECT.match(project):
                down, why = _run(f"docker compose -p {project} down", ws, 180)
                # it may be this run's own working database (the final check's clean clone needs the port)
                emit("notice", phase="scaffold", what=f"database: port {port} was held by {name} (factory run "
                     f"{project}); " + ("stopped it (docker compose down, its data kept)" if down
                                        else f"could not stop it: {why[-200:]}"))
            else:
                emit("error", phase="scaffold", error=f"database: port {port} is used by the container {name} (not a "
                     "factory run); stop it, or the database cannot start")


def start(ws: Path, emit) -> bool:
    """docker compose up -d, then wait (up to 90 s) until the database answers. True when it is up."""
    compose = compose_file(ws)
    if not compose:
        return False
    svc = _db_service(compose)
    if not svc:
        return False
    free_port_from_old_runs(ws, compose, svc, emit)
    ok, out = _run(f'docker compose -f "{compose.name}" up -d', ws, 600)
    if not ok:
        emit("error", phase="scaffold", error=f"database: docker compose up failed (is Docker running?): {out[-400:]}")
        return False
    probe = (f'docker compose -f "{compose.name}" exec -T {svc} pg_isready'
             if "postgres" in compose.read_text(encoding="utf-8").lower()
             else f'docker compose -f "{compose.name}" exec -T {svc} mysqladmin ping')
    for _ in range(45):
        if _run(probe, ws, 20)[0]:
            emit("notice", phase="scaffold", what=f"database: {svc} is up (docker compose)")
            return True
        time.sleep(2)
    emit("error", phase="scaffold", error=f"database: {svc} did not become ready within 90 s")
    return False


def run_scripts(ws: Path, dirs: list[str], groups: list[tuple], emit, what: str) -> bool:
    """Run the first matching group of package.json scripts (root first, then each part). True if any ran OK."""
    ran_any, all_ok = False, True
    for d in ["."] + [x for x in dirs if x != "."]:
        p = Path(ws) / d
        scripts = _scripts(p)
        group = next((g for g in groups if all(s in scripts for s in g)), None)
        if not group:
            continue
        pm = _pm(Path(ws)) if d == "." else _pm(Path(ws)) if (Path(ws) / "pnpm-workspace.yaml").exists() else _pm(p)
        for s in group:
            ok, out = _run(f"{pm} run {s}", p, 600)
            ran_any = True
            all_ok = all_ok and ok
            emit("notice" if ok else "error", phase="scaffold",
                 **({"what": f"database {what}: `{s}` in {d} OK"} if ok else
                    {"error": f"database {what}: `{s}` in {d} failed: {out[-400:]}"}))
        if d == ".":
            break                                        # the root script covers the workspace
    return ran_any and all_ok


def prepare(ws: Path, dirs: list[str], emit) -> dict:
    """Before the baseline: .env files, database up, migrate + seed. Returns facts for the log."""
    made = env_files(ws, dirs)
    up = start(ws, emit)
    seeded = run_scripts(ws, dirs, SETUP, emit, "setup") if up else False
    return {"env_files": made, "database": up, "seeded": seeded}


def stop(ws: Path, emit) -> bool:
    """docker compose down (the data volume is kept): frees the database port for the next run (12 Dec: 5432 stayed
    taken between runs). True when it stopped or there was nothing to stop."""
    compose = compose_file(ws)
    if not compose:
        return True
    ok, out = _run(f'docker compose -f "{compose.name}" down', ws, 180)
    emit("notice", what="database: stopped (docker compose down)" if ok else
         f"database: could not stop it: {out[-300:]}")
    return ok


def reset(ws: Path, dirs: list[str], emit) -> bool:
    """Before the final check: reset the database with the repo's own scripts (as from a fresh clone)."""
    if not compose_file(ws):
        return False
    start(ws, emit)
    return run_scripts(ws, dirs, RESET, emit, "reset")

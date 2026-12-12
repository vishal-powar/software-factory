"""Database step: .env from .env.example, compose service detection, scripts picked in order (no Docker needed)."""
import json

from core import database


def test_env_files_and_service(tmp_path):
    (tmp_path / "apps" / "api").mkdir(parents=True)
    (tmp_path / "apps" / "api" / ".env.example").write_text("DATABASE_URL=postgres://x\n")
    (tmp_path / ".env.example").write_text("A=1\n")
    (tmp_path / ".env").write_text("A=2\n")                       # an existing .env is never overwritten
    made = database.env_files(tmp_path, ["apps/api"])
    assert made == ["apps/api/.env"] and (tmp_path / ".env").read_text() == "A=2\n"
    (tmp_path / "docker-compose.yml").write_text("services:\n  db:\n    image: postgres:17-alpine\n  web: {image: nginx}\n")
    assert database._db_service(database.compose_file(tmp_path)) == "db"


def test_setup_scripts_root_first(tmp_path, monkeypatch):
    (tmp_path / "pnpm-workspace.yaml").write_text("packages: ['apps/*']\n")
    (tmp_path / "package.json").write_text(json.dumps({"scripts": {"db:migrate": "x", "db:seed": "y"}}))
    calls = []
    monkeypatch.setattr(database, "_run", lambda cmd, cwd, timeout=300: (calls.append(cmd) or (True, "")))
    events = []
    ok = database.run_scripts(tmp_path, ["apps/api"], database.SETUP, lambda *a, **k: events.append(k), "setup")
    assert ok and [c.split()[-1] for c in calls] == ["db:migrate", "db:seed"]
    assert all("pnpm" in c for c in calls)

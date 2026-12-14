import subprocess

import pytest

from core import git_settings as gs
from core.settings import config


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_LOCAL_CONFIG", str(tmp_path / "local.yaml"))
    monkeypatch.setenv("FACTORY_ENV_FILE", str(tmp_path / ".env"))
    (tmp_path / ".env").write_text("# my keys\nGROQ_API_KEY=keepme\n")
    for v in ("GITHUB_TOKEN", "GH_TOKEN", "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL"):
        monkeypatch.delenv(v, raising=False)
    config.cache_clear()
    yield tmp_path
    config.cache_clear()


def test_token_goes_to_env_and_never_comes_back(local):
    assert gs.status()["token"]["set"] is False
    with pytest.raises(ValueError):
        gs.set_token("short")
    assert gs.set_token("github_pat_SECRET0123456789wxyz") == {"env": "GITHUB_TOKEN", "set": True, "last4": "wxyz"}
    text = (local / ".env").read_text()
    assert "GITHUB_TOKEN=github_pat_SECRET0123456789wxyz" in text and "GROQ_API_KEY=keepme" in text
    assert "SECRET" not in str(gs.status())
    gs.delete_token()
    assert "GITHUB_TOKEN" not in (local / ".env").read_text() and not gs.status()["token"]["set"]


def test_commit_identity_is_checked_and_empty_means_default(local):
    with pytest.raises(ValueError):
        gs.set_identity("Bot", "not-an-email")
    with pytest.raises(ValueError):
        gs.set_identity("Bot\nX", "")
    st = gs.set_identity("Factory Bot", "bot@users.noreply.github.com")
    assert st["name"] == "Factory Bot" and "GIT_AUTHOR_EMAIL=bot@users.noreply.github.com" in (local / ".env").read_text()
    from tools.git import identity
    assert identity() == ("Factory Bot", "bot@users.noreply.github.com")      # what the next commit uses
    gs.set_identity("", "")
    assert "GIT_AUTHOR_NAME" not in (local / ".env").read_text() and identity()[0] == "Software Factory"


def test_repo_names_are_understood():
    assert gs.parse_repo("owner/app") == ("owner", "app")
    assert gs.parse_repo("https://github.com/owner/app.git") == ("owner", "app")
    assert gs.parse_repo("git@github.com:owner/app.git") == ("owner", "app")
    assert gs.parse_repo("nonsense") is None


def test_access_test_reports_login_read_and_push(local, monkeypatch):
    import httpx

    class R:
        def __init__(self, code, data):
            self.status_code, self._d = code, data

        def json(self):
            return self._d

    seen = []

    def fake_get(url, headers=None, timeout=None):
        seen.append(headers.get("Authorization"))
        if url.endswith("/user"):
            return R(200, {"login": "someone"})
        return R(200, {"permissions": {"pull": True, "push": False}}) if "readonly" in url else R(200, {"permissions": {"push": True}})
    monkeypatch.setattr(httpx, "get", fake_get)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""))
    gs.set_token("github_pat_SECRET0123456789wxyz")
    good = gs.test("owner/app")
    assert good["ok"] and "token belongs to someone" in good["lines"] and "owner/app: read yes, push yes" in good["lines"]
    ro = gs.test("https://github.com/owner/readonly")
    assert not ro["ok"] and any("push NO" in line for line in ro["lines"])
    assert all(h == "Bearer github_pat_SECRET0123456789wxyz" for h in seen)
    assert "SECRET" not in str(good) + str(ro)
    gs.delete_token()
    nt = gs.test("owner/app")                      # no token: this machine's own git login, read only
    assert nt["ok"] and any("own git credentials" in line for line in nt["lines"])
    assert not gs.test("")["ok"] and not gs.test("??")["ok"]


def test_git_endpoints_are_local_only_and_never_return_the_token(local):
    from fastapi.testclient import TestClient

    from control.api import app
    c = TestClient(app)
    assert c.post("/api/git/token", json={"value": "github_pat_SECRET0123456789wxyz"}).json()["last4"] == "wxyz"
    assert "SECRET" not in c.get("/api/git").text
    assert c.put("/api/git/identity", json={"name": "Bot", "email": "bad"}).status_code == 422
    assert c.delete("/api/git/token").json() == {"ok": True}
    far = TestClient(app, client=("10.1.2.3", 5555))
    assert far.get("/api/git").status_code == 403 and far.post("/api/git/test", json={}).status_code == 403


def test_run_app_starts_the_database_and_stop_stops_it(tmp_path, monkeypatch):
    from control import dashboard_api as d
    from core import database
    from tools import localrun
    runs = tmp_path / "runs"
    a, b = runs / "r-a", runs / "r-b"
    a.mkdir(parents=True)
    b.mkdir()
    ws = tmp_path / "ws"
    ws.mkdir()
    calls = []
    monkeypatch.setattr(d, "_all_runs", lambda: [a, b])
    monkeypatch.setattr(d, "_pick", lambda run: a if run in (None, "r-a") else b)
    monkeypatch.setattr(d, "_alive", lambda rd: False)
    monkeypatch.setattr(d, "_run_db", lambda rd: ws)
    monkeypatch.setattr(d, "_app_parts", lambda rd: [])
    monkeypatch.setattr(database, "start", lambda w, emit: calls.append(("up", w)) or True)
    monkeypatch.setattr(database, "stop", lambda w, emit: calls.append(("down", w)) or True)
    monkeypatch.setattr(localrun, "stop", lambda pid: calls.append(("kill", pid.name)) or pid.unlink())
    r = d.api_app_start("r-b")
    assert r["database"]["ok"] and calls == [("up", ws)] and (b / "app_db").exists()
    (b / "app_backend.pid").write_text("123")
    d.api_app_start("r-a")                          # another run's app: the first one is stopped (shared ports)
    assert ("kill", "app_backend.pid") in calls and calls.count(("down", ws)) == 1 and not (b / "app_db").exists()
    out = d.api_app_stop("r-a")
    assert out["notes"] == ["database stopped (docker compose down)"] and not (a / "app_db").exists()


def test_runs_do_not_push_unless_chosen():
    import re

    from control.dashboard_api import api_config
    from core.settings import ROOT
    config.cache_clear()
    assert api_config()["push_default"] is False
    html = (ROOT / "ui" / "themes" / "default" / "index.html").read_text(encoding="utf-8")
    first = re.search(r'<select id="optPush">\s*<option value="([^"]*)"', html)
    assert first and first.group(1) == ""            # the first option (the one shown) is No


GH_STATUS = """github.com
  ✓ Logged in to github.com account first-user (keyring)
  - Active account: true
  - Git operations protocol: https
  - Token: gho_************************************

  ✓ Logged in to github.com account second-user (keyring)
  - Active account: false
"""


def _fake_run(stdout_by_cmd):
    def run(cmd, *a, **k):
        key = " ".join(cmd[:3])
        return subprocess.CompletedProcess(cmd, 0, stdout_by_cmd.get(key, ""), "")
    return run


def test_the_machines_github_login_is_shown_without_a_token(local, monkeypatch):
    monkeypatch.setattr(gs.shutil, "which", lambda name: "gh")
    monkeypatch.setattr(subprocess, "run", _fake_run({"gh auth status": GH_STATUS, "git config --get-all": "manager\n"}))
    st = gs.status()
    assert st["gh"] == {"installed": True, "active": "first-user",
                        "accounts": [{"name": "first-user", "active": True}, {"name": "second-user", "active": False}]}
    assert st["git_helper"] == "Git Credential Manager" and "gho_" not in str(st)
    monkeypatch.setattr(gs.shutil, "which", lambda name: None)
    assert gs.gh_accounts() == {"installed": False, "accounts": [], "active": ""}


def test_access_test_uses_the_github_cli_login_when_there_is_no_token(local, monkeypatch):
    monkeypatch.setattr(gs.shutil, "which", lambda name: "gh")
    monkeypatch.setattr(subprocess, "run", _fake_run({"gh auth status": GH_STATUS, "gh api repos/owner/app": "true\n"}))
    r = gs.test("owner/app")
    assert r["ok"] and "no token: using the GitHub CLI login (first-user)" in r["lines"]
    assert "owner/app: read yes, push yes" in r["lines"]


def test_browser_sign_in_gives_the_one_time_code(local, monkeypatch):
    import io

    class FakeProc:
        def __init__(self, *a, **k):
            self.args, self.rc = a[0], None
            self.stdout = io.StringIO("! One-time code (AB12-CD34) copied to clipboard\n"
                                      "Open this URL to continue in your web browser: https://github.com/login/device\n")

        def poll(self):
            return self.rc

        def kill(self):
            self.rc = -9
    monkeypatch.setattr(gs.shutil, "which", lambda name: "gh")
    monkeypatch.setattr(subprocess, "Popen", FakeProc)
    r = gs.start_login()
    assert r == {"code": "AB12-CD34", "url": "https://github.com/login/device", "running": True}
    proc = gs._login["proc"]
    assert proc.args[:4] == ["gh", "auth", "login", "--web"]
    assert gs.start_login()["code"] == "AB12-CD34"                 # a second click shows the same code
    proc.rc = 0                                                    # approved on GitHub: gh exits 0
    assert gs.login_state()["done"] is True
    gs.cancel_login()
    assert gs.login_state() == {"running": False, "done": False}
    monkeypatch.setattr(gs.shutil, "which", lambda name: None)
    with pytest.raises(ValueError):
        gs.start_login()

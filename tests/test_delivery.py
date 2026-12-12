"""Delivery to main: clone on the target branch, push after each task, rebase and retry when rejected."""
import subprocess
from pathlib import Path

from core import repo
from tools import git


def _sh(cwd, *cmd):
    subprocess.run(cmd, cwd=cwd, check=True, capture_output=True)


def _origin(tmp_path: Path) -> Path:
    seed = tmp_path / "seed"
    seed.mkdir()
    _sh(seed, "git", "init", "-q", "-b", "main")
    (seed / "app.txt").write_text("v1\n")
    _sh(seed, "git", "-c", "user.name=x", "-c", "user.email=x@x", "add", "-A")
    _sh(seed, "git", "-c", "user.name=x", "-c", "user.email=x@x", "commit", "-qm", "init")
    bare = tmp_path / "origin.git"
    _sh(tmp_path, "git", "clone", "-q", "--bare", str(seed), str(bare))
    return bare


def test_works_on_main_and_pushes_with_retry(tmp_path):
    bare = _origin(tmp_path)
    ws = tmp_path / "ws"
    facts = repo.prepare(str(bare), ws, "r-1", target_branch="main")
    assert facts["branch"] == "main"
    assert git._git(ws, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    (ws / "feature.txt").write_text("factory work\n")
    git.commit(ws, "feat: task 1")
    # someone else pushes to main meanwhile (e.g. another commit): our push is rejected first, then rebased
    other = tmp_path / "other"
    _sh(tmp_path, "git", "clone", "-q", str(bare), str(other))
    (other / "other.txt").write_text("x\n")
    _sh(other, "git", "-c", "user.name=y", "-c", "user.email=y@y", "add", "-A")
    _sh(other, "git", "-c", "user.name=y", "-c", "user.email=y@y", "commit", "-qm", "other")
    _sh(other, "git", "push", "-q", "origin", "main")
    ok, err = git.push_to(ws, "main")
    assert ok, err
    log = subprocess.run(["git", "log", "--format=%an|%s", "main"], cwd=bare, capture_output=True, text=True).stdout
    assert "Software Factory|feat: task 1" in log and "other" in log


def test_default_is_a_factory_branch(tmp_path):
    bare = _origin(tmp_path)
    facts = repo.prepare(str(bare), tmp_path / "ws", "r-2")
    assert facts["branch"] == "factory/r-2"


def test_token_goes_in_a_header_not_the_url(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "ghp_example123")
    from core.settings import env
    if hasattr(env, "cache_clear"):
        env.cache_clear()
    args = git.auth_args()
    assert args[0] == "-c" and args[1].startswith("http.https://github.com/.extraheader=AUTHORIZATION: basic ")
    assert "ghp_example123" not in args[1]

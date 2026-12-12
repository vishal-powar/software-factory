"""Fixes from the final run (fc61, 12 Dec)."""
import subprocess

from core.build_loop import _expected_missing, _test_helpers
from tools import git


def test_import_of_a_file_this_task_creates_is_expected():
    out = 'Error: Failed to resolve import "./AutoPlanTab" from "src/pages/voyages/AutoPlanTab.test.tsx".'
    assert _expected_missing(out, ["src/pages/voyages/AutoPlanTab.tsx"])
    assert not _expected_missing(out, ["src/pages/Other.tsx"])                       # some other file: broken
    assert not _expected_missing(out + "\nSyntaxError: Unexpected token", ["src/pages/voyages/AutoPlanTab.tsx"])


def test_test_helpers_go_to_the_test_writer(tmp_path):
    (tmp_path / "test").mkdir()
    (tmp_path / "test" / "helpers.ts").write_text("export const call = (url) => inject({ url: `/api${url}` });")
    (tmp_path / "test" / "orders.test.ts").write_text("it('x', () => {})")
    text = _test_helpers(tmp_path)
    assert "test/helpers.ts" in text and "/api" in text and "orders.test.ts" not in text


def _run(c, cwd):
    subprocess.run(c, cwd=cwd, check=True, capture_output=True)


def test_push_survives_a_conflict_in_the_trail_files(tmp_path):
    remote = tmp_path / "remote.git"
    _run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], tmp_path)
    a, b = tmp_path / "a", tmp_path / "b"
    _run(["git", "clone", "-q", str(remote), str(a)], tmp_path)
    (a / "FACTORY.md").write_text("start\n")
    git.commit(a, "init")
    _run(["git", "push", "-q", "origin", "HEAD:main"], a)
    _run(["git", "clone", "-q", str(remote), str(b)], tmp_path)
    (b / "FACTORY.md").write_text("from another run\n")
    git.commit(b, "trail b")
    _run(["git", "push", "-q", "origin", "HEAD:main"], b)
    (a / "FACTORY.md").write_text("this run\n")
    git.commit(a, "trail a")
    ok, why = git.push_to(a, "main")
    assert ok, why
    shown = subprocess.run(["git", "show", "origin/main:FACTORY.md"], cwd=a, capture_output=True, text=True).stdout
    assert shown == "this run\n"

"""Windows: tools (Aider, editors) write CRLF while git stores LF. Diffs must show only real changes, and commits
must store LF, or every old line counts as ours (lint gate, review) and whole files get rewritten."""
import subprocess

from core.review import added_lines
from tools import git


def _repo(tmp_path, text: bytes):
    (tmp_path / "a.js").write_bytes(text)
    for c in (["git", "init", "-q", "-b", "main"], ["git", "add", "-A"],
              ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "i"]):
        subprocess.run(c, cwd=tmp_path, check=True)


def test_crlf_rewrite_shows_only_the_new_line(tmp_path):
    _repo(tmp_path, b"var x = 1\nvar z = 3\n")
    (tmp_path / "a.js").write_bytes(b"var x = 1\r\nvar z = 3\r\nvar y = 2\r\n")      # as written on Windows
    lines = added_lines(git._git(tmp_path, "diff", "HEAD", "--unified=0", check=False))
    assert [(p, n) for p, n, _ in lines] == [("a.js", 3)]


def test_commit_stores_lf(tmp_path):
    _repo(tmp_path, b"var x = 1\n")
    (tmp_path / "a.js").write_bytes(b"var x = 1\r\nvar y = 2\r\n")
    git.commit(tmp_path, "add y")
    stored = subprocess.run(["git", "show", "HEAD:a.js"], cwd=tmp_path, capture_output=True).stdout
    assert stored == b"var x = 1\nvar y = 2\n"

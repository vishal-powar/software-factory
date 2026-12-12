"""Final scan before the repo goes public: names that must not appear, and who the commits say wrote them.

    python tools/handin_scan.py <company> <client>  # every name that must not appear, as separate terms

It runs `git grep -i` for every term over the tracked files (and file NAMES too), lists every author and
committer name/email in `git log --all`, and looks for things that look like tokens (npm registry tokens,
GitHub tokens, Bearer headers). Exit code 0 = clean, 1 = something to fix. Run it in the fresh hand-in repo.
"""
from __future__ import annotations

import re
import subprocess
import sys

TOKEN_PATTERNS = {
    "npm auth token": r"_authToken\s*=\s*[^\s$]{8,}",
    "GitHub token": r"\b(ghp|gho|ghu|ghs|ghr|github_pat)_[A-Za-z0-9_]{20,}",
    "Bearer token": r"Bearer\s+[A-Za-z0-9._\-]{20,}",
}


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout


def scan(terms: list[str]) -> list[str]:
    problems: list[str] = []
    for term in terms:
        hits = _git("grep", "-i", "-n", "-I", "--", term).splitlines()
        names = [f for f in _git("ls-files").splitlines() if term.lower() in f.lower()]
        problems += [f"'{term}' in {h[:200]}" for h in hits]
        problems += [f"'{term}' in file name {f}" for f in names]
        log_hits = _git("log", "--all", "-i", f"--grep={term}", "--format=%h %s").splitlines()
        problems += [f"'{term}' in commit message {h}" for h in log_hits]
    people = sorted(set(_git("log", "--all", "--format=%an <%ae>%n%cn <%ce>").splitlines()) - {""})
    print("Authors and committers in the history:")
    for p in people:
        print(f"  {p}")
        if any(t.lower() in p.lower() for t in terms):
            problems.append(f"author/committer {p}")
    for what, rx in TOKEN_PATTERNS.items():
        for h in _git("grep", "-n", "-I", "-P", rx).splitlines():
            if re.search(r"\$\{|<[^>]+>|\.\.\.|\*\*\*", h):        # placeholders like ${NPM_TOKEN}, <token>, ***
                continue
            problems.append(f"{what}? {h[:200]}")
    return problems


def main(argv: list[str]) -> int:
    terms = argv
    if not terms:
        print("usage: python tools/handin_scan.py <name> [<name> ...]   (the names that must not appear)")
        return 2
    problems = scan(terms)
    if problems:
        print(f"\n{len(problems)} thing(s) to fix before publishing:")
        for p in problems:
            print(f"  - {p}")
        return 1
    print(f"\nClean: no {', '.join(terms)} in files, file names, commit messages or authors; no tokens found.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

"""New stories from GitHub issues: poll the repo's open issues and send each new one into the change-request path.

    issues.start(run_dir, repo)          # repo: "owner/name", https://github.com/owner/name(.git) or git@github.com:...

Every 90 s it lists the open issues (pull requests are skipped). Each one it has not seen goes to
changes.submit(run_dir, title + body, source="issue#<n>"), and it comments on the issue "picked up". When the
change is delivered (applied and its tasks done, or the run finished), it comments again with the outcome.
Both comments are logged as events (issue_picked, issue_done). What it has seen is kept in runs/<id>/issues.json,
so a resumed run never submits the same issue twice.

Auth: GITHUB_TOKEN from .env, else the token of `gh auth login`. Never raises into the run.
"""
from __future__ import annotations

import json
import re
import subprocess
import threading
from pathlib import Path

import httpx

from core import changes
from core import state as st
from core.events import EventLog
from core.settings import env, load_env, mask

POLL_S = 90
API = "https://api.github.com"
FINISHED = ("done", "failed", "stopped", "timeout")


def parse_repo(repo: str) -> str | None:
    """'owner/name' from the forms a run's repo setting may take; None when it is not a GitHub repo."""
    repo = (repo or "").strip()
    m = re.search(r"github\.com[:/]+([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", repo) \
        or re.fullmatch(r"([\w.-]+)/([\w.-]+)", repo)
    return f"{m.group(1)}/{m.group(2)}" if m else None


def github_token() -> str | None:
    load_env()
    if env("GITHUB_TOKEN"):
        return env("GITHUB_TOKEN")
    try:
        out = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=15)
        return out.stdout.strip() or None
    except Exception:  # noqa: BLE001 - gh not installed or not signed in
        return None


class GitHub:
    """The three calls the poller needs. Tests replace this with a fake."""

    def __init__(self, repo: str, token: str):
        self.repo = repo
        self.headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                        "X-GitHub-Api-Version": "2022-11-28"}

    def open_issues(self) -> list[dict]:
        r = httpx.get(f"{API}/repos/{self.repo}/issues", headers=self.headers, timeout=20,
                      params={"state": "open", "per_page": 100, "sort": "created", "direction": "asc"})
        r.raise_for_status()
        return [i for i in r.json() if "pull_request" not in i]

    def comment(self, number: int, body: str) -> None:
        r = httpx.post(f"{API}/repos/{self.repo}/issues/{number}/comments", headers=self.headers,
                       json={"body": body}, timeout=20)
        r.raise_for_status()


class IssuePoller:
    def __init__(self, run_dir: Path, gh, interval_s: float = POLL_S, run_stopped: threading.Event | None = None):
        self.rd = Path(run_dir)
        self.gh = gh
        self.interval_s = interval_s
        self.log = EventLog(self.rd, self.rd.name)
        self.path = self.rd / "issues.json"
        self.seen: dict[str, dict] = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        self.stop_event = threading.Event()
        self.run_stopped = run_stopped                # set by the supervisor when its run() returns
        self.thread = threading.Thread(target=self._loop, name="issue-poller", daemon=True)

    def _save(self) -> None:
        self.path.write_text(json.dumps(self.seen, indent=2), encoding="utf-8")

    def _comment(self, number: int, body: str) -> bool:
        try:
            self.gh.comment(number, body)
            return True
        except Exception as e:  # noqa: BLE001 - a failed comment is logged; the story itself still counts
            self.log.emit("error", error=mask(f"comment on issue #{number} failed: {e}")[:300])
            return False

    # ---- one round ----
    def poll(self) -> None:
        try:
            issues = self.gh.open_issues()
        except Exception as e:  # noqa: BLE001 - offline, rate-limited: try again next round
            self.log.emit("error", error=mask(f"listing issues failed: {e}")[:300])
            issues = []
        for i in issues:
            key = str(i["number"])
            if key in self.seen:
                continue
            text = f"{i.get('title', '').strip()}\n\n{(i.get('body') or '').strip()}".strip()
            cr = changes.submit(self.rd, text, source=f"issue#{i['number']}")
            changes.reopen_if_finished(self.rd)
            self.seen[key] = {"cr": cr, "title": i.get("title", ""), "done": False}
            self._save()
            ok = self._comment(i["number"], f"Picked up by the factory as change request {cr}. "
                                            "I'll comment again when it is delivered.")
            self.log.emit("issue_picked", issue=i["number"], cr=cr, title=i.get("title", "")[:200], commented=ok)
        self.check_done()

    def check_done(self) -> None:
        s = st.load(self.rd)
        if not s:
            return
        applied = set(s.extra.get("changes_applied", []))
        for key, rec in self.seen.items():
            if rec.get("done"):
                continue
            outcome = delivery(s, rec["cr"], applied)
            if outcome is None:
                continue
            rec["done"], rec["outcome"] = True, outcome
            self._save()
            body = (f"Done: change request {rec['cr']} is built, tested and committed." if outcome == "done" else
                    f"The run ended ({outcome}) before change request {rec['cr']} was finished. "
                    "See the run's report for what was done.")
            ok = self._comment(int(key), body)
            self.log.emit("issue_done", issue=int(key), cr=rec["cr"], outcome=outcome, commented=ok)

    # ---- thread ----
    def _stopped(self) -> bool:
        return self.stop_event.is_set() or (self.run_stopped is not None and self.run_stopped.is_set())

    def _loop(self) -> None:
        while not self._stopped():
            try:
                self.poll()
            except Exception as e:  # noqa: BLE001
                self.log.emit("error", error=mask(f"issue poller: {e}")[:300])
            for _ in range(int(max(self.interval_s, 1))):          # wake each second to notice the run's end
                if self._stopped():
                    break
                self.stop_event.wait(min(1.0, self.interval_s))
        try:
            self.check_done()                         # the run is over: post the last "done" comments
        except Exception as e:  # noqa: BLE001
            self.log.emit("error", error=mask(f"issue poller: {e}")[:300])

    def start(self) -> "IssuePoller":
        self.thread.start()
        return self


def delivery(s: st.RunState, cr: int, applied: set[int]) -> str | None:
    """'done' when the change is delivered, the run's status when the run finished first, None while it is open."""
    tasks = [t for t in s.tasks if cr in t.changes]
    if cr in applied and tasks and all(t.status in ("done", "dropped") for t in tasks):
        return "done"
    if s.status in FINISHED:
        if cr in applied and all(t.status in ("done", "dropped") for t in tasks):
            return "done"                     # no tasks of its own (folded into the problem), and the run delivered
        return s.status if s.status != "done" else "unfinished"
    return None


def start(run_dir: Path, repo: str | None, interval_s: float = POLL_S,
          stop: threading.Event | None = None) -> IssuePoller | None:
    """Start polling the run's repo. Returns None (and does nothing) when the repo is not on GitHub or no token.
    stop: the supervisor's event, set when its run() returns; the poller then posts its last comments and ends."""
    try:
        name = parse_repo(repo or "")
        token = github_token() if name else None
        if not name or not token:
            return None
        return IssuePoller(run_dir, GitHub(name, token), interval_s, run_stopped=stop).start()
    except Exception:  # noqa: BLE001 - never break the run that called us
        return None

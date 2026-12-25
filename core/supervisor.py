"""The Supervisor: a plain-Python state machine that runs the 8 phases of a run.

It is not AI. It decides what happens next, enforces budgets, writes state.json after
every step (so a crash can resume), and records every step in the event log.

Phases (config/factory.yaml `phases`):
    intake -> requirements -> architecture -> scaffold -> plan -> build -> integration -> deliver

Milestone status (see CHANGELOG.md):
    M0: intake, requirements, architecture, plan, deliver.
    M1: scaffold (templates + baseline), build loop (tests first, Aider, gate, revert, retry),
        integration (final tests, criteria coverage, held-back tests, Docker health check).
        The phases' work lives in core/build_loop.py.

Control from outside (the Control API writes runs/<id>/control.json):
    {"command": "pause"} | {"command": "stop"} - checked between phases and between tasks.
"""
from __future__ import annotations

import json
import re
import threading
import time
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from agents import planning
from core import blueprint as bp_mod
from core import build_loop, changes
from core import metrics
from core import state as st
from core.events import EventLog
from core.guard import Guard
from core.settings import config, path_setting


class StopRun(Exception):
    pass


def new_run_id() -> str:
    return "r-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]


def run_dir_for(run_id: str) -> Path:
    return path_setting("runs") / run_id


def create_run(spec_text: str, overrides: dict | None = None, mode: str = "new", repo: str | None = None,
               options: dict | None = None) -> str:
    """Create the run folder with the spec, run options (start form) and raw overrides (CLI). Does not start it.

    Both are part of the run's input, given with the problem statement, so they are logged as "run_option"
    events and shown as "start options", not counted as human interventions. Changing anything AFTER Start
    is an intervention.
    """
    run_id = new_run_id()
    rd = run_dir_for(run_id)
    (rd / "docs").mkdir(parents=True, exist_ok=True)
    (rd / "spec.md").write_text(spec_text, encoding="utf-8")
    log = EventLog(rd, run_id)
    if overrides:
        (rd / "overrides.json").write_text(json.dumps(overrides, indent=2), encoding="utf-8")
        for k, v in overrides.items():
            log.emit("run_option", key=k, value=v, source="cli")
    opts = {k: v for k, v in (options or {}).items() if v not in (None, "", "auto")}
    if opts:
        (rd / "options.json").write_text(json.dumps(opts, indent=2), encoding="utf-8")
        for k, v in opts.items():
            log.emit("run_option", key=k, value=v, source="start form")
    if repo:
        mode = "feature"                    # a repo means: change that codebase (core/repo.py)
        log.emit("run_option", key="repo", value=repo, source="start")
    s = st.RunState(run_id=run_id, mode=mode, extra={"repo": repo} if repo else {})
    st.save(rd, s)
    return run_id


def push_requested(opts: dict) -> bool:
    """The start option push=yes (true/1) is the only thing that lets a run push."""
    return str((opts or {}).get("push", "")).strip().lower() in ("yes", "true", "1")


def _local_hm(ts: str) -> str:
    """Event time (UTC) -> local HH:MM:SS for reports."""
    return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc).astimezone().strftime("%H:%M:%S")


REGRESSION_RX = re.compile(r"\bexisting\b[^.]{0,40}\b(tests?|functionality|features?|behaviou?r)\b[^.]{0,40}"
                           r"\b(continue|still|keep|keeps|remain)\b[^.]{0,20}\b(pass|passing|work|working)\b", re.I)


class Supervisor:
    def __init__(self, run_id: str):
        self.run_id = run_id
        self.rd = run_dir_for(run_id)
        self.log = EventLog(self.rd, run_id)
        self.state = st.load(self.rd) or st.RunState(run_id=run_id)
        b = config("factory")["budgets"]
        self.guard = Guard(b["run_minutes"], b["run_tokens"], b["task_attempts"], b["same_error_limit"])
        self._apply_time_options()
        self.handlers: dict[str, Callable[[], None]] = {
            "intake": self.intake, "requirements": self.requirements, "architecture": self.architecture,
            "scaffold": self.scaffold, "plan": self.plan, "build": self.build,
            "integration": self.integration, "deliver": self.deliver,
        }

    # ---------- helpers ----------
    def save(self) -> None:
        st.save(self.rd, self.state)

    def _record_settings(self) -> None:
        """Settings changed on the control screen are run INPUT (like start options), never interventions:
        one run_option event per active override, and the effective values in runs/<id>/settings_used.yaml."""
        try:
            from core import ui_settings
            import yaml as _yaml
            for path, value in ui_settings.active_overrides().items():
                self.log.emit("run_option", key=f"settings.{path}", value=value, source="settings")
            (self.rd / "settings_used.yaml").write_text(
                _yaml.safe_dump(ui_settings.snapshot(), sort_keys=True, allow_unicode=True), encoding="utf-8")
        except Exception as e:  # noqa: BLE001 - recording must never stop a run
            self.log.emit("error", error=f"settings not recorded: {e}"[:300])

    def _options(self) -> dict:
        p = self.rd / "options.json"
        try:
            return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        except ValueError:
            return {}

    def _apply_time_options(self) -> None:
        """Start options `minutes` (budget from this start) and `deadline` (a clock time, e.g. 16:20, local).
        The deadline is absolute, so a run reopened by a change request keeps the same end time."""
        opts = json.loads((self.rd / "options.json").read_text(encoding="utf-8")) \
            if (self.rd / "options.json").exists() else {}
        now = time.monotonic()
        minutes = bp_mod.user_minutes(opts)
        if minutes:                            # the user's Time budget REPLACES run_minutes (10-240)
            self.guard.deadline = now + minutes * 60
        m = re.match(r"^(\d{1,2}):(\d{2})$", str(opts.get("deadline", "")).strip())
        if m:
            target = datetime.now().replace(hour=int(m.group(1)), minute=int(m.group(2)), second=0, microsecond=0)
            secs = (target - datetime.now()).total_seconds()
            if secs <= 0 and secs + 86400 <= 12 * 3600:
                secs += 86400                  # a deadline just after midnight means tomorrow (e.g. 00:20 at 23:50)
            if secs > 0:
                self.guard.deadline = min(self.guard.deadline, now + secs)
        # a run resumed after a crash or a stop keeps the end time it had (saved as wall-clock time), unless the
        # time options were changed for this start; a finished run reopened by a change request gets a fresh budget
        sig = json.dumps({k: opts.get(k) for k in ("minutes", "deadline", "time_budget")}, sort_keys=True)
        saved = self.state.extra.get("deadline") or {}
        if (saved.get("sig") == sig and self.state.phases_done and saved.get("epoch")
                and self.state.status in ("running", "paused", "stopped", "failed")):
            self.guard.deadline = now + (float(saved["epoch"]) - time.time())
        else:
            self.state.extra["deadline"] = {"epoch": time.time() + (self.guard.deadline - now), "sig": sig}

    def doc(self, name: str, text: str, phase: str) -> None:
        (self.rd / "docs").mkdir(exist_ok=True)
        (self.rd / "docs" / name).write_text(text, encoding="utf-8")
        self.log.emit("doc_written", phase=phase, name=name)

    def blueprint(self):
        return bp_mod.load(self.rd)

    def budgets(self):
        return self.blueprint().budgets

    def read_json(self, name: str) -> dict:
        return json.loads((self.rd / "docs" / name).read_text(encoding="utf-8"))

    def check_control(self) -> None:
        """Honour pause/stop written by the Control API."""
        cf = self.rd / "control.json"
        while cf.exists():
            cmd = json.loads(cf.read_text(encoding="utf-8")).get("command")
            if cmd == "stop":
                cf.unlink()
                raise StopRun("stopped by a person")
            if cmd == "pause":
                if self.state.status != "paused":
                    self.state.status = "paused"
                    self.save()
                time.sleep(2)
                continue
            break
        if self.state.status == "paused":
            self.state.status = "running"
            self.save()

    # ---------- main loop ----------
    def _heartbeat(self, stop: threading.Event) -> None:
        """Touch runs/<id>/heartbeat every 5 s so the control screen knows the process is alive."""
        hb = self.rd / "heartbeat"
        from core.status import write_status
        n = 0
        while not stop.is_set():
            hb.write_text(str(time.time()), encoding="utf-8")
            if n % 12 == 0:                         # every minute: runs/<id>/status.md (organizers' format)
                write_status(self.rd)
            n += 1
            stop.wait(5)

    def _workspace_db(self):
        ws = self.state.extra.get("workspace")
        if not (self.existing_repo and ws and Path(ws).exists()):
            return None
        from core import database
        return Path(ws) if database.compose_file(Path(ws)) else None

    def _stop_database(self) -> None:
        """The run's database container stops when the run ends, however it ends (database.stop_at_end)."""
        if not (config("factory").get("database") or {}).get("stop_at_end", True):
            return
        try:
            ws = self._workspace_db()
            if ws:
                from core import database
                database.stop(ws, self.log.emit)
        except Exception:  # noqa: BLE001 - cleanup must never hide the run's result
            pass

    def _resume_workspace(self) -> None:
        """A resumed run starts from the last green commit: a task cut off mid-build left half-made edits that the
        next task's gate would count as its own. That task goes back to waiting and is built again."""
        ws = self.state.extra.get("workspace")
        cut = [t for t in self.state.tasks if t.status in ("building", "testing")]
        if not (ws and self.state.green_sha and Path(ws).exists() and "build" not in self.state.phases_done):
            return
        from tools import git
        if git.head(Path(ws)) != self.state.green_sha or git._git(Path(ws), "status", "--porcelain", check=False):
            git.revert_to(Path(ws), self.state.green_sha)
            self.log.emit("revert", phase="build", sha=self.state.green_sha,
                          what="resumed: workspace reset to the last green commit")
        for t in cut:
            t.status = "waiting"
        self.save()

    def _model_check(self) -> None:
        """Before the run: one tiny call per model and key in the chains, all at once. A model with a bad key, one that
        is gone or unreachable is skipped for the whole run instead of failing inside every task; one whose daily
        limit is used up waits for its reset; one that answers slowly goes last for 30 minutes: slower than
        models.slow_seconds, or much slower than the fastest (CLAUDE.md item 10: order chains by measured speed).
        models.check_at_start, default on."""
        from concurrent.futures import ThreadPoolExecutor

        from core.settings import mock_llm
        if mock_llm() or not (config("models").get("check_at_start", True)):
            return
        from core import guards
        from llm.gateway import check_model
        entries = [e for e in dict.fromkeys(e for c in config("models")["chains"].values() for e in c)
                   if not e.startswith("ollama:")]

        def one(e: str) -> tuple[str, bool, str, float]:
            t0 = time.monotonic()
            try:
                ok, detail = check_model(e)
            except Exception as ex:  # noqa: BLE001
                ok, detail = False, f"cannot connect: {ex}"
            m = re.search(r"ok in (\d+) ms", detail or "")
            return e, ok, detail, (int(m.group(1)) / 1000 if m else time.monotonic() - t0)

        with ThreadPoolExecutor(max_workers=max(1, min(8, len(entries)))) as pool:
            results = list(pool.map(one, entries))
        fastest = min((took for _, ok, _, took in results if ok), default=0.0)
        limit = float(config("models").get("slow_seconds", 20))
        bad, slow = [], []
        for e, ok, detail, took in results:
            if ok:
                if took > limit or (took > 8 and took > 3 * max(fastest, 0.1)):
                    guards.note_slow(e, 30)
                    slow.append(f"{e} ({int(took)} s)")
                continue
            if "HTTP 429" in detail:
                guards.note_daily_limit(e, detail)        # a per-minute 429 is fine: the model works
                if guards.exhausted(e):
                    bad.append(f"{e}: daily limit used up")
                continue
            if "no key" in detail or re.search(r"HTTP (401|403|404)|cannot connect|model_not_found|decommission",
                                               detail):
                guards.mark_dead(e)
                bad.append(f"{e}: {detail[:120]}")
        self.log.emit("model_check", checked=len(entries), unusable=bad, slow=slow,
                      seconds={e: round(took, 1) for e, ok, _, took in results if ok})
        if bad or slow:
            self.log.emit("notice", phase="intake",
                          what=("models skipped this run: " + "; ".join(bad) if bad else "")
                               + (" | slow, used last: " + ", ".join(slow) if slow else ""))

    def _quota_check(self) -> None:
        """Before the run: warn when the build models' daily tokens left (this machine's runs, per key) are less than
        a typical run needs. Only a notice: the run goes on and falls back across keys and models."""
        from core.settings import mock_llm
        if mock_llm():
            return
        try:
            from core.quota import runs_left, usage
            n = runs_left(usage())
        except Exception:  # noqa: BLE001 - a check, never a reason to stop
            return
        if n is not None and n < 1:
            self.log.emit("notice", phase="intake", what=f"daily quota low: about {n} of a typical run left on the "
                                                         f"build models (factory.py quota for details)")

    def run(self) -> str:
        stop = threading.Event()
        threading.Thread(target=self._heartbeat, args=(stop,), daemon=True).start()
        self._start_addons(stop)
        try:
            return self._run()
        finally:
            stop.set()
            self._stop_database()
            (self.rd / "heartbeat").unlink(missing_ok=True)

    def _start_addons(self, stop: threading.Event) -> None:
        """Optional add-ons in their own modules (built separately): the GitHub issues poller. Each is started if
        present and never allowed to break the run. (The Factory Floor reporter was removed after the contest; it
        is kept outside the repo with instructions to add it back.)"""
        addons = config("factory").get("addons") or {}
        opts = self._options()
        for mod, args in (("core.issues", (self.rd, self.state.extra.get("repo"))),):
            name = mod.split(".")[-1]
            wanted = str(opts.get(name, "")).strip().lower()         # start option (issues=yes|no) wins
            on = wanted in ("yes", "true", "1") if wanted else addons.get(name, False) is True
            if not on:                               # off unless asked: it acts on GitHub (comments on issues)
                continue
            try:
                import importlib
                m = importlib.import_module(mod)
                if hasattr(m, "start"):
                    m.start(*args, stop=stop)
                    self.log.emit("notice", phase="intake", what=f"{mod.split('.')[-1]} started")
            except ModuleNotFoundError:
                pass
            except Exception as e:                   # noqa: BLE001
                self.log.emit("notice", phase="intake", what=f"{mod} did not start: {e}"[:300])

    def _run(self) -> str:
        resumed = bool(self.state.phases_done)
        self.state.status = "running"
        self.save()
        self.log.emit("run_start", mode=self.state.mode, resumed=resumed)
        if resumed:
            self._resume_workspace()
            ws = self._workspace_db() if "scaffold" in self.state.phases_done else None
            if ws:                                   # stopped at the end of the last start: up again
                from core import database
                database.start(ws, self.log.emit)
        self._quota_check()
        self._model_check()
        if not resumed:
            self._record_settings()
        status = "done"
        try:
            for phase in config("factory")["phases"]:
                if phase in self.state.phases_done:
                    continue
                self.check_control()
                changes.apply_pending(self)          # change requests that arrived since the last phase
                if self.guard.out_of_time() and phase not in ("integration", "deliver"):
                    # out of time: skip the remaining work, but still check the app and write the report
                    self.log.emit("budget", phase=phase, what=f"time budget used up; {phase} skipped")
                    status = "timeout"
                    if "scaffold" not in self.state.phases_done:
                        break
                    continue
                self.state.phase = phase
                self.save()
                self.log.emit("phase_start", phase=phase)
                self.handlers[phase]()
                self.state.phases_done.append(phase)
                self.save()
                self.log.emit("phase_end", phase=phase)
        except StopRun as e:
            status = "stopped"
            self.log.emit("human", action="stop", reason=str(e))
        except Exception as e:  # noqa: BLE001 - any crash is recorded, then re-raised for the CLI
            status = "failed"
            self.log.emit("error", phase=self.state.phase, error=str(e)[-500:],
                          trace=traceback.format_exc()[-2000:])
            self._salvage()
        self.state.status = status
        self.save()
        self.log.emit("run_end", status=status)
        self.write_metrics()
        return status

    def _salvage(self) -> None:
        """After a crash: still check the app, write the report and push what was committed (hands-off: nobody
        is there to restart it). Each step on its own; a failure here is logged, never raised."""
        if "scaffold" not in self.state.phases_done:
            return
        for phase in ("integration", "deliver"):
            if phase in self.state.phases_done:
                continue
            try:
                self.log.emit("phase_start", phase=phase, salvage=True)
                self.handlers[phase]()
                self.state.phases_done.append(phase)
                self.log.emit("phase_end", phase=phase)
            except Exception as e:  # noqa: BLE001
                self.log.emit("error", phase=phase, error=f"salvage: {e}"[-500:])

    def write_metrics(self) -> dict:
        m = metrics.compute_for_run(self.rd)
        (self.rd / "metrics.json").write_text(json.dumps(m, indent=2), encoding="utf-8")
        return m

    # ---------- phases ----------
    @property
    def existing_repo(self) -> bool:
        return self.state.mode == "feature" and bool(self.state.extra.get("repo"))

    def repo_context(self) -> str:
        if not self.existing_repo:
            return ""
        from core import repo
        ws = Path(self.state.extra["workspace"])
        return repo.context_for_agents(ws, self.state.extra.get("detected", []))

    def intake(self) -> None:
        spec = (self.rd / "spec.md").read_text(encoding="utf-8")
        self.log.emit("doc_written", phase="intake", name="spec.md", chars=len(spec))
        if not self.existing_repo:
            return
        # existing codebase: clone it on a new branch and work out how to install, test and run it (no tokens)
        from core import repo
        ws = path_setting("workspaces") / self.run_id
        facts = repo.prepare(self.state.extra["repo"], ws, self.run_id, target_branch=self.target_branch())
        parts = repo.detect(ws)
        self.state.extra.update(workspace=str(ws), detected=parts, branch=facts.get("branch"), base_sha=facts.get("base"),
                                parts={p["role"]: "existing" for p in parts},
                                part_dirs={p["role"]: p["dir"] for p in parts},
                                profiles={p["role"]: p["profile"] for p in parts})
        self.save()
        self.log.emit("repo_ready", phase="intake", **facts,
                      parts=[f"{p['role']}: {p['dir']} ({p['profile'].get('lang')}, "
                             f"{p['profile'].get('framework', '-')}, tests: {p['profile'].get('test_framework', 'none')})"
                             for p in parts])
        self.doc("repo.md", repo.summary(ws, parts, facts), "intake")
        self._check_push(ws)

    def target_branch(self) -> str:
        """delivery.target_branch (e.g. main), or the start option branch=...; "" = a new factory/<run> branch."""
        opts = json.loads((self.rd / "options.json").read_text(encoding="utf-8")) \
            if (self.rd / "options.json").exists() else {}
        return str(opts.get("branch") or (config("factory").get("delivery") or {}).get("target_branch") or "").strip()

    def push_enabled(self) -> bool:
        """Push only when the run was asked to (start option push=yes). A target branch alone no longer pushes: after
        the contest, a run on any repo with a remote pushed straight to its main (delivery.target_branch: main)."""
        return push_requested(self._options())

    def push_progress(self, why: str) -> None:
        """With a target branch (main): push after every green task, so main always holds the latest good work
        (the freeze can come at any time). Never raises: a failed push is logged and retried at the next one."""
        if not (self.existing_repo and self.target_branch() and self.push_enabled()
                and (config("factory").get("delivery") or {}).get("push_each_task", True)):
            return
        from tools import git
        ws = Path(self.state.extra.get("workspace", ""))
        if not (ws / ".git").exists():
            return
        try:
            self.before_push(ws)
            ok, err = git.push_to(ws, self.target_branch())
        except Exception as e:                      # noqa: BLE001 - pushing must never stop the run
            ok, err = False, str(e)
        self.log.emit("push", phase="build", branch=self.target_branch(), ok=ok, why=why, output=err[-300:])

    def before_push(self, ws: Path) -> None:
        """Hook: things to commit with every push (the trail: factory-logs/, FACTORY.md). See core/trail.py."""
        try:
            from core import trail
            trail.commit(self, ws)
        except ImportError:
            pass

    def _check_push(self, ws: Path) -> None:
        """push=yes: find out NOW (while someone is still watching) whether pushing works, not at the very end."""
        if not self.push_enabled():
            return
        from tools import git
        try:
            git._git(ws, "push", "--dry-run", "origin", f"HEAD:refs/heads/{self.state.extra.get('branch')}")
            self.log.emit("notice", phase="intake", what="push check: pushing to origin works")
        except RuntimeError as e:
            self.log.emit("error", phase="intake",
                          error=f"push check FAILED (the run continues; fix git login before the end): {e}"[:400])

    def requirements(self) -> None:
        spec = (self.rd / "spec.md").read_text(encoding="utf-8")
        r = planning.requirements(spec, log=self.log, context=self.repo_context())
        if self.existing_repo:
            # guard: exact texts the problem and the codebase never mention are inventions (core/guards.py)
            from core import guards
            r, notes = guards.invented_texts(r, spec, Path(self.state.extra["workspace"]))
            for n in notes:
                self.log.emit("guard", phase="requirements", guard="invented text", what=n)
            if notes:
                r.setdefault("assumptions", []).append("Exact texts not given by the problem are left free "
                                                        "(factory guard): " + "; ".join(notes))
        r = self._judge_open_questions(r)
        self.doc("requirements.json", json.dumps(r, indent=2), "requirements")
        self.doc("requirements.md", planning.requirements_md(r), "requirements")

    def _judge_open_questions(self, r: dict) -> dict:
        """Judgement: an unclear point is asked (questions.mode: ask, answered on the control screen, waits
        wait_seconds) or decided on purpose (mode: decide, the default). Either way it is written down: as an
        assumption (requirements.md, FACTORY.md) and as a "decision" event. No answer in time -> the default."""
        qs = [q for q in (r.get("open_questions") or []) if isinstance(q, dict) and q.get("question")][:3]
        if not qs:
            return r
        cfg = config("factory").get("questions") or {}
        mode = str(cfg.get("mode", "decide")).lower()
        from core import questions
        for q in qs:
            default = str(q.get("default") or (q.get("options") or ["the simplest reading"])[0])
            text = q["question"] + (f" Options: {', '.join(map(str, q['options']))}." if q.get("options") else "") \
                + f" If nobody answers, the factory builds: {default}."
            answer = None
            if mode == "ask":
                answer = questions.ask(self.rd, self.log, text, phase="requirements",
                                       timeout_s=int(cfg.get("wait_seconds", 120)))
            chosen = (answer or "").strip() or default
            how = "answered by a person" if answer else ("no answer in time, decided" if mode == "ask"
                                                         else "decided on purpose")
            note = f"Unclear: {q['question']} -> {chosen} ({how}" + (f"; why: {q['why']}" if q.get("why") else "") + ")"
            r.setdefault("assumptions", []).append(note)
            self.log.emit("decision", phase="requirements", question=q["question"], chosen=chosen, how=how)
            if answer:
                # the person's answer becomes part of the spec the criteria are checked against
                r.setdefault("criteria", []).append({"id": f"AC-{len(r.get('criteria', [])) + 1}",
                                                     "text": f"{q['question']} -> {chosen}"})
        return r

    def architecture(self) -> None:
        if self.existing_repo:              # the codebase already decided the architecture: no model call
            parts = self.state.extra.get("detected", [])
            name = re.sub(r"[^a-z0-9-]+", "-", Path(str(self.state.extra["repo"]).rstrip("/\\")).name.lower()
                          .removesuffix(".git")).strip("-")
            name = name if re.match(r"^[a-z][a-z0-9-]{1,40}$", name or "") else "existing-app"
            bp, problems = bp_mod.resolve({"app_name": name, "mode": "feature", "auth": "none",
                                           "parts": [{"role": p["role"], "stack": "existing"} for p in parts],
                                           "assumptions": ["Existing codebase: stack and commands detected from "
                                                           "its files (see repo.md)"]}, {}, app_name=name,
                                          user_minutes=bp_mod.user_minutes(self._options()))
            for p in problems:
                self.log.emit("retry", phase="architecture", why=f"blueprint invalid: {p}"[:300])
            bp_mod.save(self.rd, bp)
            self.log.emit("doc_written", phase="architecture", name="blueprint.yaml")
            return
        spec = (self.rd / "spec.md").read_text(encoding="utf-8")
        reqs = self.read_json("requirements.json")
        overrides = {}
        if (self.rd / "overrides.json").exists():
            overrides = json.loads((self.rd / "overrides.json").read_text(encoding="utf-8"))
        try:
            arch = planning.architect(spec, reqs, log=self.log)
        except Exception as e:  # noqa: BLE001 - fall back to defaults, recorded as an assumption
            self.log.emit("error", phase="architecture", error=f"architect failed, using defaults: {e}"[:300])
            arch = {}
        ai_bp = {k: v for k, v in arch.items() if k not in ("data_model", "endpoints")}
        if (self.rd / "options.json").exists():
            ai_bp = bp_mod.apply_options(ai_bp, json.loads((self.rd / "options.json").read_text(encoding="utf-8")))
        opts = json.loads((self.rd / "options.json").read_text(encoding="utf-8")) \
            if (self.rd / "options.json").exists() else {}
        bp, problems = bp_mod.resolve(ai_bp, overrides, app_name=arch.get("app_name", "app"),
                                      user_minutes=bp_mod.user_minutes(opts))
        for p in problems:
            self.log.emit("retry", phase="architecture", agent="architect", why=f"blueprint invalid: {p}"[:300])
        bp_mod.save(self.rd, bp)
        self.log.emit("doc_written", phase="architecture", name="blueprint.yaml")
        self.doc("design.md", planning.design_md(bp.model_dump(), arch), "architecture")

    def scaffold(self) -> None:
        build_loop.scaffold(self)

    def plan(self) -> None:
        reqs = self.read_json("requirements.json")
        bp = bp_mod.load(self.rd)
        p = planning.planner(reqs, bp.model_dump(), log=self.log, context=self.repo_context())
        roles = {part.role for part in bp.parts}
        tasks = []
        ids = {str(t.get("id")): i for i, t in enumerate(p["tasks"], start=1)}   # the model's ids -> ours
        for i, t in enumerate(p["tasks"], start=1):
            part = t.get("part") if t.get("part") in roles else next(iter(roles))
            # our own ids and types: a model's "T1" or null must not crash the run (independent review 11 Dec)
            tasks.append(st.Task(id=i, title=str(t.get("title") or f"Task {i}")[:160],
                                 criteria=[str(c) for c in (t.get("criteria") or []) if c],
                                 files=[str(f) for f in (t.get("files") or []) if f], part=str(part),
                                 depends_on=sorted({ids[str(d)] for d in (t.get("depends_on") if isinstance(t.get("depends_on"), list) else [])
                                                    if str(d) in ids and ids[str(d)] < i})))
        # every criterion must be covered by some task; "the existing tests keep passing" is the gate's job on every
        # task, not a task (rerun 041f: it was added to the last task, which the size rule then split in two)
        covered = {c for t in tasks for c in t.criteria}
        missing = [c["id"] for c in reqs.get("criteria", []) if c["id"] not in covered
                   and not REGRESSION_RX.search(str(c.get("text", "")))]
        if missing:
            tasks[-1].criteria += missing
            self.log.emit("retry", phase="plan", agent="planner",
                          why=f"criteria not in any task, added to last task: {missing}")
        from core import sizing
        tasks, n = sizing.split_big(tasks, int(config("factory").get("planning", {}).get("max_criteria_per_task", 3)))
        if n:
            self.log.emit("guard", phase="plan", guard="task size",
                          what=f"{n} task(s) with too many criteria split into smaller tasks")
        self.state.tasks = tasks
        self.save()
        from core import guards
        guards.route_criteria(self)
        from core import contract
        contract.make(self)                      # existing repo: the new endpoints' API, decided once (core/contract.py)
        api = contract.load(self.rd)
        for note in sizing.one_task_each(self.state.tasks, api):
            self.log.emit("guard", phase="plan", guard="one criterion, one task", what=note)
        # the planner's links, kept only when real; a screen on an endpoint is built against the contract
        for note in sizing.verify_deps(self.state.tasks, self._exists_before,
                                       has_contract=bool(contract.routes(self.rd))):
            self.log.emit("guard", phase="plan", guard="dependencies", what=note)
        for note in sizing.soft_deps(self.state.tasks, api, {c["id"]: c["text"] for c in reqs.get("criteria", [])}):
            self.log.emit("guard", phase="plan", guard="dependencies", what=note)
        self.save()
        from core import design
        design.make(self)                        # frontend tasks: the design brief, written once (core/design.py)
        tasks = self.state.tasks
        self.doc("plan.json", json.dumps({"tasks": [t.model_dump() for t in tasks]}, indent=2), "plan")
        self.doc("plan.md", planning.plan_md({"tasks": [t.model_dump() for t in tasks]}), "plan")
        self._size_report()

    def _size_report(self) -> None:
        """Each planned task against the builder's models, before any build token is spent: FITS (whole files),
        REGION (a file too large to send whole: region edit) or NO FIT, one line per task in the log. The same check
        build_one() runs before each task's tests (`python factory.py sizecheck` prints it on demand). On copies of
        the tasks: the plan itself does not change here. A failure here never stops the run."""
        from core.settings import path_setting
        ws = Path(self.state.extra.get("workspace", path_setting("workspaces") / self.run_id))
        parts = self.state.extra.get("parts") or {}
        for t in self.state.tasks:
            if t.part not in parts or t.status in ("done", "dropped"):
                continue
            try:
                r = build_loop.size_report(self, ws, t.model_copy(deep=True), parts[t.part])
            except Exception as e:  # noqa: BLE001
                self.log.emit("notice", phase="plan", task=t.id, what=f"size check skipped: {e}")
                continue
            how = ("FITS: " + ", ".join(r["fits"]) if r["fits"] else
                   "REGION: a file is too large to send whole; the model edits the lines it picks" if r["region"] else
                   "NO FIT: no builder model can take it; it will be stuck before its tests are written")
            self.log.emit("guard", phase="plan", task=t.id, guard="task size",
                          what=f"~{r['tokens']:,} tokens required; {how}"
                               + (f"; new code goes to a new file ({r['moved'].split(':', 1)[1].strip()[:120]})"
                                  if r["moved"] else ""))

    def _exists_before(self, part: str, rel: str) -> bool:
        """Does this file exist in that part's folder (before the build)? For the dependency check."""
        try:
            pdir, _ = build_loop.part_info(self, part, (self.state.extra.get("parts") or {}).get(part, "existing"))
            return (pdir / rel).exists()
        except Exception:  # noqa: BLE001
            return False

    def build(self) -> None:
        build_loop.build_all(self)

    def integration(self) -> None:
        build_loop.integration(self)

    def _scorecard(self, m: dict) -> list[str]:
        """Quality scorecard for judges: every line comes from the event log, no model call."""
        t, tasks = m["tests"], [x for x in self.state.tasks if x.status != "dropped"]
        done = [x for x in tasks if x.status == "done"]
        h = m.get("health") or {}
        secs = m["time"].get("active_seconds") or m["time"]["elapsed_seconds"]

        def row(name, ok, value):
            return f"| {name} | {value} | {'PASS' if ok else ('-' if ok is None else 'FAIL')} |"
        return ["## Scorecard", "", "| Check | Result | |", "| --- | --- | --- |",
                row("App starts and answers its health check", bool(h.get("ok")),
                    " · ".join(f"{p['part']}: {'passed' if p['ok'] else 'failed'}"   # no URL: stopped after the check
                               + (f" (Docker image {p['image']})" if p.get("image") and "local" not in str(p["image"])
                                  else " (local)") for p in h.get("parts", []))
                    or ("passed" if h.get("ok") else "not checked")),
                row("Tests passing", t["total"] > 0 and t["passed"] + t.get("already_failing", 0) == t["total"],
                    f"{t['passed']}/{t['total']}" + (f" ({t['already_failing']} already failing before the factory)"
                                                     if t.get("already_failing") else "")),
                row("Acceptance criteria with a test", t["criteria_covered"] == t["criteria_total"],
                    f"{t['criteria_covered']}/{t['criteria_total']}"),
                row("Held-back tests (hidden from the builder)",
                    None if not t["held_back_total"] else t["held_back_passed"] == t["held_back_total"],
                    f"{t['held_back_passed']}/{t['held_back_total']}"),
                row("Code standards (standards/rules.yaml)", m.get("review", {}).get("blockers", 0) == 0,
                    "{blockers} blockers, {majors} major, {minors} minor · {fixed_by_builder} sent back and fixed"
                    .format(**m.get("review", {"blockers": 0, "majors": 0, "minors": 0, "fixed_by_builder": 0}))),
                row("AI review (one per task, final diff)", None,
                    "off (quality.review.ai in config/factory.yaml)"
                    if build_loop._ai_mode((config("factory").get("quality") or {}).get("review") or {}) == "off"
                    else f"{m.get('review', {}).get('ai_reviews', 0)} reviewed · details: docs/review.md"),
                row("Lint, build and no regressions on every commit", True,
                    f"enforced by the gate on {len(done)} committed task(s)"),
                row("Tasks done", len(done) == len(tasks), f"{len(done)}/{len(tasks)}"),
                row("Human interventions", m["human_interventions"] == 0, m["human_interventions"]),
                row("Change requests handled", None if not m.get("change_requests") else
                    m["changes_applied"] == m["change_requests"], f"{m.get('changes_applied', 0)}/"
                    f"{m.get('change_requests', 0)} (input from the organizers, not interventions)"),
                row("Tokens (free tier)", None, f"{m['tokens']['total']:,} total, "
                    f"{m['tokens']['total'] // max(1, len(done)):,} per done task"),
                row("Time (working)", None, f"{int(secs // 60)} min {int(secs % 60)} s"
                    + (f" · {int(m['time']['elapsed_seconds'] // 60)} min since the start, including waiting for a "
                       "change request" if (m['time']['elapsed_seconds'] or 0) - secs > 60 else ""))]

    def deliver(self) -> None:
        m = self.write_metrics()
        bp = bp_mod.load(self.rd)
        from core.status import status_text, write_status
        write_status(self.rd)
        lines = [f"# Run summary: {bp.app_name if bp else self.run_id}", "", "```", status_text(self.rd), "```", "",
                 f"- Run: `{self.run_id}`",
                 f"- Tasks: {sum(t.status == 'done' for t in self.state.tasks)} of {len(self.state.tasks)} done",
                 f"- Tokens: {m['tokens']['total']} (equivalent cost ${m['equivalent_cost_usd']})",
                 f"- LLM calls: {m['llm_calls']}, fallbacks: {m['fallbacks']}, rate limits: {m['rate_limits']}",
                 f"- Human interventions: {m['human_interventions']} (start options given with the problem: {m['start_options']})",
                 f"- Loops: {m['loops']['retries']} retries, {m['loops']['repeated_errors']} repeated errors, "
                 f"{m['loops']['stuck']} stuck",
                 f"- Tests: {m['tests']['passed']}/{m['tests']['total']} passing; acceptance criteria covered "
                 f"{m['tests']['criteria_covered']}/{m['tests']['criteria_total']}; held-back tests "
                 f"{m['tests']['held_back_passed']}/{m['tests']['held_back_total']}",
                 f"- App check: {'not run' if not m.get('health') else 'passed (the app started and answered, then was stopped)' if m['health'].get('ok') else 'failed'}",
                 ""] + self._scorecard(m) + [
                 "", "## Tasks", "", "| # | Task | Status | Attempts | Commit |", "| --- | --- | --- | --- | --- |"]
        for t in self.state.tasks:
            cr = f" (change {', '.join(map(str, t.changes))})" if t.changes else ""
            lines.append(f"| {t.id} | {t.title}{cr} | {t.status} | {t.attempts} | {(t.sha or '')[:7]} |")
        if m.get("guards"):
            lines += ["", "## Guards (checks without a model that prevented a known failure)", ""]
            lines += [f"- **{g['guard']}**: {g['what']}" for g in m["guards"]]
        if m.get("change_timeline"):
            def hm(ts):
                return _local_hm(ts) if ts else "-"
            lines += ["", "## Change requests", "", "| # | Received | Applied | Delivered | Minutes | Tasks | "
                      "Dropped | New criteria | Replaced |", "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
            for c in m["change_timeline"]:
                j = lambda xs: ", ".join(map(str, xs)) or "-"                    # noqa: E731
                lines.append(f"| {c['n']} | {hm(c['received'])} | {hm(c['applied'])} | {hm(c['delivered'])} | "
                             f"{c['minutes_to_deliver'] if c['minutes_to_deliver'] is not None else '-'} | "
                             f"{j(c['tasks'])} | {j(c['dropped'])} | {j(c['new_criteria'])} | {j(c['replaced'])} |")
            lines.append("Details: docs/changes.md")
        ws = self.state.extra.get("workspace")
        if ws:
            from tools import git
            lines += ["", "## Commits", ""] + [f"- `{c}`" for c in git.log(Path(ws), 30)]
            lines += ["", f"Workspace: `{ws}`"]
        lines += ["", "## Documents", "", "- requirements.md, design.md, plan.md (in runs/<id>/docs/)"]
        if bp and bp.assumptions:
            lines += ["", "## Assumptions", ""] + [f"- {a}" for a in bp.assumptions]
        if self.existing_repo and ws and (config("factory").get("quality") or {}).get("fresh_clone_check", True):
            from core import fresh_check
            fc = fresh_check.run(self, Path(ws))
            lines += ["", "## Fresh-clone check", "",
                      f"Cloned the final commit into an empty folder and ran install, database reset, build and tests: "
                      f"{'all OK' if fc.get('ok') else 'NOT all OK'}.", ""] + \
                [f"- {k}: {v}" for k, v in (fc.get("parts") or {}).items()] + \
                ([f"- error: {fc['error']}"] if fc.get("error") else [])
            self.state.extra["fresh_check"] = fc
        if self.existing_repo and ws:
            self.state.extra["summary_lines"] = len(lines)
            self.before_push(Path(ws))               # the trail (factory-logs/, FACTORY.md) is committed, pushed or not
            lines += self._push(Path(ws))
        self.doc("SUMMARY.md", "\n".join(lines) + "\n", "deliver")

    def _push(self, ws: Path) -> list[str]:
        """Existing repo: the work is on branch factory/<run>. With the run option push=yes it is pushed to the
        repo it came from (your fork on GitHub, or your local folder). Off by default: pushing is your call."""
        branch = self.state.extra.get("branch")
        out = ["", "## Branch", "", f"All changes are on branch `{branch}` in `{ws}`."]
        if not self.push_enabled():
            return out + ["Not pushed (start option push=yes pushes it to the source repo)."]
        from tools import git
        try:
            self.before_push(ws)
            ok, res = git.push_to(ws, branch)
        except Exception as e:                      # noqa: BLE001
            ok, res = False, str(e)
        url = ""
        if ok:                                   # a link to show the code: every change since the start, on GitHub
            remote = git._git(ws, "remote", "get-url", "origin", check=False).strip()
            m = re.match(r"(?:https://github\.com/|git@github\.com:)([^/]+/[^/]+?)(?:\.git)?/?$", remote)
            base = self.state.extra.get("base_sha") or "main"
            if m:
                url = f"https://github.com/{m.group(1)}/compare/{base}...{branch}"
                self.state.extra["compare_url"] = url
        self.log.emit("push", phase="deliver", branch=branch, ok=ok, output=res[-300:], url=url)
        return out + [f"Pushed to origin: {'yes' if ok else 'FAILED: ' + res[-200:]}"] + \
            (["", f"**See the code changes:** {url}"] if url else [])

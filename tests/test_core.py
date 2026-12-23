"""Tests for the core. Run: pytest -q"""
import pytest
import json
import os


os.environ["FACTORY_MOCK_LLM"] = "1"

from core import blueprint as bp_mod  # noqa: E402
from core.events import EventLog, read_events  # noqa: E402
from core.guard import Guard, error_hash  # noqa: E402
from core.metrics import compute  # noqa: E402
from core.settings import mask  # noqa: E402


def test_mask_hides_env_secrets(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "gsk_supersecretvalue123")
    assert "supersecret" not in mask("calling with gsk_supersecretvalue123 now")
    assert "***" in mask("Authorization: Bearer abcdefghijklmnop1234")


def test_events_are_appended_and_masked(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-verysecretkey")
    log = EventLog(tmp_path, "r-test")
    log.emit("llm_call", phase="plan", role="planner", model="x", prompt_tokens=10, completion_tokens=5,
             note="key sk-or-verysecretkey")
    log.emit("retry", phase="build", task=1, error_hash="abcd")
    ev = read_events(tmp_path)
    assert [e["seq"] for e in ev] == [1, 2]
    assert "verysecret" not in json.dumps(ev)
    # a new EventLog continues the sequence (resume)
    assert EventLog(tmp_path, "r-test").emit("human", action="stop")["seq"] == 3


def test_metrics_counts():
    ev = [
        {"ts": "2026-12-10T10:00:00.000Z", "type": "run_start", "data": {}, "phase": None, "task": None},
        {"ts": "2026-12-10T10:00:01.000Z", "type": "llm_call", "data": {"role": "planner", "model": "m",
         "prompt_tokens": 100, "completion_tokens": 50}, "phase": "plan", "task": None},
        {"ts": "2026-12-10T10:00:02.000Z", "type": "retry", "data": {"error_hash": "h1"}, "phase": "build", "task": 1},
        {"ts": "2026-12-10T10:00:03.000Z", "type": "retry", "data": {"error_hash": "h1"}, "phase": "build", "task": 1},
        {"ts": "2026-12-10T10:00:04.000Z", "type": "answer", "data": {}, "phase": None, "task": None},
        {"ts": "2026-12-10T10:00:05.000Z", "type": "override", "data": {}, "phase": None, "task": None},
        {"ts": "2026-12-10T10:01:00.000Z", "type": "run_end", "data": {"status": "done"}, "phase": None, "task": None},
    ]
    m = compute(ev)
    assert m["tokens"]["total"] == 150
    assert m["loops"]["retries"] == 2 and m["loops"]["repeated_errors"] == 1
    assert m["human_interventions"] == 1 and m["pre_run_overrides"] == 1
    assert m["time"]["elapsed_seconds"] == 60.0
    assert m["status"] == "done"


def test_guard_detects_repeated_error():
    g = Guard(run_minutes=1, run_tokens=10, task_attempts=3, same_error_limit=2)
    assert g.record_error(1, "AssertionError at line 12")[1] is False
    # same error with a different line number is the same loop
    assert g.record_error(1, "AssertionError at line 13")[1] is True
    assert error_hash("a 1") == error_hash("a 2")


def test_blueprint_rejects_unknown_stack_and_falls_back():
    bp, problems = bp_mod.resolve({"app_name": "x-app", "parts": [{"role": "backend", "stack": "cobol"}]},
                                  None, "x-app")
    assert problems and bp.parts[0].stack == "python-fastapi"


def test_blueprint_overrides_win_and_budget_capped():
    bp, problems = bp_mod.resolve(
        {"app_name": "todo-app", "parts": [{"role": "backend", "stack": "python-fastapi"}],
         "budgets": {"minutes": 500, "max_attempts": 9}},
        {"auth": "oidc"}, "todo-app")
    assert not problems and bp.auth == "oidc"
    from core.settings import config
    cap = config("factory")["budgets"]
    assert bp.budgets.minutes <= cap["run_minutes"] and bp.budgets.max_attempts <= cap["task_attempts"]


@pytest.mark.slow    # a whole mock factory run (~1-2 min)
def test_full_mock_run(tmp_path, monkeypatch):
    from core import settings
    from core.supervisor import Supervisor, create_run, run_dir_for
    settings.config.cache_clear()
    rid = create_run("Build a todo API", {"auth": "mock"})
    status = Supervisor(rid).run()
    rd = run_dir_for(rid)
    assert status == "done"
    for name in ["requirements.md", "design.md", "plan.md", "SUMMARY.md"]:
        assert (rd / "docs" / name).exists(), name
    m = json.loads((rd / "metrics.json").read_text())
    assert m["pre_run_overrides"] == 1
    # M1: the mock run builds the todo API: every task committed, all criteria covered, held-back tests pass
    assert m["tests"]["criteria_covered"] == m["tests"]["criteria_total"] == 5
    assert m["tests"]["held_back_passed"] == m["tests"]["held_back_total"] > 0
    state = json.loads((rd / "state.json").read_text())
    assert all(t["status"] == "done" and t["sha"] for t in state["tasks"])
    assert (rd / "blueprint.yaml").exists()


@pytest.mark.slow    # a whole mock factory run (~1-2 min)
def test_app_is_stopped_after_its_end_of_run_check(monkeypatch):
    """The runtime check still proves the app starts, but the app is not left running: "Run app" starts it."""
    import httpx

    from core import settings
    from core.supervisor import Supervisor, create_run, run_dir_for
    from tools import docker
    monkeypatch.setattr(docker, "available", lambda: False)        # the local check, as on a machine without Docker
    settings.config.cache_clear()
    rid = create_run("Build a todo API", None)
    assert Supervisor(rid).run() == "done"
    rd = run_dir_for(rid)
    health = [e["data"] for e in read_events(rd) if e["type"] == "health"]
    assert health and health[-1]["ok"] and health[-1]["url"]       # the check passed and is logged
    assert not list(rd.glob("app_*.pid")) and not list(rd.glob("app_*.json"))   # ... and the app was stopped
    try:
        up = httpx.get(health[-1]["url"], timeout=2).status_code < 500
    except httpx.HTTPError:
        up = False
    assert not up


def test_empty_env_key_is_filled_from_dotenv(tmp_path, monkeypatch):
    from core import settings
    env_file = tmp_path / ".env"
    env_file.write_text("GROQ_API_KEY=gsk_from_dotenv_123\n")
    monkeypatch.setattr(settings, "ROOT", tmp_path)
    monkeypatch.setenv("GROQ_API_KEY", "")                 # empty, as in a server started before the key was added
    settings.load_env()
    assert os.environ["GROQ_API_KEY"] == "gsk_from_dotenv_123"
    monkeypatch.setenv("GROQ_API_KEY", "gsk_real_env_456")  # a real value in the environment wins
    settings.load_env()
    assert os.environ["GROQ_API_KEY"] == "gsk_real_env_456"


def test_gateway_skips_provider_with_empty_key(tmp_path, monkeypatch):
    from llm import gateway
    monkeypatch.setenv("GROQ_API_KEY", "")
    base, key = gateway._provider("groq")
    assert key is None


def test_start_options_shape_the_blueprint_and_are_not_interventions():
    from core.blueprint import apply_options
    ai = {"app_name": "x-app", "parts": [{"role": "backend", "stack": "python-fastapi", "db": "sqlite"}], "auth": "mock"}
    out = apply_options(ai, {"frontend": "react-vite-ts", "database": "postgres", "auth": "oidc",
                             "minutes": "40", "backend": "auto"})
    roles = {p["role"]: p for p in out["parts"]}
    assert roles["backend"]["db"] == "postgres" and roles["frontend"]["stack"] == "react-vite-ts"
    assert out["auth"] == "oidc" and out["budgets"]["minutes"] == 40
    assert "Chosen by the user at start" in out["assumptions"][-1]
    assert apply_options(ai, {"backend": "auto", "auth": ""}) == ai


def test_run_options_counted_as_input():
    from core.metrics import compute
    ev = [{"ts": "2026-12-10T10:00:00.000Z", "type": "run_option", "data": {"key": "auth"}, "phase": None, "task": None}]
    m = compute(ev)
    assert m["start_options"] == 1 and m["human_interventions"] == 0


def test_builder_success_detection_does_not_fall_back_after_applied_edit(monkeypatch, tmp_path):
    from agents import builder
    from core.events import EventLog
    monkeypatch.setenv("FACTORY_MOCK_LLM", "0")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_key_123")
    monkeypatch.setattr(builder.shutil, "which", lambda _: "aider")
    calls = []

    def fake_run(cmd, cwd, aider_env, timeout=600, **k):
        calls.append(cmd[2])
        return "Applied edit to app/x.py\nTokens: 3.4k sent, 265 received.", 1, False
    monkeypatch.setattr(builder, "run_aider", fake_run)
    ok, out = builder.build_task(tmp_path, {"id": 1, "title": "t"}, [], "", None, [],
                                 log=EventLog(tmp_path, "r-x"), attempt=1)
    assert ok and len(calls) == 1          # exit code 1 but edits applied: no second model


def test_state_save_retries_when_windows_blocks_the_replace(tmp_path, monkeypatch):
    """Windows: os.replace fails while another program has state.json open (crashed a rehearsal on 11 Dec)."""
    import os as _os

    from core import state as st
    real, calls = _os.replace, {"n": 0}

    def flaky(a, b):
        calls["n"] += 1
        if calls["n"] < 3:
            raise PermissionError(5, "Access is denied")
        return real(a, b)
    monkeypatch.setattr(st.os, "replace", flaky)
    st.save(tmp_path, st.RunState(run_id="r-x"))
    assert calls["n"] == 3 and st.load(tmp_path).run_id == "r-x"


def test_quota_counts_only_the_key_set_now(tmp_path, monkeypatch):
    import json as _json
    from datetime import datetime, timezone

    from core import quota
    from llm.gateway import key_id
    monkeypatch.setenv("GROQ_API_KEY", "gsk_new_key_for_test")
    rd = tmp_path / "runs" / "r-1"
    rd.mkdir(parents=True)
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "000Z"
    ev = [{"type": "llm_call", "ts": ts, "data": {"model": "groq:openai/gpt-oss-120b", "key_id": k,
                                                    "prompt_tokens": n, "completion_tokens": 0}}
          for k, n in ((key_id("groq:openai/gpt-oss-120b"), 1000), ("oldkey12", 50000), (None, 7000))]
    (rd / "events.jsonl").write_text("\n".join(_json.dumps(e) for e in ev))
    monkeypatch.setattr(quota, "ROOT", tmp_path)
    monkeypatch.setattr(quota, "config", lambda name: {"factory": {"paths": {"runs": "runs"}},
                                                        "models": {"limits": {}, "chains": {}}}[name])
    u = quota.usage()
    assert u["models"]["groq:openai/gpt-oss-120b"]["tokens_24h"] == 1000
    assert u["other_keys_tokens"] == 57000

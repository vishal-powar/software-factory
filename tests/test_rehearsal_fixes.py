"""Fixes from the rehearsal run r-20261211-150844-40e3 (11 Dec)."""
import json
from datetime import datetime, timedelta, timezone


def _ev(t, sec, **data):
    ts = (datetime(2026, 12, 11, 15, 0, tzinfo=timezone.utc) + timedelta(seconds=sec)).strftime("%Y-%m-%dT%H:%M:%S.%f") + "Z"
    return {"type": t, "ts": ts, "data": data}


def test_metrics_add_up_parts_and_count_working_time():
    from core.metrics import compute
    ev = [_ev("run_start", 0), _ev("test_result", 100, final=True, part="backend", passed=15, total=15,
                                     criteria_total=13, uncovered=["AC-8", "AC-9", "AC-13"]),
          _ev("test_result", 110, held_back=True, part="backend", passed=5, total=5),
          _ev("test_result", 120, final=True, part="frontend", passed=6, total=6, criteria_total=13,
              uncovered=["AC-1", "AC-13"]),
          _ev("test_result", 130, held_back=True, part="frontend", passed=4, total=4),
          _ev("run_end", 260), _ev("run_start", 340), _ev("run_end", 630)]
    m = compute(ev)
    assert (m["tests"]["passed"], m["tests"]["total"]) == (21, 21)
    assert m["tests"]["criteria_covered"] == 12                        # only AC-13 is uncovered in both parts
    assert (m["tests"]["held_back_passed"], m["tests"]["held_back_total"]) == (9, 9)
    assert m["time"]["active_seconds"] == 550 and m["time"]["elapsed_seconds"] == 630


def test_report_markdown_renders_without_any_package():
    from control.mdhtml import to_html
    h = to_html("# Run\n\n| a | b |\n| --- | --- |\n| 1 | **x** |\n\n- `r-1`\n- two\n\n```\nstatus\n```\n> quote")
    assert "<h1>Run</h1>" in h and "<td><b>x</b></td>" in h and "<li><code>r-1</code></li>" in h
    assert "<pre><code>status</code></pre>" in h and "<blockquote>" in h


def test_gateway_retries_without_json_mode_after_groq_json_validate_failed(monkeypatch, tmp_path):
    import httpx

    from core.events import EventLog
    from llm import gateway
    monkeypatch.setenv("FACTORY_MOCK_LLM", "0")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    calls = []

    def fake_post(url, json=None, headers=None, timeout=None):
        calls.append(json)
        req = httpx.Request("POST", url)
        if "response_format" in json:
            return httpx.Response(400, text='{"error":{"code":"json_validate_failed"}}', request=req)
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"approve": true}'}}],
                                         "usage": {"prompt_tokens": 5, "completion_tokens": 3}}, request=req)
    monkeypatch.setattr(gateway.httpx, "post", fake_post)
    monkeypatch.setattr(gateway, "config", lambda name: {"models": {
        "chains": {"review": ["groq:openai/gpt-oss-20b"]}, "gateway": {},
        "providers": {"groq": {"base_url": "https://api.groq.com/openai/v1", "key_env": "GROQ_API_KEY"}}}}[name])
    out = gateway.call_model("review", [{"role": "user", "content": "x"}], log=EventLog(tmp_path, "r"),
                             agent="reviewer", json_mode=True)
    assert out == '{"approve": true}' and "response_format" in calls[0] and "response_format" not in calls[1]


def test_change_task_may_update_earlier_factory_tests_of_the_same_files(monkeypatch):
    import os
    os.environ["FACTORY_MOCK_LLM"] = "1"
    from core import changes
    from core import state as st
    from core.supervisor import Supervisor, create_run, run_dir_for
    rid = create_run("shop", None)
    rd = run_dir_for(rid)
    (rd / "docs" / "requirements.json").write_text(json.dumps({"criteria": [{"id": "AC-9", "text": "badge"}]}))
    sup = Supervisor(rid)
    sup.state.phases_done = ["intake", "requirements", "architecture", "scaffold", "plan"]
    sup.state.extra.update(parts={"frontend": "existing"},
                           test_files={"2": ["src/components/task_2.test.jsx"]})
    sup.state.tasks = [st.Task(id=2, title="badges", part="frontend", status="done", criteria=["AC-9"],
                               files=["src/components/ProductList.jsx"])]
    sup.save()
    monkeypatch.setattr(changes, "run_agent", lambda *a, **k: {
        "new_criteria": [{"id": "N1", "text": "hide stock 0 by default"}], "replaced": ["AC-9"],
        "ops": [{"op": "add", "title": "Show out of stock checkbox", "part": "frontend", "criteria": ["N1"],
                 "files": ["src/components/ProductList.jsx"]}]})
    changes.submit(rd, "hide out of stock")
    changes.apply_pending(sup)
    new = sup.state.tasks[-1]
    assert new.update_tests == ["src/components/task_2.test.jsx"]


def test_ui_skills_pick_framework_and_patterns():
    from core import repo
    s = repo.ui_skills({"framework": "react"}, "Add search box and stock badges")
    assert "UI quality" in s and "React:" in s and "Pattern: search" in s and "Pattern: status badge" in s
    assert "Angular:" not in repo.ui_skills({"framework": "react"}, "x")

"""P1.2: a size limit met during an attempt is not the end of the task. Groq's output-per-minute refusal passes within a
minute and teaches no size; a reply that was all thinking is no answer; when the models left cannot hold the prompt, the
region edit takes over in the same attempt."""
import httpx
import pytest

from agents import builder, region_edit
from core import build_loop, guards
from core.settings import config
from llm import gateway
from tests.test_budget import _repo, limits  # noqa: F401 - a fixture
from tests.test_fixes_13dec import _Log

OUTPUT = ("RateLimitError: Request too large for model `m` on output tokens per minute (OTPM): Limit 1000, \nRequested "
          "2000. The request's expected output tokens exceed the enforced limit")
TOTAL = "RateLimitError: Request too large for model `m` on tokens per minute (TPM): Limit 2000, Requested 5000."
THOUGHT = "Model m has hit a token limit!\nInput tokens: ~3,000 of 131,072\nOutput tokens: ~0 of 0 -- possibly exceeded"


@pytest.fixture
def fresh(monkeypatch):
    for name in ("_slow", "_reply", "_recent"):
        monkeypatch.setattr(guards, name, {})


def test_an_output_limit_passes_and_teaches_no_size(limits, fresh, monkeypatch):  # noqa: F811
    room = guards.room("a:8k", 2000)
    assert guards.note_too_large("a:8k", OUTPUT, 6000, 2000)
    assert guards.room("a:8k", 2000) == room and guards._ratio == [1.0]       # it was dropped for the rest of the run
    assert guards.demote_slow(["a:8k", "b:8k"]) == ["b:8k", "a:8k"]
    import time
    later = time.time() + 61
    monkeypatch.setattr(time, "time", lambda: later)
    assert guards.demote_slow(["a:8k", "b:8k"]) == ["a:8k", "b:8k"]


def test_a_busy_minute_does_not_shorten_a_slow_models_time(fresh):
    guards.note_slow("a:x")
    until = guards._slow["a:x"]
    guards.note_slow("a:x", 1)
    assert guards._slow["a:x"] == until


def _build(monkeypatch, tmp_path, chain, answers, page_kb=1, files=None):
    """(ok, output, models Aider called, region edits, log) of one attempt; answers: Aider's output per call."""
    sections, own, reads = _repo(tmp_path, page_kb=page_kb)
    monkeypatch.setitem(config("models")["chains"], config("agents")["builder"]["model_chain"], chain)
    for e in chain:
        monkeypatch.setitem(config("models")["providers"], e.split(":")[0], {"base_url": "http://localhost:1"})
    monkeypatch.setitem(config("agents")["builder"], "max_output_tokens", 1000)
    monkeypatch.setattr(builder, "mock_llm", lambda: False)
    monkeypatch.setattr(builder.shutil, "which", lambda name: "aider")
    monkeypatch.setattr(guards, "pace", lambda *a, **k: 0.0)
    monkeypatch.setattr("core.trail.save_prompt", lambda *a, **k: None)
    left, called, regions = iter(answers), [], []

    def aider(cmd, *a, **k):
        called.append(cmd[cmd.index("--model") + 1])
        return next(left), 0, False
    monkeypatch.setattr(builder, "run_aider", aider)
    monkeypatch.setattr(region_edit, "run", lambda *a, **k: regions.append(k) or (True, "Applied edit by region"))
    log = _Log()
    ok, out = builder.build_task(tmp_path, {"id": 1, "title": "Add a tab"}, [], sections, None, files or own, log=log,
                                 attempt=1, existing_repo=True, read_files=reads)
    return ok, out, called, regions, log


def test_a_limit_learned_in_the_attempt_leads_to_the_region_edit(limits, fresh, monkeypatch, tmp_path):  # noqa: F811
    ok, out, called, regions, _ = _build(monkeypatch, tmp_path, ["a:8k"], [TOTAL], page_kb=5)
    assert ok and "by region" in out and len(called) == 1 and len(regions) == 1


def test_a_reply_that_was_all_thinking_then_no_room_leads_to_the_region_edit(limits, fresh, monkeypatch, tmp_path):  # noqa: F811
    # rerun 309a task 1, try 3: the reply room grew, no model had room left, "stuck"
    ok, _, called, regions, log = _build(monkeypatch, tmp_path, ["a:4k", "b:4k"], [THOUGHT, THOUGHT], page_kb=3.5)
    assert ok and len(called) == 1 and len(regions) == 1
    assert any("thinking" in str(e) for e in log.events)


def test_an_output_limit_alone_goes_to_the_next_model(limits, fresh, monkeypatch, tmp_path):  # noqa: F811
    ok, _, called, regions, _ = _build(monkeypatch, tmp_path, ["a:8k", "b:8k"],
                                       [OUTPUT, "Applied edit to x\nTokens: 3.0k sent, 200 received."])
    assert ok and len(called) == 2 and regions == []


def test_nothing_to_edit_by_region_says_that_no_model_fits(limits, fresh, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(region_edit, "possible", lambda *a: False)
    ok, out, _, regions, _ = _build(monkeypatch, tmp_path, ["a:4k", "b:4k"], [THOUGHT], page_kb=3.5)
    assert not ok and regions == [] and out                        # never an empty reason


def test_the_retry_is_told_that_thinking_used_the_reply():
    said = build_loop._no_edit_feedback(THOUGHT, None)
    assert "thinking" in said and "cut off" not in said
    assert "cut off" in build_loop._no_edit_feedback(THOUGHT.replace("~0", "~1,883"), None)


def _call(monkeypatch, replies, max_tokens):
    """What call_model returns when the API answers with these (text, completion tokens); and each request's max_tokens."""
    monkeypatch.setitem(config("models")["chains"], "c", ["a:8k", "b:8k"])
    monkeypatch.setattr(gateway, "mock_llm", lambda: False)
    monkeypatch.setattr(gateway, "_provider", lambda p: ("http://localhost:1", "k"))
    monkeypatch.setattr(gateway, "key_id", lambda e: "x")
    monkeypatch.setattr(guards, "pace", lambda *a, **k: 0.0)
    monkeypatch.setattr("core.trail.save_prompt", lambda *a, **k: None)
    left, asked = iter(replies), []

    def post(url, json, **k):
        asked.append(json.get("max_tokens"))
        text, n = next(left)
        return httpx.Response(200, request=httpx.Request("POST", url), json={
            "choices": [{"message": {"content": text}}], "usage": {"prompt_tokens": 10, "completion_tokens": n}})
    monkeypatch.setattr(gateway.httpx, "post", post)
    return gateway.call_model("c", [{"role": "user", "content": "hi"}], log=_Log(), agent="builder",
                              max_tokens=max_tokens), asked


def test_a_reply_that_was_all_thinking_is_no_answer(limits, fresh, monkeypatch):  # noqa: F811
    text, asked = _call(monkeypatch, [("", 1000), ("done", 20)], 1000)
    assert text == "done" and asked == [1000, 1500]                 # the next model gets more room to answer


def test_a_short_question_does_not_grow_the_builders_reply(limits, fresh, monkeypatch):  # noqa: F811
    monkeypatch.setattr(guards, "limits_of", lambda e: {"tpm": 8000, "reply": 3000})
    text, _ = _call(monkeypatch, [("", 600), ("done", 20)], 600)
    assert text == "done" and guards.reply_tokens("a:8k", 2000) == 3000


def test_all_thinking_everywhere_says_so(limits, fresh, monkeypatch):  # noqa: F811
    with pytest.raises(gateway.AllModelsFailed, match="thinking"):
        _call(monkeypatch, [("", 1000), ("  ", 1500)], 1000)

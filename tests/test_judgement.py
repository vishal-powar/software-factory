"""Judgement: unclear points are decided on purpose (default) or asked, and always written down."""
import os

os.environ["FACTORY_MOCK_LLM"] = "1"


def _sup():
    from core.supervisor import Supervisor, create_run
    return Supervisor(create_run("Build a todo API.", None))


def test_decides_on_purpose_and_writes_it_down():
    sup = _sup()
    r = {"criteria": [{"id": "AC-1", "text": "x"}],
         "open_questions": [{"question": "Count done todos?", "options": ["yes", "no"], "default": "no", "why": "w"}]}
    out = sup._judge_open_questions(r)
    assert any(a.startswith("Unclear: Count done todos? -> no (decided on purpose") for a in out["assumptions"])
    assert len(out["criteria"]) == 1


def test_asks_and_uses_the_answer(monkeypatch):
    from core import questions
    from core.settings import config
    sup = _sup()
    cfg = config("factory")
    monkeypatch.setitem(cfg, "questions", {"mode": "ask", "wait_seconds": 1})
    monkeypatch.setattr(questions, "ask", lambda *a, **k: "yes")
    out = sup._judge_open_questions({"criteria": [{"id": "AC-1", "text": "x"}],
                                     "open_questions": [{"question": "Count done todos?", "default": "no"}]})
    assert any("-> yes (answered by a person" in a for a in out["assumptions"])
    assert out["criteria"][-1]["text"] == "Count done todos? -> yes"

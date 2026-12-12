from core import guards


def test_unlimited_model_keeps_its_place(monkeypatch):
    tpm = {"groq:a": 8000, "groq:b": 8000}
    monkeypatch.setattr(guards, "tpm_of", lambda e: tpm.get(e))
    busy = {"groq:a": 30.0, "groq:b": 20.0}
    monkeypatch.setattr(guards, "wait_needed", lambda e, est, t: busy.get(e, 0.0))
    # both Groq models busy: the shared model (no limit) must NOT jump ahead; the sooner-free Groq one goes first
    assert guards.order_by_room(["groq:a", "groq:b", "event:x"], 9000) == ["groq:b", "groq:a", "event:x"]


def test_model_with_room_still_goes_first(monkeypatch):
    monkeypatch.setattr(guards, "tpm_of", lambda e: 8000)
    monkeypatch.setattr(guards, "wait_needed", lambda e, est, t: {"groq:a": 30.0}.get(e, 0.0))
    assert guards.order_by_room(["groq:a", "groq:b"], 5000) == ["groq:b", "groq:a"]

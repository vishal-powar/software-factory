from core import guards


def test_rejected_model_is_skipped_for_prompts_that_size(monkeypatch):
    monkeypatch.setattr(guards, "_too_large", {})
    monkeypatch.setattr(guards, "_ratio", [1.0])
    monkeypatch.setattr(guards, "tpm_of", lambda e: 8000)
    monkeypatch.setattr(guards, "itpm_of", lambda e: None)
    assert guards.fits("groq:q", 7600)
    out = "RateLimitError ... (ITPM): Limit 7000, Requested 14254, please reduce your message size"
    assert guards.note_too_large("groq:q", out, 7600)
    assert not guards.fits("groq:q", 7600)          # 7600 x 1.88 > 7000
    assert not guards.fits("groq:other", 7600)      # the learned undercount applies to every model (8000 limit)
    assert guards.fits("groq:other", 3000)


def test_unlimited_model_always_fits(monkeypatch):
    monkeypatch.setattr(guards, "tpm_of", lambda e: None)
    monkeypatch.setattr(guards, "itpm_of", lambda e: None)
    assert guards.fits("event:x", 50000)

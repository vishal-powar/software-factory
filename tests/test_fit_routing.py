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


# ---------------------------------------------------------------- fail fast on "too large" (improvement 1)
import sys
import time

from agents import builder

_FAKE_AIDER = r'''
import sys, time
print("Aider v0.0 fake", flush=True)
print(sys.argv[1], flush=True)
print("Retrying in 0.2 seconds...", flush=True)
time.sleep(60)
print("gave up", flush=True)
'''


def _fake(tmp_path, line):
    f = tmp_path / "fake_aider.py"
    f.write_text(_FAKE_AIDER, encoding="utf-8")
    return [sys.executable, str(f), line]


def test_too_large_rejection_stops_aider_at_once(tmp_path, monkeypatch):
    from core import guards
    monkeypatch.setattr(guards, "_too_large", {})
    monkeypatch.setattr(guards, "_ratio", [1.0])
    line = ("litellm.RateLimitError: GroqException - Request too large for model `qwen/x` on tokens per minute "
            "(TPM): Limit 7000, Requested 14254, please reduce your message size and try again.")
    t0 = time.monotonic()
    out, code, cut = builder.run_aider(_fake(tmp_path, line), tmp_path, dict(__import__("os").environ), timeout=120)
    assert cut and code == -1
    assert time.monotonic() - t0 < 15                     # not the 60 s the fake (and Aider) would wait
    assert "Limit 7000, Requested 14254" in out and "gave up" not in out
    assert guards.note_too_large("groq:fake", out, 7000)  # the builder still learns the limit from the output


def test_ordinary_rate_limit_is_left_to_aider(tmp_path):
    line = "RateLimitError: Rate limit reached on tokens per minute (TPM): Limit 8000, Used 6000, Requested 3000."
    out, code, cut = builder.run_aider(_fake(tmp_path, line), tmp_path, dict(__import__("os").environ), timeout=3)
    assert not cut and code == -1 and "timed out" in out    # waiting can help here: no early stop


def test_too_large_line_detection():
    assert builder._too_large_line("Limit 7000, Requested 14254")
    assert builder._too_large_line("Error code: 413 - Request too large for model")
    assert not builder._too_large_line("Limit 8000, Requested 3000")
    assert not builder._too_large_line("Limit 8000, Used 7000, Requested 3000")
    assert not builder._too_large_line("Applied edit to app/x.py")

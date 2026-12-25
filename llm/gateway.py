"""The one door to every AI model: call_model().

What it does for every call:
- tries the models of a chain (config/models.yaml) left to right;
- on HTTP 429 waits for the `retry-after` header (capped), then retries;
- after `max_failures_per_model` failures moves to the next model (a "fallback" event);
- records tokens, model and latency as an "llm_call" event (this feeds the token metrics);
- never logs keys (EventLog masks them).

Mock mode (FACTORY_MOCK_LLM=1): returns canned replies from llm/mock/<agent>.json, so the
whole factory can be tested without network or keys.

All providers speak the OpenAI chat-completions format, so one HTTP client works for all.
"""
from __future__ import annotations

import json
import time

import httpx

from core.events import EventLog
from core.settings import ROOT, config, env, mock_llm


class AllModelsFailed(RuntimeError):
    pass


def key_id(entry: str) -> str | None:
    """A short fingerprint of the API key used for `provider:model` (never the key itself), so usage can be
    counted per key: `factory.py quota` only counts calls made with the key that is set now."""
    import hashlib
    provider = entry.split(":", 1)[0]
    p = config("models")["providers"].get(provider) or {}
    key = env(p["key_env"]) if p.get("key_env") else None
    return hashlib.sha256(key.encode()).hexdigest()[:8] if key else None


def provider_endpoint(name: str) -> tuple[str, str | None]:
    """Public alias used by the builder (Aider needs the same base URL and key)."""
    return _provider(name)


def _provider(name: str) -> tuple[str, str | None]:
    p = config("models")["providers"][name]
    base = p["base_url"]
    if p.get("base_url_env") and env(p["base_url_env"]):
        base = env(p["base_url_env"]).rstrip("/")
        if p.get("append_v1", True) and not base.endswith("/v1"):
            base += "/v1"
    key = (env(p["key_env"]) or None) if p.get("key_env") else "ollama"   # empty key = no key
    return base, key


def _split(entry: str) -> tuple[str, str]:
    provider, model = entry.split(":", 1)
    return provider, model


def _mock_reply(agent: str, task: int | None = None) -> str:
    per_task = ROOT / "llm" / "mock" / agent / f"{task}.json"        # e.g. llm/mock/test_writer/2.json
    if task is not None and per_task.exists():
        return per_task.read_text(encoding="utf-8")
    path = ROOT / "llm" / "mock" / f"{agent}.json"
    if path.exists():
        return path.read_text(encoding="utf-8")
    return json.dumps({"note": f"no mock reply for agent '{agent}'"})


def call_model(chain: str, messages: list[dict], *, log: EventLog, agent: str,
               phase: str | None = None, task: int | None = None,
               temperature: float = 0.1, json_mode: bool = False, max_tokens: int | None = None) -> str:
    gw = config("models").get("gateway", {})
    if mock_llm():
        text = _mock_reply(agent, task)
        prompt_chars = sum(len(m.get("content", "")) for m in messages)
        log.emit("llm_call", phase=phase, task=task, role=agent, chain=chain, model="mock",
                 prompt_tokens=prompt_chars // 4, completion_tokens=len(text) // 4, latency_ms=1)
        from core.trail import save_prompt
        save_prompt(log, agent, task, "mock", messages, text)
        return text

    entries = config("models")["chains"][chain]
    from core import guards as _g
    est0 = sum(len(str(m.get("content", ""))) for m in messages) // 4 + (max_tokens or 1500)
    entries = _g.demote_slow(_g.order_by_room(entries, est0))  # room this minute first; slow models last
    # skip models this request cannot fit (their per-request limit, or one the API stated before): calling them only
    # earns a "Request too large" after retries (same rule as the builder, agents/builder.py)
    for e in [e for e in entries if _g.exhausted(e)]:
        log.emit("fallback", phase=phase, task=task, role=agent, skipped=e, reason="daily limit used up until reset")
        entries = [x for x in entries if x != e]
    too_big = [e for e in entries if not _g.fits(e, est0, max_tokens or 0)]
    for e in too_big:
        log.emit("fallback", phase=phase, task=task, role=agent, skipped=e,
                 reason=f"request too large for this model's per-minute limit (~{est0} tokens estimated)")
    entries = [e for e in entries if e not in too_big]
    if not entries:
        raise AllModelsFailed(f"all models in chain '{chain}' failed: the request (~{est0} tokens) is larger than "
                              f"every model's per-request limit")
    last_error, more = "", 0         # more: the reply size to ask for after a model spent its whole reply on thinking
    for i, entry in enumerate(entries):
        if more and _g.fits(entry, est0 - (max_tokens or 0) + more, more):
            max_tokens, est0, more = more, est0 - (max_tokens or 0) + more, 0
        provider, model = _split(entry)
        base, key = _provider(provider)
        if provider == "ollama":
            from agents.builder import ollama_running
            if not ollama_running():
                last_error = "Ollama is not running on this machine"
                log.emit("fallback", phase=phase, task=task, role=agent, skipped=entry, reason=last_error)
                continue
        if key is None:
            last_error = f"{provider}: no API key set (add {config('models')['providers'][provider]['key_env']} to .env)"
            log.emit("fallback", phase=phase, task=task, role=agent, skipped=entry, reason=last_error)
            continue
        failures = 0
        while failures < gw.get("max_failures_per_model", 2):
            body = {"model": model, "messages": messages, "temperature": temperature}
            # the model's own request fields (models.yaml limits: params), e.g. a reasoning model's low effort, or
            # the reasoning can use the whole budget and leave no answer
            body.update(_g.limits_of(entry).get("params") or {})
            if json_mode:
                body["response_format"] = {"type": "json_object"}
            if max_tokens:                   # the reply counts against the same per-minute limit as the prompt
                body["max_tokens"] = max_tokens
            from core import guards
            est = sum(len(str(m.get("content", ""))) for m in messages) // 4 + (max_tokens or 1500)
            guards.pace(entry, est, guards.tpm_of(entry), log=log)
            t0 = time.monotonic()
            try:
                r = httpx.post(f"{base}/chat/completions", json=body,
                               headers={"Authorization": f"Bearer {key}"},
                               timeout=gw.get("timeout_seconds", 120))
                if r.status_code in (413, 429) and "too large" in r.text.lower():
                    # the request can never fit this model: learn its limit and move on at once, no waiting
                    guards.note_too_large(entry, r.text, est)
                    last_error = f"{entry}: HTTP {r.status_code}: {r.text[:300]}"
                    failures = 99
                    break
                if r.status_code == 429 and guards.note_daily_limit(entry, r.text):
                    last_error = f"{entry}: daily limit reached: {r.text[:200]}"
                    failures = 99                  # used up for hours: the next model, not a wait
                    break
                if r.status_code == 429:
                    wait = min(float(r.headers.get("retry-after", "5") or 5), gw.get("max_backoff_seconds", 30))
                    log.emit("rate_limit", phase=phase, task=task, role=agent, model=entry, wait_s=wait)
                    failures += 1
                    time.sleep(wait)
                    continue
                if r.status_code >= 400 and json_mode and ("response_format" in r.text
                                                           or "json_validate_failed" in r.text):
                    # the model rejects json mode, or (Groq) its reply was not valid JSON: retry without json mode
                    # and let extract_json find the object (rehearsal 11 Dec: 400 on gpt-oss-20b)
                    json_mode = False
                    continue
                if 400 <= r.status_code < 500:
                    last_error = f"{entry}: HTTP {r.status_code}: {r.text[:300]}"
                    failures = 99                  # a request the model refuses: no point repeating it
                    break
                r.raise_for_status()
                data = r.json()
                usage = data.get("usage") or {}
                text = data["choices"][0]["message"]["content"] or ""
                guards.record(entry, (usage.get("prompt_tokens") or 0) + (usage.get("completion_tokens") or 0))
                log.emit("llm_call", phase=phase, task=task, role=agent, chain=chain, model=entry,
                         key_id=key_id(entry), prompt_tokens=usage.get("prompt_tokens", 0),
                         completion_tokens=usage.get("completion_tokens", 0),
                         latency_ms=int((time.monotonic() - t0) * 1000))
                from core.trail import save_prompt
                save_prompt(log, agent, task, entry, messages, text)
                if max_tokens and not text.strip() and (usage.get("completion_tokens") or 0) >= max_tokens * 0.9:
                    # an empty reply is no answer: the next model, with more room to think and still answer
                    last_error = f"{entry}: thinking used the whole reply ({max_tokens} tokens), no answer"
                    more = max_tokens * 3 // 2
                    break
                return text
            except httpx.TimeoutException as e:
                # a hanging model: a second try would hang as long again; next model now, this one goes last
                guards.note_slow(entry)
                last_error = f"{entry}: timed out after {gw.get('timeout_seconds', 120)} s ({e})"
                failures = 99
            except (httpx.HTTPError, KeyError, ValueError) as e:
                failures += 1
                last_error = f"{entry}: {e}"
                time.sleep(min(2 ** failures, 10))
        if i + 1 < len(entries):
            log.emit("fallback", phase=phase, task=task, role=agent, frm=entry, to=entries[i + 1],
                     reason=last_error[-300:])
    raise AllModelsFailed(f"all models in chain '{chain}' failed: {last_error[-500:]}")


def extract_json(text: str) -> dict:
    """Pull the first {...} object out of a model reply (weak models add prose or ``` fences)."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object in reply")
    return json.loads(text[start:end + 1])


def check_model(entry: str) -> tuple[bool, str]:
    """Send a tiny request to one "provider:model" entry. Returns (ok, detail). Used by `factory.py models`."""
    provider, model = _split(entry)
    base, key = _provider(provider)
    if key is None:
        return False, f"no key ({config('models')['providers'][provider]['key_env']} missing in .env)"
    t0 = time.monotonic()
    try:
        r = httpx.post(f"{base}/chat/completions", headers={"Authorization": f"Bearer {key}"}, timeout=60,
                       json={"model": model, "max_tokens": 5,
                             "messages": [{"role": "user", "content": "Reply with the single word OK."}]})
    except httpx.HTTPError as e:
        return False, f"cannot connect: {str(e)[:120]}"
    ms = int((time.monotonic() - t0) * 1000)
    if r.status_code == 200:
        return True, f"ok in {ms} ms"
    msg = r.text[:200].replace("\n", " ")
    return False, f"HTTP {r.status_code}: {msg}"


def live_limits(entry: str) -> dict:
    """One 1-token call; returns Groq's rate-limit headers (requests left today, reset time).
    Groq's token headers describe the per-minute limit, so daily tokens come from core/quota.py instead."""
    provider, model = _split(entry)
    base, key = _provider(provider)
    if key is None:
        return {"error": "no key"}
    try:
        r = httpx.post(f"{base}/chat/completions", headers={"Authorization": f"Bearer {key}"}, timeout=60,
                       json={"model": model, "max_tokens": 1, "messages": [{"role": "user", "content": "1"}]})
    except httpx.HTTPError as e:
        return {"error": str(e)[:100]}
    h = r.headers
    return {"status": r.status_code,
            "requests_left_today": h.get("x-ratelimit-remaining-requests"),
            "requests_reset_in": h.get("x-ratelimit-reset-requests"),
            "retry_after": h.get("retry-after")}


def provider_health() -> dict:
    """Which providers have a key configured. Never returns the key itself."""
    out = {}
    used = {e.split(":", 1)[0] for chain in config("models")["chains"].values() for e in chain}
    for name, p in config("models")["providers"].items():
        if name not in used:
            continue                         # a provider no chain uses
        out[name] = bool(env(p["key_env"])) if p.get("key_env") else True
    return out

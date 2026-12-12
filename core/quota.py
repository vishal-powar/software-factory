"""How much of each model's free daily budget this machine has used. Reads runs/*/events.jsonl only:
no model call, no tokens. Groq does not say whether "per day" means since midnight UTC or the last
24 hours, so both windows are shown; plan with the larger number.

Only runs on this machine are counted. A teammate using the same Groq account is not visible here;
`factory.py quota --live` asks Groq for the requests left (one 1-token call per model).
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from core.settings import ROOT, config
from llm.gateway import key_id


def _ts(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)


def usage(now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    last24 = now - timedelta(hours=24)
    out: dict[str, dict] = {}
    runs: list[tuple[datetime, int]] = []           # (end time, tokens) of finished real runs
    other_keys = 0                                   # tokens spent with other keys: not counted
    runs_dir = ROOT / config("factory")["paths"]["runs"]
    for f in sorted(Path(runs_dir).glob("*/events.jsonl")):
        if f.stat().st_mtime < (now - timedelta(days=2)).timestamp():
            continue                                 # too old to matter: skip reading it
        run_tokens, end = 0, None
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            if e.get("type") == "run_end":
                end = _ts(e["ts"])
            if e.get("type") != "llm_call":
                continue
            d = e.get("data") or {}
            model = d.get("model") or ""
            if model in ("", "mock") or model.startswith("ollama:"):
                continue                             # mock and local models have no quota
            if d.get("key_id") != key_id(model):
                other_keys += (d.get("prompt_tokens") or 0) + (d.get("completion_tokens") or 0)
                continue                             # made with another API key (or before keys were tracked)
            t = (d.get("prompt_tokens") or 0) + (d.get("completion_tokens") or 0)
            run_tokens += t
            ts = _ts(e["ts"])
            m = out.setdefault(model, {"tokens_24h": 0, "requests_24h": 0, "tokens_today_utc": 0,
                                       "requests_today_utc": 0})
            if ts >= last24:
                m["tokens_24h"] += t
                m["requests_24h"] += 1
            if ts >= day_start:
                m["tokens_today_utc"] += t
                m["requests_today_utc"] += 1
        if end and run_tokens:
            runs.append((end, run_tokens))
    limits = config("models").get("limits", {})
    for model, lim in limits.items():
        m = out.setdefault(model, {"tokens_24h": 0, "requests_24h": 0, "tokens_today_utc": 0,
                                   "requests_today_utc": 0})
        used = max(m["tokens_24h"], m["tokens_today_utc"])
        m["tpd"] = lim.get("tpd")
        m["tokens_left"] = max(0, lim["tpd"] - used) if lim.get("tpd") else None
    last = max(runs)[1] if runs else None
    mins = int((day_start + timedelta(days=1) - now).total_seconds() // 60)
    return {"models": out, "last_run_tokens": last, "utc_midnight_in": f"{mins // 60}h {mins % 60:02d}m",
            "other_keys_tokens": other_keys}


def runs_left(u: dict) -> float | None:
    """Rough number of full runs left, assuming the next run costs what the last one did,
    spread over the chain models (the factory moves to the next model when one is busy or used up)."""
    # a small or broken last run would make the estimate silly (e.g. "50 runs left"): never assume less than
    # a typical real run (quota.typical_run_tokens in config/models.yaml)
    typical = int((config("models").get("quota") or {}).get("typical_run_tokens", 150000))
    size = max(u["last_run_tokens"] or 0, typical)
    chains = config("models")["chains"]
    building = {e for c in ("planner", "coder") for e in chains.get(c, [])}   # models a build spends on
    left = sum(m["tokens_left"] or 0 for k, m in u["models"].items() if m.get("tpd") and k in building)
    return round(left / size, 1)

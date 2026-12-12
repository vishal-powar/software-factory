"""Factory Floor client: send one event to the organizers' Floor screen (reporting guide, 12 Dec 2026).

    post_event("heartbeat", stage="build", status="working", now="...")

Endpoint: POST http://SERVER:8787/v1/events, "Authorization: Bearer <team token>", JSON body (max 32 KB),
30 messages a minute per team. FLOOR_URL and FLOOR_TOKEN come from .env; FLOOR_URL may be the full endpoint or
just http://SERVER:8787 (then /v1/events is added). With no FLOOR_URL it does nothing.

Contract: never raises, 5 s timeout. Returns True when the Floor accepted it (202), else False.
"""
from __future__ import annotations

import logging
from typing import Any
from urllib.parse import urlparse

import httpx

from core.settings import env, load_env, mask

TIMEOUT_S = 5.0
PATH = "/v1/events"
log = logging.getLogger("factory.floor")


def endpoint() -> str | None:
    load_env()
    url = (env("FLOOR_URL") or "").strip()
    if not url:
        return None
    return url.rstrip("/") + PATH if urlparse(url).path in ("", "/") else url


def enabled() -> bool:
    return endpoint() is not None


def post_event(type: str, **fields: Any) -> bool:
    try:
        url = endpoint()
        if not url:
            return False
        headers = {"Content-Type": "application/json"}
        token = env("FLOOR_TOKEN")
        if token:
            headers["Authorization"] = f"Bearer {token}"
        body = {"type": type, **{k: v for k, v in fields.items() if v is not None}}
        r = httpx.post(url, json=body, headers=headers, timeout=TIMEOUT_S)
        if r.status_code >= 300:          # 400: the reply's "problems" list says why; 401 token; 429 too many
            log.warning("floor %s -> HTTP %s: %s", type, r.status_code, mask(r.text[:300]))
            return False
        return True
    except Exception as e:  # noqa: BLE001 - the Floor is a side screen: it must never break a run
        log.warning("floor %s failed: %s", type, mask(e))
        return False

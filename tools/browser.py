"""Browser check: click through a running app with Playwright (headless Chromium) and screenshot every step.

    from tools.browser import check
    r = check("http://localhost:5173", [
        {"goto": "/"},
        {"fill": "input[name=title]", "value": "Buy milk"},
        {"click": "role=button[name='Add']"},
        {"expect_text": "Buy milk", "name": "todo-added"},
    ], ws / "factory-logs" / "screenshots")
    r["ok"], r["screenshots"], r["failed_step"]

Steps (one action each; "name" labels the screenshot, "timeout_ms" overrides the 10 s default):
    goto: path or URL | click: selector | fill: selector + value | press: selector + key
    wait: selector (visible) | expect_text: text visible on the page
Selectors are Playwright's (CSS, "text=...", "role=button[name='Add']").

It stops at the first failing step (its screenshot shows the failure) and never raises: a missing Playwright,
a browser that will not start or a bad step all come back as ok=False with the reason. The result is also
written to <out_dir>/browser-check.json. Console errors on the page are collected (reported, not a failure).
Setup: pip install playwright && python -m playwright install chromium
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from urllib.parse import urljoin

TIMEOUT_MS = 10_000
ACTIONS = ("goto", "click", "fill", "press", "wait", "expect_text")


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:40] or "step"


def _do(page, base: str, step: dict) -> str:
    action = next((a for a in ACTIONS if a in step), None)
    t = step.get("timeout_ms", TIMEOUT_MS)
    if action == "goto":
        page.goto(urljoin(base.rstrip("/") + "/", str(step["goto"]).lstrip("/")), timeout=t)
        page.wait_for_load_state("networkidle", timeout=t)
    elif action == "click":
        page.locator(step["click"]).first.click(timeout=t)
    elif action == "fill":
        page.locator(step["fill"]).first.fill(str(step.get("value", "")), timeout=t)
    elif action == "press":
        page.locator(step["press"]).first.press(step.get("key", "Enter"), timeout=t)
    elif action == "wait":
        page.locator(step["wait"]).first.wait_for(state="visible", timeout=t)
    elif action == "expect_text":
        page.get_by_text(str(step["expect_text"])).first.wait_for(state="visible", timeout=t)
    else:
        raise ValueError(f"unknown step {step!r}; use one of {', '.join(ACTIONS)}")
    return action


def check(url: str, steps: list[dict], out_dir: Path, headless: bool = True) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    result: dict = {"ok": False, "url": url, "steps": [], "screenshots": [], "console_errors": [],
                    "failed_step": None, "error": None, "seconds": 0.0}
    started = time.monotonic()
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        result["error"] = "playwright is not installed (pip install playwright && python -m playwright install chromium)"
        return _finish(result, out, started)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=headless)
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 800})
                page.on("console", lambda m: m.type == "error" and result["console_errors"].append(m.text[:300]))
                page.on("pageerror", lambda e: result["console_errors"].append(str(e)[:300]))
                if not steps or "goto" not in steps[0]:
                    steps = [{"goto": "/"}] + list(steps or [])
                for i, step in enumerate(steps, 1):
                    rec = {"i": i, "step": step, "ok": False, "error": None, "screenshot": None}
                    result["steps"].append(rec)
                    try:
                        action = _do(page, url, step)
                        rec["ok"] = True
                    except Exception as e:  # noqa: BLE001 - recorded; the screenshot shows the page at failure
                        action = next((a for a in ACTIONS if a in step), "step")
                        rec["error"] = str(e).splitlines()[0][:300] if str(e) else type(e).__name__
                    shot = out / f"{i:02d}-{_slug(step.get('name') or action + '-' + str(step.get(action, '')))}.png"
                    try:
                        page.screenshot(path=str(shot), full_page=True)
                        rec["screenshot"] = shot.name
                        result["screenshots"].append(str(shot))
                    except Exception:  # noqa: BLE001
                        pass
                    if not rec["ok"]:
                        result["failed_step"], result["error"] = i, rec["error"]
                        break
                else:
                    result["ok"] = True
            finally:
                browser.close()
    except Exception as e:  # noqa: BLE001 - browser missing or crashed
        result["error"] = f"browser: {str(e).splitlines()[0][:300] if str(e) else type(e).__name__}"
    return _finish(result, out, started)


def _finish(result: dict, out: Path, started: float) -> dict:
    result["seconds"] = round(time.monotonic() - started, 1)
    try:
        (out / "browser-check.json").write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    return result

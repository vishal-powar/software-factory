"""Test review before the build: would a WRONG implementation still pass these new tests?

Final run fc61: AC-3 "the plan satisfies every safety rule" was tested as expect(plan.safetySatisfied).toBe(true), a
flag the code reports about itself, and AC-4 "maximises net revenue" as netRevenueUsd >= 0. Both pass for any code.

1. weak_patterns(): free regex checks on the test text (self-reported flags, empty checks).
2. ai_review(): one small call to the reviewer chain (not the test writer's model), for backend tasks and for any
   task whose criteria ask for the best/most/least of something. quality.test_review: "ai" (default) | "rules" | "off".
"""
from __future__ import annotations

import re

from core.settings import config

SELF_FLAG = re.compile(r"expect\(\s*[\w.\[\]'\"]*\.(?:\w*(?:safe|valid|satisf|complian|success|ok|correct|optimal)\w*)\s*\)"
                       r"\s*\.(?:toBe\(\s*true\s*\)|toBeTruthy\(\))|assert\s+[\w.\[\]'\"]*\b\w*(?:safe|valid|satisf|"
                       r"complian|success|optimal)\w*\b\s*(?:is True|== True)?\s*$", re.I | re.M)
EMPTY = re.compile(r"toBeGreaterThanOrEqual\(\s*0\s*\)|expect\(\s*typeof [^)]+\)\s*\.toBe\(\s*['\"]number['\"]\s*\)"
                   r"|assert isinstance\([^,]+,\s*(?:int|float)\)\s*$|assert [\w.\[\]'\"]+\s*>=\s*0\s*$", re.M)
OPTIMISE = re.compile(r"\b(maximi[sz]|minimi[sz]|optimal|optimi[sz]|the best|cheapest|highest|lowest)", re.I)


def mode() -> str:
    v = (config("factory").get("quality") or {}).get("test_review", "ai")
    return "off" if v in (False, None, "off", "no") else str(v)


def weak_patterns(text: str, criteria: list[dict]) -> list[str]:
    out = []
    for m in SELF_FLAG.finditer(text):
        out.append(f"`{m.group(0).strip()[:90]}` checks a flag the code reports about itself; check the data instead")
    for m in EMPTY.finditer(text):
        out.append(f"`{m.group(0).strip()[:90]}` passes for almost any value; assert the expected result")
    if any(OPTIMISE.search(c.get("text", "")) for c in criteria) and not re.search(
            r"toBe\(\s*\d|toEqual\(\s*\d|==\s*\d|toBeCloseTo\(", text):
        out.append("an optimise/best criterion with no exact expected number: build a tiny case whose best answer is "
                   "known by hand and assert it")
    return list(dict.fromkeys(out))


def ai_review(sup, task, criteria: list[dict], texts: dict[str, str]) -> list[str]:
    from agents.base import run_agent
    out = run_agent("test_review", {
        "criteria": "\n".join(f"- {c['id']}: {c['text']}" for c in criteria),
        "tests": "\n\n".join(f"--- {p} ---\n{t[:5000]}" for p, t in texts.items())},
        log=sup.log, phase="build", task=task.id)
    return [f"{w.get('test', '?')}: {w.get('why', '')} Fix: {w.get('fix', '')}".strip()
            for w in out.get("weak") or [] if isinstance(w, dict) and w.get("why")][:8]


def review(sup, task, criteria: list[dict], pdir, files: list[str]) -> list[str]:
    """Weak spots in the new tests (one line each), or []. Never raises."""
    m = mode()
    if m == "off" or not files:
        return []
    texts = {}
    for rel in files:
        try:
            texts[rel] = (pdir / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
    found = []
    for t in texts.values():
        found += weak_patterns(t, criteria)
    if m == "ai" and (task.part == "backend" or any(OPTIMISE.search(c.get("text", "")) for c in criteria)):
        try:
            found += ai_review(sup, task, criteria, texts)
        except Exception as e:  # noqa: BLE001 - an optional check
            sup.log.emit("notice", phase="build", task=task.id, what=f"test review skipped: {e}"[:200])
    return list(dict.fromkeys(found))

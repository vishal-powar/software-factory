"""What a person's hint asks for (CLAUDE.md open item 9). Final run 12 Dec: hints such as "the test is wrong, the API is
under /api" went to the builder only, which may not change tests, and "use model X" did nothing.

read(hint) -> {"test": bool, "model": "provider:model" | None, "model_word": str}
- test: the hint says a test is wrong -> the test doctor gets the hint first (it may correct our own new test).
- model: the hint names a model of the builder's chain -> that model goes first for this task's next attempts.
A hint naming a model the builder cannot use is reported back (notice), never silently ignored.
"""
from __future__ import annotations

import re

from core.settings import config

TEST_WRONG = re.compile(
    r"\b(?:the\s+)?tests?\b[^.!?\n]{0,60}\b(?:wrong|incorrect|bad|broken|invalid|mistaken|outdated|should\s+(?:use|call|be|expect)"
    r"|expects?\s+the\s+wrong|asserts?\s+the\s+wrong|is\s+not\s+right|isn'?t\s+right)\b"
    r"|\b(?:fix|change|rewrite|correct|update)\s+(?:the\s+)?(?:new\s+)?tests?\b", re.I)
MODEL_ASK = re.compile(r"\b(?:use|switch\s+to|try|with)\s+(?:the\s+)?(?:model\s+)?([\w./:-]{3,60})", re.I)


def _models() -> list[str]:
    chain = (config("models").get("chains") or {}).get("coder") or []
    return list(chain)


def read(hint: str) -> dict:
    text = str(hint or "")
    out = {"test": bool(TEST_WRONG.search(text)), "model": None, "model_word": ""}
    for m in MODEL_ASK.finditer(text):
        word = m.group(1).strip(".,;:").lower()
        if word in ("the", "a", "an", "it", "this", "that", "test", "tests", "model", "another", "other"):
            continue
        hit = next((e for e in _models() if word == e.lower() or word in e.lower().split(":", 1)[1]), None)
        if hit or re.search(r"[a-z]+[-/][\w.-]+|\d", word):
            out["model"], out["model_word"] = hit, word
            if hit:
                break
    return out

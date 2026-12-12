"""Questions from the factory to a person, and their answers.

The factory writes a question to runs/<id>/questions.jsonl and an event of type "question".
The control screen shows it; a person's answer is written to answers.jsonl (and an "answer"
event, which counts as a human intervention). If no answer arrives before the timeout,
the factory records an assumption and continues, so a run never hangs waiting for a person.
"""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

from core.events import EventLog, now_iso


def ask(run_dir: Path, log: EventLog, question: str, phase: str | None = None,
        timeout_s: int = 0, poll_s: float = 2.0) -> str | None:
    qid = uuid.uuid4().hex[:8]
    with open(Path(run_dir) / "questions.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"id": qid, "ts": now_iso(), "phase": phase, "question": question}) + "\n")
    log.emit("question", phase=phase, id=qid, question=question)
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        ans = find_answer(run_dir, qid)
        if ans is not None:
            return ans
        time.sleep(poll_s)
    return None


def find_answer(run_dir: Path, qid: str) -> str | None:
    path = Path(run_dir) / "answers.jsonl"
    if not path.exists():
        return None
    with open(path, encoding="utf-8") as f:
        for line in f:
            rec = json.loads(line)
            if rec.get("id") == qid:
                return rec.get("answer")
    return None


def answer(run_dir: Path, log: EventLog, qid: str, text: str) -> None:
    """Called by the Control API when a person answers. Counted as a human intervention."""
    with open(Path(run_dir) / "answers.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"id": qid, "ts": now_iso(), "answer": text}) + "\n")
    log.emit("answer", id=qid, answer=text)


def open_questions(run_dir: Path) -> list[dict]:
    qpath = Path(run_dir) / "questions.jsonl"
    if not qpath.exists():
        return []
    qs = [json.loads(l) for l in open(qpath, encoding="utf-8") if l.strip()]
    return [q for q in qs if find_answer(run_dir, q["id"]) is None]

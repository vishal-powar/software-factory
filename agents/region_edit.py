"""Region edit: change files too large for any builder model's request, through the lines the model picks.

Aider sends every file it edits whole, so a file larger than what is left of a model's request cannot be edited
through it at all (rerun ebdf, 14 Dec: a 9.5 KB page on an ~8K-token model). Here the request holds a slice:
1. pick: the model sees each large file's skeleton (line numbers, shallow lines only) and names the line ranges
   it must see;
2. edit: it sees those ranges (plus a few lines around them), the small files whole, and answers with
   search/replace blocks;
3. the factory applies each block whose search text occurs exactly once in a file of the task.
Every size comes from the models' limits (core/guards.py: room); no size is tuned to a repo.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from agents.builder import (MARGIN, _sections, _short, builder_models, is_test_file, message, migration_hint,
                            reserved_output)
from core.settings import config

CONTEXT = 3          # lines shown before and after each picked range
WHOLE_SHARE = 0.4    # at most this share of the request goes to small files shown whole; the rest to the slices
MIN_LINES = 20       # below this many shown lines an edit has too little to work with
PICK_REPLY = 600     # reply tokens asked for the pick step (a short JSON list)
FORMAT = ("Reply with SEARCH/REPLACE blocks only, each in this form:\n"
          "path/of/the/file\n<<<<<<< SEARCH\n(lines copied exactly from the text shown)\n=======\n(the new lines)\n"
          ">>>>>>> REPLACE\n"
          "Copy the SEARCH lines exactly from the lines shown, enough of them to be unique in the file; keep each "
          "block short. To create a new file, leave SEARCH empty. Only the files listed may be changed.")


def _tok(text: str) -> int:
    return len(text) // 4


def possible(part_dir: Path, files: list[str]) -> bool:
    """A region edit needs at least one existing file to edit (not a test)."""
    return any((part_dir / f).is_file() and not is_test_file(f) for f in files)


def skeleton(text: str, max_tokens: int) -> str:
    """The file's shallow lines with their line numbers, as deep as `max_tokens` allows."""
    lines = text.expandtabs(4).splitlines()
    sk = ""
    for depth in (12, 8, 4, 2, 0):
        sk = "\n".join(f"{i}: {ln[:120]}" for i, ln in enumerate(lines, 1)
                       if ln.strip() and len(ln) - len(ln.lstrip()) <= depth)
        if _tok(sk) <= max_tokens:
            return sk
    return sk[:max_tokens * 4]


def _split(part_dir: Path, files: list[str], room: float) -> tuple[list[str], list[str]]:
    """(files shown whole, files shown as slices): the smallest whole while they take at most WHOLE_SHARE of room."""
    edit = sorted([f for f in files if (part_dir / f).is_file() and not is_test_file(f)],
                  key=lambda f: (part_dir / f).stat().st_size)
    whole, used = [], 0
    for f in edit:
        t = (part_dir / f).stat().st_size // 4
        if used + t > room * WHOLE_SHARE:
            break
        whole.append(f)
        used += t
    big = [f for f in edit if f not in whole] or edit[-1:]
    return [f for f in whole if f not in big], big


def _base(part_dir, task, criteria, conventions, feedback, files, sections_room: float | None) -> str:
    """The edit step's instruction: the task, its notes, and the context sections that fit sections_room."""
    note, _ = migration_hint(part_dir, files)
    tests = [f for f in files if (part_dir / f).exists() and is_test_file(f)]
    new = [f for f in files if not (part_dir / f).exists() and not is_test_file(f)]
    chosen: list[str] = []
    for name, text in _sections(conventions):
        if name == "where" or sections_room is None or _tok("\n\n".join(chosen + [text])) <= sections_room:
            chosen.append(text)
    return message(task, criteria, "\n\n".join(chosen), _short(feedback, 900), True, note, tests, new)


def _plan(part_dir: Path, task: dict, criteria: list[dict], conventions, feedback, files: list[str],
          models: list[str], margin: float = MARGIN) -> dict | None:
    """Sizes for the model with the most room: whole and sliced files, skeleton tokens, the most lines to show."""
    from core import guards
    spec = config("agents")["builder"]
    if not models:
        return None
    entry = max(models, key=lambda e: guards.room(e, reserved_output(e, spec)))
    room = guards.room(entry, reserved_output(entry, spec)) / margin
    if room == float("inf"):
        room = 10 ** 6
    whole, big = _split(part_dir, files, room)
    base = _base(part_dir, task, criteria, [(n, t) for n, t in _sections(conventions) if n == "where"], feedback,
                 files, None)
    fixed = _tok(base) + _tok(FORMAT) + sum((part_dir / f).stat().st_size // 4 for f in whole) + 50 * len(files)
    line_chars = max(20, sum((part_dir / f).stat().st_size for f in big) //
                     max(1, sum(len((part_dir / f).read_text(encoding="utf-8", errors="replace").splitlines())
                                for f in big)))
    max_lines = int((room - fixed) * 4 / line_chars) - 2 * CONTEXT * 4
    pick_room = guards.room(entry, PICK_REPLY) / margin
    sk_tokens = int((min(pick_room, 10 ** 6) - _tok(task.get("title", "")) - 60 * len(criteria) - 300) / max(1, len(big)))
    return {"entry": entry, "room": room, "whole": whole, "big": big, "fixed": fixed, "max_lines": max_lines,
            "skeleton_tokens": sk_tokens}


def fits(part_dir: Path, task: dict, criteria: list[dict], files: list[str], models: list[str] | None = None,
         margin: float = MARGIN) -> bool:
    """Can a region edit work on these models: enough room to show MIN_LINES lines and a usable skeleton?"""
    plan = _plan(part_dir, task, criteria, [], None, files, builder_models() if models is None else models, margin)
    return bool(plan) and plan["max_lines"] >= MIN_LINES and plan["skeleton_tokens"] >= 100


def parse_blocks(reply: str) -> list[tuple[str, str, str]]:
    """(path, search, replace) of every SEARCH/REPLACE block; the path is the last plain line before the block."""
    blocks, lines, i, path = [], reply.splitlines(), 0, ""
    while i < len(lines):
        s = lines[i].strip()
        if s == "<<<<<<< SEARCH":
            search, replace, j = [], [], i + 1
            while j < len(lines) and lines[j].strip() != "=======":
                search.append(lines[j])
                j += 1
            j += 1
            while j < len(lines) and lines[j].strip() != ">>>>>>> REPLACE":
                replace.append(lines[j])
                j += 1
            if j < len(lines):
                blocks.append((path, "\n".join(search), "\n".join(replace)))
            i = j + 1
            continue
        if s and not s.startswith("```"):
            path = s.strip("`*# ").removeprefix("File:").strip()
        i += 1
    return blocks


def apply_blocks(part_dir: Path, files: list[str], blocks: list[tuple[str, str, str]]) -> tuple[list[str], list[str]]:
    """Apply the blocks to the task's files: (applied lines, problems). A search must occur exactly once (exact, or
    with trailing spaces ignored); an empty search writes a new or empty file. Files outside the task are refused."""
    applied, problems = [], []
    allowed = {f.replace("\\", "/"): f for f in files if not is_test_file(f)}
    for path, search, replace in blocks:
        rel = next((f for p, f in allowed.items() if path.replace("\\", "/").endswith(p)), None)
        if rel is None:
            problems.append(f"{path}: not one of this task's files; block skipped")
            continue
        target = part_dir / rel
        text = target.read_text(encoding="utf-8") if target.is_file() else ""
        if not search.strip():
            if text.strip():
                problems.append(f"{rel}: empty SEARCH but the file is not empty; block skipped")
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(replace.rstrip("\n") + "\n", encoding="utf-8", newline="")
            applied.append(f"Applied edit to {rel} (new file)")
            continue
        if text.count(search) == 1:
            target.write_text(text.replace(search, replace, 1), encoding="utf-8", newline="")
            applied.append(f"Applied edit to {rel}")
            continue
        # trailing spaces ignored: compare line by line
        lines, want = text.split("\n"), [ln.rstrip() for ln in search.split("\n")]
        hits = [k for k in range(len(lines) - len(want) + 1)
                if [ln.rstrip() for ln in lines[k:k + len(want)]] == want]
        if len(hits) == 1:
            k = hits[0]
            target.write_text("\n".join(lines[:k] + replace.split("\n") + lines[k + len(want):]), encoding="utf-8",
                              newline="")
            applied.append(f"Applied edit to {rel}")
        else:
            problems.append(f"{rel}: the SEARCH text was found {len(hits) or text.count(search)} times (it must be "
                            f"exactly once): {search.strip().splitlines()[0][:80]!r}")
    return applied, problems


def _ranges(picked: list[dict], big: list[str], part_dir: Path, max_lines: int) -> dict[str, list[tuple[int, int]]]:
    """Picked ranges of the sliced files, widened by CONTEXT, merged, cut to max_lines in all (in the model's order)."""
    out: dict[str, list[tuple[int, int]]] = {}
    left = max_lines
    for r in picked:
        f = next((b for b in big if str(r.get("file", "")).replace("\\", "/").endswith(b.replace("\\", "/"))), None)
        if f is None or left <= 0:
            continue
        n = len((part_dir / f).read_text(encoding="utf-8", errors="replace").splitlines())
        try:
            a, b = max(1, int(r["start"]) - CONTEXT), min(n, int(r["end"]) + CONTEXT)
        except (KeyError, TypeError, ValueError):
            continue
        b = min(b, a + left - 1)
        if b < a:
            continue
        left -= b - a + 1
        out.setdefault(f, []).append((a, b))
    for f, rs in out.items():                      # merge overlapping ranges
        rs.sort()
        merged = [rs[0]]
        for a, b in rs[1:]:
            if a <= merged[-1][1] + 1:
                merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
            else:
                merged.append((a, b))
        out[f] = merged
    return out


def run(part_dir: Path, task: dict, criteria: list[dict], conventions, feedback: str | None, files: list[str],
        models: list[str], *, log, attempt: int) -> tuple[bool, str]:
    """Pick, edit, apply. Returns (ran_ok, output) like agents/builder.py: build_task."""
    from llm.gateway import AllModelsFailed, call_model, extract_json
    spec = config("agents")["builder"]
    plan = _plan(part_dir, task, criteria, conventions, feedback, files, models)
    if not plan or plan["max_lines"] < MIN_LINES:
        return False, ("NO_MODEL_FITS: even a region edit does not fit any builder model's request "
                       f"(room for ~{plan['max_lines'] if plan else 0} lines of the files)")
    big, tid = plan["big"], task.get("id")
    crit = "\n".join(f"- {c['id']}: {c['text']}" for c in criteria) or "- (see the title)"
    sk = "\n\n".join(f"File {f} ({len((part_dir / f).read_text(encoding='utf-8', errors='replace').splitlines())} "
                     f"lines):\n" + skeleton((part_dir / f).read_text(encoding="utf-8", errors="replace"),
                                            plan["skeleton_tokens"]) for f in big)
    pick_msg = (f"Task: {task.get('title', '')}\nAcceptance criteria:\n{crit}\n\n"
                "These files are too large to show whole. Each is shown as a skeleton: 'line number: line', with "
                "deeper lines left out. Pick the line ranges you must see to make this task's change: where code is "
                "added or changed, and the code it must fit with. At most "
                f"{plan['max_lines']} lines in all.\n"
                'Reply with JSON only: {"ranges": [{"file": "<path>", "start": <first line>, "end": <last line>}]}'
                f"\n\n{sk}")
    try:
        picked = extract_json(call_model(spec["model_chain"], [{"role": "user", "content": pick_msg}], log=log,
                                         agent="builder", phase="build", task=tid, json_mode=True,
                                         max_tokens=PICK_REPLY)).get("ranges") or []
    except (AllModelsFailed, ValueError) as e:
        return False, f"region edit: the pick step failed: {e}"
    ranges = _ranges(picked if isinstance(picked, list) else [], big, part_dir, plan["max_lines"])
    if not ranges:
        return False, "region edit: the model picked no usable line ranges"
    shown = []
    for f in plan["whole"]:
        shown.append(f"{f}\n```\n{(part_dir / f).read_text(encoding='utf-8', errors='replace')}\n```")
    for f, rs in ranges.items():
        lines = (part_dir / f).read_text(encoding="utf-8", errors="replace").splitlines()
        for a, b in rs:
            shown.append(f"{f} lines {a}-{b} of {len(lines)} (only these lines are shown):\n```\n"
                         + "\n".join(lines[a - 1:b]) + "\n```")
    shown_text = "\n\n".join(shown)
    room_for_sections = plan["room"] - _tok(shown_text) - plan["fixed"] + sum(
        (part_dir / f).stat().st_size // 4 for f in plan["whole"])
    base = _base(part_dir, task, criteria, conventions, feedback, files, max(0, room_for_sections))
    edit_msg = f"{base}\n\nThe files of this task:\n\n{shown_text}\n\n{FORMAT}"
    try:
        reply = call_model(spec["model_chain"], [{"role": "user", "content": edit_msg}], log=log, agent="builder",
                           phase="build", task=tid, max_tokens=reserved_output(plan["entry"], spec))
    except AllModelsFailed as e:
        return False, f"region edit: the edit step failed: {e}"
    applied, problems = apply_blocks(part_dir, files, parse_blocks(reply))
    shown_names = ", ".join(f"{f} {a}-{b}" for f, rs in ranges.items() for a, b in rs)
    out = "\n".join([f"Region edit (attempt {attempt}): lines shown {shown_names}"] + applied + problems)
    if problems:
        log.emit("edit_errors", phase="build", task=tid, attempt=attempt, errors=problems[:5])
    return True, out + ("\n" + reply[-1500:] if not applied else "")

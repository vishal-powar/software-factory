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

from agents.builder import (MARGIN, _short, builder_models, fit_context, is_test_file, message, migration_hint,
                            reserved_output, unseen_tests)
from core.settings import config

CONTEXT = 3          # lines shown before and after each picked range
WHOLE_SHARE = 0.4    # at most this share of the request goes to small files shown whole; the rest to the slices
MIN_LINES = 20       # below this many shown lines an edit has too little to work with
ROUNDS = 3           # edit rounds at most: each shows the lines the model asked for (NEED) and applies its blocks
PICK_REPLY = 600     # reply tokens asked for the pick step (a short JSON list)
FORMAT = ("Reply with SEARCH/REPLACE blocks only, each in this form:\n"
          "path/of/the/file\n<<<<<<< SEARCH\n(lines copied exactly from the text shown)\n=======\n(the new lines)\n"
          ">>>>>>> REPLACE\n"
          "Copy the SEARCH lines exactly from the lines shown, enough of them to be unique in the file; keep each "
          "block short. To create a new file, leave SEARCH empty. Only the files listed may be changed.")
MORE = ("\nMake every change you can with the lines shown now. If another place you must change or match is not "
        "shown, add a line for it after your blocks: NEED <file> <first>-<last> (it is shown next).")
ALL_SHOWN = ("\nEvery file you may change is shown whole and no other file can be shown: write the complete change now, "
             "using only the names, types and exports given above.")
SYSTEM = ("You change code by SEARCH/REPLACE blocks. Reply with the blocks only (or NEED lines): no explanation, no "
          "plan, no prose: a reply that runs out of room changes nothing.")
NEED = re.compile(r"^\s*NEED\s+(\S+)\s+(\d+)\s*-\s*(\d+)", re.M)


def _tok(text: str) -> int:
    return len(text) // 4


def possible(part_dir: Path, files: list[str]) -> bool:
    """A region edit needs at least one existing file to edit (not a test)."""
    return any((part_dir / f).is_file() and not is_test_file(f) for f in files)


def skeleton(text: str, max_tokens: int) -> str:
    """The file's shallow lines with their line numbers, as deep as `max_tokens` allows, plus deeper lines spread
    evenly over the file with what is left: deeply nested code (a page's JSX) stays visible, so the model can pick
    it (smoke test 23 Dec: indentation alone hid the layout the new tab belonged in)."""
    lines = text.expandtabs(4).splitlines()
    row = lambda i: f"{i}: {lines[i - 1][:100]}"
    keep: list[int] = []
    for depth in (12, 8, 4, 2, 0):
        keep = [i for i, ln in enumerate(lines, 1) if ln.strip() and len(ln) - len(ln.lstrip()) <= depth]
        if _tok("\n".join(map(row, keep))) <= max_tokens:
            break
    else:
        keep = keep[:max(1, max_tokens * 4 // 40)]
    left = max_tokens * 4 - len("\n".join(map(row, keep)))
    taken = set(keep)
    rest = [i for i, ln in enumerate(lines, 1) if ln.strip() and i not in taken]
    if rest and left > 0:
        avg = sum(len(row(i)) + 1 for i in rest) / len(rest)
        n = min(len(rest), int(left / avg))
        if n:
            step = len(rest) / n
            keep = sorted(taken | {rest[int(k * step)] for k in range(n)})
    return "\n".join(map(row, keep))


def _split(part_dir: Path, files: list[str], room: float, all_whole: bool = False) -> tuple[list[str], list[str]]:
    """(files shown whole, files shown as slices): the smallest whole while they take at most WHOLE_SHARE of room;
    all_whole: every file whole when room holds them all."""
    edit = sorted([f for f in files if (part_dir / f).is_file() and not is_test_file(f)],
                  key=lambda f: (part_dir / f).stat().st_size)
    if all_whole and sum((part_dir / f).stat().st_size // 4 for f in edit) <= room:
        return edit, []
    whole, used = [], 0
    for f in edit:
        t = (part_dir / f).stat().st_size // 4
        if used + t > room * WHOLE_SHARE:
            break
        whole.append(f)
        used += t
    big = [f for f in edit if f not in whole] or edit[-1:]
    return [f for f in whole if f not in big], big


def _base(part_dir, task, criteria, secs, need, feedback, files, left: float) -> str:
    """The edit step's instruction: the task, its notes, the required sections and the others that fit `left` tokens."""
    note, _ = migration_hint(part_dir, files)
    new = [f for f in files if not (part_dir / f).exists() and not is_test_file(f)]
    chosen: list[str] = []
    for name, text in secs:
        if name in need:
            chosen.append(text)
        elif _tok(text) <= left:
            chosen.append(text)
            left -= _tok(text)
    return message(task, criteria, "\n\n".join(chosen), _short(feedback, 900), True, note,
                   unseen_tests(part_dir, task, files, secs), new)


def _plan(part_dir: Path, task: dict, criteria: list[dict], conventions, feedback, files: list[str],
          models: list[str], margin: float = MARGIN) -> dict | None:
    """Sizes for the model with the most room: whole and sliced files, skeleton tokens, the most lines to show. With
    `context_first` the files take what the required context leaves: all whole when they fit (this request has no
    ~1,500-token system prompt as Aider's has), and then there is nothing to pick."""
    from core import guards
    spec = config("agents")["builder"]
    if not models:
        return None
    entry = max(models, key=lambda e: guards.room(e, reserved_output(e, spec)))
    room = guards.room(entry, reserved_output(entry, spec)) / margin
    if room == float("inf"):
        room = 10 ** 6
    secs, need = fit_context(conventions, entry, spec)
    fixed = _tok(_base(part_dir, task, criteria, secs, need, feedback, files, 0)) + _tok(FORMAT + MORE) + 50 * len(files)
    first = bool(spec.get("context_first"))
    whole, big = _split(part_dir, files, room - fixed if first else room, first)
    fixed += sum((part_dir / f).stat().st_size // 4 for f in whole)
    line_chars = max(20, sum((part_dir / f).stat().st_size for f in big) //
                     max(1, sum(len((part_dir / f).read_text(encoding="utf-8", errors="replace").splitlines())
                                for f in big)))
    max_lines = int((room - fixed) * 4 / line_chars) - 2 * CONTEXT * 4
    pick_room = guards.room(entry, PICK_REPLY) / margin
    sk_tokens = int((min(pick_room, 10 ** 6) - _tok(task.get("title", "")) - 60 * len(criteria) - 300) / max(1, len(big)))
    return {"entry": entry, "room": room, "whole": whole, "big": big, "fixed": fixed, "max_lines": max_lines,
            "skeleton_tokens": sk_tokens, "secs": secs, "need": need}


def fits(part_dir: Path, task: dict, criteria: list[dict], files: list[str], models: list[str] | None = None,
         margin: float = MARGIN, conventions=()) -> bool:
    """Can a region edit work on these models: every file whole, or enough room to show MIN_LINES lines of the large
    ones and a usable skeleton?"""
    plan = _plan(part_dir, task, criteria, conventions, None, files, builder_models() if models is None else models,
                 margin)
    return bool(plan) and (not plan["big"] or (plan["max_lines"] >= MIN_LINES and plan["skeleton_tokens"] >= 100))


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


def picked_ranges(reply: str) -> list[dict]:
    """The ranges of a pick reply: {"ranges": [...]}, a bare list, or {file, start, end} objects anywhere in it
    (smoke test 23 Dec: a reply without the outer object was taken for no answer)."""
    try:
        data = json.loads(reply[reply.index("["):reply.rindex("]") + 1]) if reply.lstrip().startswith("[") else \
            json.loads(reply[reply.index("{"):reply.rindex("}") + 1])
        items = data.get("ranges") if isinstance(data, dict) else data
        if isinstance(items, list) and items:
            return [r for r in items if isinstance(r, dict)]
    except ValueError:
        pass
    out = []
    for obj in re.findall(r"\{[^{}]*\}", reply):
        try:
            r = json.loads(obj)
        except ValueError:
            continue
        if isinstance(r, dict) and {"file", "start", "end"} <= set(r):
            out.append(r)
    return out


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
    from llm.gateway import AllModelsFailed, call_model
    spec = config("agents")["builder"]
    plan = _plan(part_dir, task, criteria, conventions, feedback, files, models)
    if not plan or (plan["big"] and plan["max_lines"] < MIN_LINES):
        return False, ("NO_MODEL_FITS: even a region edit does not fit any builder model's request "
                       f"(room for ~{plan['max_lines'] if plan else 0} lines of the files)")
    big, tid = plan["big"], task.get("id")
    ranges: dict[str, list[tuple[int, int]]] = {}
    if big:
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
            picked = picked_ranges(call_model(spec["model_chain"], [{"role": "user", "content": pick_msg}], log=log,
                                              agent="builder", phase="build", task=tid, json_mode=True,
                                              max_tokens=PICK_REPLY))
        except AllModelsFailed as e:
            return False, f"region edit: the pick step failed: {e}"
        ranges = _ranges(picked, big, part_dir, plan["max_lines"])
        if not ranges:
            return False, "region edit: the model picked no usable line ranges"
    from core import guards

    def edit(ranges: dict) -> str:
        shown = [f"{f}\n```\n{(part_dir / f).read_text(encoding='utf-8', errors='replace')}\n```" for f in plan["whole"]]
        for f, rs in ranges.items():
            lines = (part_dir / f).read_text(encoding="utf-8", errors="replace").splitlines()
            shown += [f"{f} lines {a}-{b} of {len(lines)} (only these lines are shown):\n```\n"
                      + "\n".join(lines[a - 1:b]) + "\n```" for a, b in rs]
        shown_text = "\n\n".join(shown)
        room_for_sections = plan["room"] - _tok(shown_text) - plan["fixed"] + sum(
            (part_dir / f).stat().st_size // 4 for f in plan["whole"])
        base = _base(part_dir, task, criteria, plan["secs"], plan["need"], feedback, files, max(0, room_for_sections))
        reply_max = reserved_output(plan["entry"], spec)
        text = call_model(spec["model_chain"], [{"role": "system", "content": SYSTEM if big else
                                                 SYSTEM.replace(" (or NEED lines)", "")},
                                                {"role": "user", "content": f"{base}\n\nThe files of this task:\n\n"
                                                                            f"{shown_text}\n\n{FORMAT}"
                                                                            + (MORE if big else ALL_SHOWN)}],
                          log=log, agent="builder", phase="build", task=tid, max_tokens=reply_max)
        if not parse_blocks(text) and _tok(text) >= reply_max * 0.9:      # cut short: more room next time
            n = guards.note_reply_cut(plan["entry"], int(spec.get("max_output_tokens", 2500)))
            log.emit("guard", phase="build", task=tid, guard="reply cut",
                     what=f"the region edit's reply was cut at its limit; the model now gets {n} reply tokens")
        return text
    applied: list[str] = []
    problems: list[str] = []
    seen: list[str] = [f"{f} (whole)" for f in plan["whole"]]
    reply = ""
    try:
        for rnd in range(ROUNDS):
            seen += [f"{f} {a}-{b}" for f, rs in ranges.items() for a, b in rs]
            reply = edit(ranges)
            done, bad = apply_blocks(part_dir, files, parse_blocks(reply))
            applied += done
            problems += bad
            need = [{"file": f, "start": a, "end": b} for f, a, b in NEED.findall(reply)]
            if not need or rnd + 1 == ROUNDS:
                break
            ranges = _ranges(need, big, part_dir, plan["max_lines"])
            if not ranges:
                break
            log.emit("guard", phase="build", task=tid, guard="region edit",
                     what="the model asked to see more lines: " + ", ".join(f"{n['file']} {n['start']}-{n['end']}"
                                                                           for n in need))
    except AllModelsFailed as e:
        if not applied:
            return False, f"region edit: the edit step failed: {e}"
        problems.append(f"a later round failed: {e}")
    shown_names = ", ".join(seen)
    out = "\n".join([f"Region edit (attempt {attempt}): lines shown {shown_names}"] + applied + problems)
    if problems:
        log.emit("edit_errors", phase="build", task=tid, attempt=attempt, errors=problems[:5])
    # nothing applied is no edit: the gate would judge the untouched code and call it partial (smoke 309a-p10 1)
    ran = bool(applied) or not spec.get("context_first")
    return ran, out + ("\n" + reply[-1500:] if not applied else "")

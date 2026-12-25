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
import time
from pathlib import Path

from agents.builder import (MARGIN, _short, builder_models, fit_context, is_test_file, message, migration_hint,
                            reserved_output, unseen_tests)
from core.settings import config

CONTEXT = 3          # lines shown before and after each picked range
WHOLE_SHARE = 0.4    # at most this share of the request goes to small files shown whole; the rest to the slices
MIN_LINES = 20       # below this many shown lines an edit has too little to work with
ROUNDS = 3           # edit rounds at most: each shows the lines the model asked for (NEED) and applies its blocks
CHECK_ROUNDS = 5     # the same with region_checks: a cut reply or a NEED takes a round before the errors are fixed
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
LAST_ROUND = "\nNo more lines or files can be shown: write every change that is missing now."
SYSTEM = ("You change code by SEARCH/REPLACE blocks. Reply with the blocks only (or NEED lines): no explanation, no "
          "plan, no prose: a reply that runs out of room changes nothing.")
CODE = re.compile(r"\.(?:[cm]?[jt]sx?|py|vue|svelte|java|kt|go|rb|php|cs|rs)$")
# tsc and msbuild "f(3,1)", eslint, go and tsc --pretty "f:3:1", javac and gradle "f:3:", maven "f:[3,1]", python
ERROR_AT = re.compile(r"""(?P<file>[\w@./\\()\[\]$-]*\w\.\w+)(?:\(|:\[?|", line )(?P<line>\d+)""")
NOTE_SHARE = 0.2     # at most this share of the request tells the model what is wrong with its last reply
ERROR_LINES = 5      # lines of a sliced file shown from an error on (CONTEXT more on both sides)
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
          models: list[str], margin: float = MARGIN, note: str = "") -> dict | None:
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
    note = _short(note, int(room * 4 * NOTE_SHARE))
    secs, need = fit_context(conventions, entry, spec)
    fixed = _tok(_base(part_dir, task, criteria, secs, need, feedback, files, 0)) + _tok(FORMAT + MORE + note) + 50 * len(files)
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
            "skeleton_tokens": sk_tokens, "secs": secs, "need": need, "note": note}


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


def apply_blocks(part_dir: Path, files: list[str], blocks: list[tuple[str, str, str]],
                 mine=()) -> tuple[list[str], list[str]]:
    """Apply the blocks to the task's files: (applied lines, problems). A search must occur exactly once (exact, or
    with trailing spaces ignored); an empty search writes a new or empty file, or one of `mine` again. Files outside the
    task are refused."""
    applied, problems = [], []
    allowed = {f.replace("\\", "/"): f for f in files if not is_test_file(f)}
    for path, search, replace in blocks:
        rel = next((f for p, f in allowed.items() if path.replace("\\", "/").endswith(p)), None)
        if rel is None:
            problems.append(f"{path}: not one of this task's files; block skipped")
            continue
        if search.strip() == replace.strip():        # both empty: it would create an empty file
            problems.append(f"{rel}: the block changes nothing")
            continue
        target = part_dir / rel
        text = target.read_text(encoding="utf-8") if target.is_file() else ""
        if not search.strip():
            if text.strip() and rel not in mine:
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


def _cut(reply: str, reply_max: int) -> bool:
    """The reply ran out of room: it ends inside a block, or it is about as long as it may be."""
    return reply.rfind("<<<<<<< SEARCH") > reply.rfind(">>>>>>> REPLACE") or _tok(reply) >= reply_max * 0.9


def own_errors(output: str, part_dir: Path, files: list[str]) -> list[tuple[str, int, str]]:
    """(file, line, message with that source line) of each error a check reports in one of these files."""
    out: list[tuple[str, int, str]] = []
    open_ = False                       # the last error is in one of these files: its message may go on
    for row in output.splitlines():
        m = ERROR_AT.search(row)
        if m:
            path = m["file"].replace("\\", "/")
            f = next((f for f in files if (path == f or path.endswith("/" + f)) and (part_dir / f).is_file()), None)
            open_ = f is not None
            if f:
                n, src = int(m["line"]), (part_dir / f).read_text(encoding="utf-8", errors="replace").splitlines()
                at = f"\n    line {n} is: {src[n - 1].strip()[:160]}" if 0 < n <= len(src) else ""
                out.append((f, n, row.strip()[:200] + at))
        elif open_ and row.strip() and out[-1][2].count("\n") < 5 and (re.match(r"  |\t", row) or re.match(r"\w*Error\b", row)):
            out[-1] = (*out[-1][:2], out[-1][2] + "\n    " + row.strip()[:160])
    return out


def _asked(part_dir: Path, files: list[str], reply: str) -> list[str]:
    """The project's code files outside the task that the reply names in a block or a NEED line."""
    from core import repo
    root, out = part_dir.resolve(), []
    for path in [b[0] for b in parse_blocks(reply)] + [n[0] for n in NEED.findall(reply)]:
        segs = path.replace("\\", "/").split("/")
        for f in ("/".join(segs[i:]) for i in range(len(segs))):           # "apps/api/src/x.ts" is src/x.ts here
            if CODE.search(f) and ".." not in segs and not repo.SKIP_DIRS & set(segs) and (part_dir / f).is_file() \
                    and (part_dir / f).resolve().is_relative_to(root):
                out += [f] if f not in files and f not in out else []
                break
    return out


def _review(part_dir: Path, files: list[str], reply: str, done: list[str], bad: list[str], before: list[str],
            asked: bool, cut: bool, check) -> tuple[str, list[dict]]:
    """What the model must hear about its reply ("" when nothing is wrong) and the line ranges to show with it.
    before: what earlier rounds applied; asked: it asked for more lines."""
    if cut and not done:
        return ("YOUR LAST REPLY was cut off at its limit inside its first block: nothing is applied. Write it again, "
                "shorter: compact code, no comments, no unchanged lines." + _listed("Not applied:", bad)), []
    if cut:
        return ("YOUR LAST REPLY was cut off at its limit. Its complete blocks are applied: the files above show them. "
                "Reply with the blocks still missing only, nothing that is already there."
                + _listed("Not applied:", bad)), []
    errors = own_errors(check() or "", part_dir, files)[:8] if check and (done or before) else []
    missed = [b for b in bad if "SEARCH" in b]
    if not errors and not missed and not asked and (done or before):
        return "", []
    note = "YOUR LAST REPLY " + ("is applied: the files above show it, but it is not finished." if done else
                                 "asked for more lines: those that can be shown are above. Write the change now." if asked else
                                 "changed nothing. Write the change now, in SEARCH/REPLACE blocks with the new lines in "
                                 "them; no other file can be shown whole.")
    note += _listed("Errors to fix:", [e for _, _, e in errors]) + _listed("Not applied:", bad)
    if errors:                              # told only what is wrong, a weak model deletes the code that is
        from core.test_context import data_model
        note += "\nCorrect the names and types. Never remove or fake what the task asks for to silence an error."
        if types := data_model(part_dir, " ".join(e for _, _, e in errors)):
            note += f"\nThe data types these lines use:\n{types}"
    from core import repo
    for f in _asked(part_dir, files, reply):
        if text := repo.outline(part_dir, f, 1500):
            note += f"\n\nOutline of {f} (you cannot change it):\n{text}"
    return note, [{"file": f, "start": n, "end": n + ERROR_LINES} for f, n, _ in errors]


def _exports(part_dir: Path, f: str) -> str:
    from core import repo
    return ", ".join(repo.exports(part_dir, f)) if re.search(r"\.(?:[cm]?[jt]sx?|vue|svelte)$", f) else \
        repo.outline(part_dir, f, 1500)


def _listed(head: str, items: list[str]) -> str:
    return f"\n{head}\n" + "\n".join(f"- {i}" for i in items) if items else ""


def _pick(part_dir: Path, task: dict, criteria: list[dict], plan: dict, note: str, chain: str, log) -> list[dict]:
    """The line ranges of the large files the model wants to see."""
    from llm.gateway import call_model
    crit = "\n".join(f"- {c['id']}: {c['text']}" for c in criteria) or "- (see the title)"
    sk = "\n\n".join(f"File {f} ({len((part_dir / f).read_text(encoding='utf-8', errors='replace').splitlines())} "
                     f"lines):\n" + skeleton((part_dir / f).read_text(encoding="utf-8", errors="replace"),
                                            plan["skeleton_tokens"] - _tok(note) // len(plan["big"])) for f in plan["big"])
    msg = (f"Task: {task.get('title', '')}\nAcceptance criteria:\n{crit}\n\n"
           "These files are too large to show whole. Each is shown as a skeleton: 'line number: line', with "
           "deeper lines left out. Pick the line ranges you must see to make this task's change: where code is "
           "added or changed, and the code it must fit with. At most "
           f"{plan['max_lines']} lines in all.\n"
           'Reply with JSON only: {"ranges": [{"file": "<path>", "start": <first line>, "end": <last line>}]}'
           f"\n\n{sk}" + (f"\n\nAn edit was tried already. {note}\n\nFor now only pick the lines "
                              "you must see for that: reply with the JSON only." if note else ""))
    return picked_ranges(call_model(chain, [{"role": "user", "content": msg}], log=log, agent="builder", phase="build",
                                    task=task.get("id"), json_mode=True, max_tokens=PICK_REPLY))


def run(part_dir: Path, task: dict, criteria: list[dict], conventions, feedback: str | None, files: list[str],
        models: list[str], *, log, attempt: int, check=None, ends: float = float("inf")) -> tuple[bool, str]:
    """Pick, edit, apply. Returns (ran_ok, output) like agents/builder.py: build_task. With
    `agents.builder.region_checks` each round is checked and what is wrong goes back to the model in the next one;
    check() runs the project's own compile check ("" when it passes); no new round starts after `ends`."""
    from core import guards
    from llm.gateway import AllModelsFailed, call_model
    spec = config("agents")["builder"]
    checks, tid = bool(spec.get("region_checks")), task.get("id")

    def edit(plan: dict, ranges: dict, note: str, final: bool) -> str:
        shown = [f"{f}\n```\n{(part_dir / f).read_text(encoding='utf-8', errors='replace')}\n```" for f in plan["whole"]]
        for f, rs in ranges.items():
            lines = (part_dir / f).read_text(encoding="utf-8", errors="replace").splitlines()
            shown += [f"{f} lines {a}-{b} of {len(lines)} (only these lines are shown):\n```\n"
                      + "\n".join(lines[a - 1:b]) + "\n```" for a, b in rs]
        shown_text = "\n\n".join(shown)
        room_for_sections = plan["room"] - _tok(shown_text) - plan["fixed"] + sum(
            (part_dir / f).stat().st_size // 4 for f in plan["whole"])
        base = _base(part_dir, task, criteria, plan["secs"], plan["need"], feedback, files, max(0, room_for_sections))
        end = LAST_ROUND if final else MORE if plan["big"] else "" if note else ALL_SHOWN
        return call_model(spec["model_chain"], [{"role": "system", "content": SYSTEM if plan["big"] else
                                                 SYSTEM.replace(" (or NEED lines)", "")},
                                                {"role": "user", "content": f"{base}\n\nThe files of this task:\n\n"
                                                                            f"{shown_text}\n\n{FORMAT}{end}"
                                                                            + (f"\n\n{note}" if note else "")}],
                          log=log, agent="builder", phase="build", task=tid,
                          max_tokens=reserved_output(plan["entry"], spec))
    applied: list[str] = []
    problems: list[str] = []
    seen: list[str] = []
    mine: set[str] = set()                  # files this edit created: it may write them again
    ranges: dict[str, list[tuple[int, int]]] = {}
    hidden: set[str] = set()                # files it created that are finished: only their exports are shown
    wanted: list[dict] = []
    spots: list[dict] = []
    plan, note, reply, failed, idle = None, "", "", False, 0
    rounds = CHECK_ROUNDS if checks else ROUNDS
    for rnd in range(rounds):
        final = checks and (rnd + 1 == rounds or idle == 1)       # a second reply without an edit is the last
        try:
            if rnd == 0 or checks:          # the files grew by what was applied, and the note takes room
                plan = _plan(part_dir, task, criteria, conventions, feedback,
                             [f for f in files if f not in hidden], models, note=note)
                if not plan or (plan["big"] and plan["max_lines"] < MIN_LINES):
                    why = ("even a region edit does not fit any builder model's request "
                           f"(room for ~{plan['max_lines'] if plan else 0} lines of the files)")
                    if rnd == 0:
                        return False, f"NO_MODEL_FITS: {why}"
                    problems.append(f"no further round: {why}")
                    break
                note = plan["note"]
                ranges = _ranges(wanted, plan["big"], part_dir, plan["max_lines"]) if rnd else {}
                if plan["big"] and not ranges and not spots:      # errors only in files shown whole: nothing to pick
                    ranges = _ranges(_pick(part_dir, task, criteria, plan, note, spec["model_chain"], log), plan["big"],
                                     part_dir, plan["max_lines"])
                    if not ranges:
                        problems.append("region edit: the model picked no usable line ranges")
                        failed = True
                        break
                seen += [f"{f} (whole)" for f in plan["whole"] if f"{f} (whole)" not in seen]
            seen += [f"{f} {a}-{b}" for f, rs in ranges.items() for a, b in rs]
            reply = edit(plan, ranges, note, final)
        except AllModelsFailed as e:
            problems.append(f"region edit: round {rnd + 1} failed: {e}")
            failed = True
            break
        blocks, reply_max = parse_blocks(reply), reserved_output(plan["entry"], spec)
        grew = False
        if not blocks and (_cut(reply, reply_max) if checks else _tok(reply) >= reply_max * 0.9):
            n = guards.note_reply_cut(plan["entry"], int(spec.get("max_output_tokens", 2500)))
            grew = n > reply_max            # cut short: more room next time
            log.emit("guard", phase="build", task=tid, guard="reply cut",
                     what=f"the region edit's reply was cut at its limit; the model now gets {n} reply tokens")
        absent = [f for f in files if not (part_dir / f).is_file()]
        done, bad = apply_blocks(part_dir, files, blocks, mine if checks else ())
        mine |= {f for f in absent if (part_dir / f).is_file()}
        problems += bad
        wanted = [{"file": f, "start": a, "end": b} for f, a, b in NEED.findall(reply)]
        idle = 0 if done or grew else idle + 1
        # the gate checks what the last round leaves
        last = rnd + 1 == rounds or time.monotonic() >= ends or (checks and idle == 2)
        if checks and not last:
            note, spots = _review(part_dir, files, reply, done, bad, applied, bool(wanted), _cut(reply, reply_max), check)
            hidden = {f for f in mine if note and not any(f in str(x) for x in [*bad, *wanted, *spots])}
            for f in sorted(hidden):
                note += f"\n\n{f} is written; it exports: {_exports(part_dir, f)}"
            wanted += spots
            if not done:                    # the lines did not move: what was shown stays, the new lines are added
                wanted += [{"file": f, "start": a + CONTEXT, "end": b - CONTEXT} for f, rs in ranges.items() for a, b in rs]
        applied += done
        if last or not (note or wanted):
            break
        if not checks:
            ranges = _ranges(wanted, plan["big"], part_dir, plan["max_lines"])
            if not ranges:
                break
        log.emit("guard", phase="build", task=tid, guard="region edit",
                 what=f"round {rnd + 1} is not finished, sent back: {' '.join(note.split())[:300]}" if note else
                      "the model asked to see more lines: " + ", ".join(f"{n['file']} {n['start']}-{n['end']}"
                                                                        for n in wanted))
    out = "\n".join([f"Region edit (attempt {attempt}): lines shown {', '.join(seen)}"] + applied + problems)
    if problems:
        log.emit("edit_errors", phase="build", task=tid, attempt=attempt, errors=problems[:5])
    # nothing applied is no edit: the gate would judge the untouched code and call it partial (smoke 309a-p10 1)
    ran = bool(applied) or not (failed or spec.get("context_first") or checks)
    return ran, out + ("\n" + reply[-1500:] if not applied else "")

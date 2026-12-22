"""The Builder: edits code for one task, using Aider (https://aider.chat) driven by a free model.

Why Aider: it already solves "apply a model's code edits to files reliably" for open models
(search/replace diffs, a repo map, retries on malformed edits). We call it as a command-line tool:

    aider --model groq/<model> --message "<instruction>" --yes-always --no-auto-commits ... <files>

The factory, not Aider, owns git (commit / revert), tests and the gate.

Model names: our chain entries "provider:model" become Aider/LiteLLM names:
    groq:openai/gpt-oss-120b -> groq/openai/gpt-oss-120b
    openrouter:x/y:free      -> openrouter/x/y:free
    ollama:qwen2.5-coder:7b  -> ollama_chat/qwen2.5-coder:7b

Tokens: Aider prints "Tokens: 2.3k sent, 410 received." per model call; we add them up and emit an
llm_call event, so the dashboard counts the Builder's tokens like every other agent.

Mock mode (FACTORY_MOCK_LLM=1): writes canned files from llm/mock/builder/<task id>/ instead of calling
Aider, so the whole build loop can be tested and demonstrated without keys or network.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from core.events import EventLog
from core.settings import ROOT, config, env, mock_llm

PROVIDER_PREFIX = {"groq": "groq/", "openrouter": "openrouter/", "ollama": "ollama_chat/"}


def _model_settings(model: str, spec: dict) -> Path:
    """Aider model settings: cap the output tokens it asks for. Groq counts prompt + requested output against the
    free tier's 8K tokens per minute; asking for a model's full 16K output made every request "too large"."""
    from core.settings import path_setting
    p = path_setting("runs") / ".aider.model.settings.yml"
    extra = f"    max_tokens: {int(spec.get('max_output_tokens', 2500))}\n"
    if "gpt-oss" in model:
        # reasoning models spend output tokens on thinking first: with 2000 max and default effort they answered
        # with nothing ("has hit a token limit", 0 output; rehearsal 12 Dec, run 136d)
        # 3000, not more: Groq counts prompt + max_tokens against the 8K tokens a minute, and 4000 made requests
        # "too large" for gpt-oss (rehearsal 12 Dec, library run f00a); low effort needs little room to think
        extra = f"    max_tokens: {max(3000, int(spec.get('max_output_tokens', 2500)))}\n    reasoning_effort: low\n"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(f"- name: {model}\n  extra_params:\n{extra}", encoding="utf-8")
    return p


def aider_model(entry: str) -> str:
    provider, model = entry.split(":", 1)
    # any other provider is an OpenAI-compatible endpoint (e.g. the organizers' shared models): LiteLLM's
    # "openai/<model>" with OPENAI_API_BASE / OPENAI_API_KEY set for the Aider process (see build_task)
    return PROVIDER_PREFIX.get(provider, "openai/") + model


def migration_hint(part_dir: Path, files: list[str]) -> tuple[str, str | None]:
    """A task that changes a database schema file also needs a migration, but Aider's repo map does not show .sql
    migrations, so the model never saw them (practice runs 1a6e, 3004: the column was added to schema.ts only and
    every query failed). Returns (instruction line, latest migration file to read) or ("", None)."""
    if not any("schema" in Path(f).name.lower() for f in files):
        return "", None
    part_dir = Path(part_dir)
    for d in sorted([*part_dir.rglob("migrations"), *part_dir.rglob("drizzle")]):
        if not d.is_dir() or "node_modules" in d.parts or ".git" in d.parts:
            continue
        sql = sorted(f for f in d.iterdir() if f.is_file() and f.suffix == ".sql")
        if not sql:
            continue
        latest = sql[-1]
        rel_dir = d.relative_to(part_dir).as_posix()
        m = re.match(r"(\d+)", latest.name)
        nxt = f"{int(m.group(1)) + 1:0{len(m.group(1))}d}_<name>.sql" if m else "<next>_<name>.sql"
        return (f"DATABASE: this project builds its database from the SQL migrations in {rel_dir}/ (latest: "
                f"{latest.name}). Every schema change (new table or column) also needs a NEW migration file "
                f"{rel_dir}/{nxt} with the matching SQL (e.g. ALTER TABLE ... ADD COLUMN ...). Never edit an "
                f"existing migration." + (f" Also add its entry to {rel_dir}/meta/_journal.json." if (d / "meta" / "_journal.json").is_file()
                                            else ""), latest.relative_to(part_dir).as_posix())
    return "", None


AIDER_VERSION = "0.86.2"     # the version whose output this module parses (setup.ps1/.sh pin it; doctor checks)


def _tokens(text: str) -> tuple[int, int]:
    """Sum of Aider's "Tokens: 3.4k sent, 265 received." lines (also "..., 1.2k cache hit, 300 received.")."""
    sent = recv = 0
    for s, r in re.findall(r"Tokens:\s*([\d.,]+k?)\s*sent,(?:\s*[\d.,]+k?\s*cache [a-z]+,)*\s*([\d.,]+k?)\s*received",
                           text):
        sent += _num(s)
        recv += _num(r)
    return sent, recv


def _num(s: str) -> int:
    s = s.replace(",", "")
    return int(float(s[:-1]) * 1000) if s.endswith("k") else int(float(s))


def ollama_running() -> bool:
    import httpx
    try:
        return httpx.get((env("OLLAMA_BASE_URL") or "http://localhost:11434") + "/api/tags", timeout=2).status_code == 200
    except httpx.HTTPError:
        return False


def instruction(task: dict, criteria: list[dict], conventions: str, feedback: str | None,
                compact: bool = False) -> str:
    """compact: the builder's last size level, without the factory's general playbook (~340 tokens); the Rules line
    below keeps its essentials (rerun e06b, 14 Dec: a 9.5 KB page left a frontend task ~200 tokens over the limit)."""
    lines = [f"Implement this task in the existing project: {task['title']}", "",
             "Acceptance criteria this task must satisfy:"]
    lines += [f"- {c['id']}: {c['text']}" for c in criteria] or ["- (see title)"]
    from agents.base import playbook
    lines += ([] if compact else ["", playbook("builder")]) + ["", "Project conventions (follow them exactly):",
                                                               conventions.strip(), "",
              "Rules: change only what the task needs; keep existing tests passing and keep the texts, messages and "
              "behaviour they check exactly as they are; do NOT edit or delete tests; no placeholder code, no TODOs.",
              "Keep every search/replace block short: search only the lines that change plus a line of context, "
              "never a whole function or file (long replies get cut off at the output limit and change nothing).",
              "Do not ask for more files: the files you may edit are in the chat, and the repo map and any outlines "
              "show the rest. Asking makes the request too large for the model and nothing gets built; make the "
              "edits now with what you have."]
    if task.get("update_tests"):
        lines += ["", "A change request changed earlier behaviour. These existing test files check the OLD behaviour; "
                      "update the tests in them that contradict the change so they check the new behaviour, and keep "
                      "every other test in them unchanged (only these files): " + ", ".join(task["update_tests"])]
    if feedback and task.get("update_tests"):
        lines += ["", "Your previous attempt failed. Fix the code. A test may change ONLY if it is in the update files "
                      "listed above AND checks the old behaviour the change replaced. Failure details:", feedback]
    elif feedback:
        lines += ["", "Your previous attempt failed. Fix the code (never the tests). Failure details:", feedback]
    return "\n".join(lines)


# Groq answers a prompt bigger than the model's per-minute limit with "Request too large ... Limit 7000, Requested
# 14254". Aider treats it as a rate limit and retries with doubling waits for ~70 s, but the same prompt can never
# fit, so every retry is wasted (final run 12 Dec). A normal rate limit reads "Limit N, Used U, Requested M" and is
# not matched: waiting can help there.
TOO_LARGE = re.compile(r"Request too large|Limit (\d+), Requested (\d+)")


def _too_large_line(line: str) -> bool:
    m = TOO_LARGE.search(line)
    if not m:
        return False
    return m.group(1) is None or int(m.group(2)) > int(m.group(1))


def _kill_tree(p: subprocess.Popen) -> None:
    """Stop Aider and anything it started (on Windows the aider.exe launcher runs a python child)."""
    if p.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
    if p.poll() is None:
        p.kill()


def run_aider(cmd: list[str], cwd: Path, aider_env: dict, timeout: float = 600,
              stall: float = 0) -> tuple[str, int, bool]:
    """Run Aider, reading its output as it comes. Returns (output, exit code, cut_short).

    cut_short=True: the provider rejected the prompt as too large and we stopped Aider at once instead of letting
    it retry; the rejection then costs about one request instead of ~70 s."""
    import threading
    p = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         text=True, encoding="utf-8", errors="replace", bufsize=1,
                         env={**aider_env, "PYTHONUNBUFFERED": "1"})
    lines: list[str] = []
    hit = threading.Event()

    last_out = [time.monotonic()]

    def read() -> None:
        for line in p.stdout:
            lines.append(line)
            last_out[0] = time.monotonic()
            if not hit.is_set() and _too_large_line(line):
                hit.set()
    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    deadline = time.monotonic() + timeout
    timed_out = stalled = False
    while p.poll() is None:
        if hit.wait(0.2):
            break
        if time.monotonic() > deadline:
            timed_out = True
            break
        if stall and time.monotonic() - last_out[0] > stall:
            stalled = True
            break
    cut = hit.is_set() and p.poll() is None
    if cut or timed_out or stalled:
        _kill_tree(p)
    try:
        p.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass
    reader.join(timeout=5)
    out = "".join(lines)
    if timed_out:
        return out + f"\nAider timed out after {int(timeout)}s", -1, False
    if stalled:
        return out + f"\nAider stalled: no output for {int(stall)}s (the model is hanging); timed out", -1, False
    if cut:
        out += "\n[factory] stopped Aider after the first 'request too large' rejection: the same prompt cannot fit\n"
        return out, -1, True
    return out, p.returncode, False


def build_task(part_dir: Path, task: dict, criteria: list[dict], conventions: str, feedback: str | None,
               files: list[str], *, log: EventLog, attempt: int, existing_repo: bool = False,
               read_files: list[str] | None = None, timeout: float = 600.0,
               avoid_model: str | None = None, prefer_model: str | None = None) -> tuple[bool, str]:
    """read_files: reference docs Aider may read but not edit (e.g. the project's own pattern files)."""
    """Returns (ran_ok, output). ran_ok=False means Aider itself failed on every model (not a test failure)."""
    if mock_llm():
        return _mock_build(part_dir, task, log=log, attempt=attempt)
    if not shutil.which("aider"):
        return False, "Aider is not installed (run setup.ps1 / setup.sh)"
    spec = config("agents")["builder"]
    chain = config("models")["chains"][spec["model_chain"]]
    note, latest = migration_hint(part_dir, files)
    if note:
        read_files = list(read_files or []) + ([latest] if latest not in (read_files or []) else [])
    existing = [f for f in files if (part_dir / f).exists()]
    # the task's new files go in the chat too (Aider creates them empty): without them the model asked for the big
    # file it thought it had to edit (rerun ebdf, 14 Dec: autoPlan.ts missing -> "add voyages.ts to the chat")
    new = [f for f in files if not (part_dir / f).exists() and not is_test_file(f)]
    from core import guards
    base_map = int(spec.get("map_tokens_existing", 2048) if existing_repo else spec.get("map_tokens", 1024))
    usable = [e for e in chain if _usable(e, log, task["id"])]
    for e in [e for e in usable if guards.exhausted(e)]:
        log.emit("fallback", phase="build", task=task["id"], role="builder", skipped=e,
                 reason="daily limit used up until reset")
        usable.remove(e)
    if not usable:
        return False, "no builder model can be used (no API key set for any model in the coder chain)"
    # step down instead of hammering an API that must refuse: full prompt, then a smaller repo map and no reference
    # files, then no repo map and short feedback (Groq rejected all 19 builder calls of the 12 Dec run as too large)
    # one small pattern file (the new file's sibling: how this project queries its database, registers a route)
    # stays at the middle levels (rerun ebdf, 14 Dec: without it the model wrote Drizzle calls that do not compile)
    pattern = next((f for f in read_files or [] if not f.endswith(".md") and f != latest and (part_dir / f).is_file()
                    and (part_dir / f).stat().st_size <= PATTERN_MAX), None)
    keep = [f for f in (latest, pattern) if f]
    levels = [{"map": base_map, "read": list(read_files or []), "fb": 3500},
              {"map": min(base_map, 256), "read": keep, "fb": 1800},
              {"map": 0, "read": keep, "fb": 900},
              {"map": 0, "read": [], "fb": 900},
              # the test files leave the chat: they stay on disk and the gate runs them; the builder gets their names
              # and the failing tests (rerun e06b, 14 Dec: a 9.5 KB page + the test file fitted no free-tier model)
              {"map": 0, "read": [], "fb": 900, "no_tests": True}]
    chosen = None
    for n, lv in enumerate(levels):
        tests_out = [f for f in existing if lv.get("no_tests") and is_test_file(f)]
        if lv.get("no_tests") and not tests_out:
            continue
        msg = message(task, criteria, conventions, _short(feedback, lv["fb"]), bool(lv.get("no_tests")), note,
                      tests_out, new)
        lv["files"] = [f for f in existing if f not in tests_out] + new
        sizes = {e: request_tokens(part_dir, msg, lv["files"], lv["read"], lv["map"], reserved_output(e, spec))
                 for e in usable}
        fitting = [e for e in guards.demote_slow(guards.order_by_room(usable, max(sizes.values() or [0])))
                   if guards.fits(e, sizes[e], reserved_output(e, spec))]
        if fitting:
            chosen = (n, lv, msg, sizes, fitting)
            break
    if chosen is None:
        smallest = min(sizes.values() or [0])
        big = sorted(lv.get("files", existing), key=lambda f: -(part_dir / f).stat().st_size)[:2]
        why = (f"NO_MODEL_FITS: no model's request limit takes this task's smallest prompt (~{smallest} tokens with "
               f"the reply reserved); the largest files in it: "
               + ", ".join(f"{f} ({(part_dir / f).stat().st_size // 1024} KB)" for f in big))
        log.emit("fallback", phase="build", task=task["id"], role="builder", skipped=",".join(usable) or "-",
                 reason=why)
        return False, why
    n, lv, msg, sizes, chain = chosen
    if avoid_model and any(e.split(":", 1)[1] != avoid_model for e in chain):
        # the same failure twice with this model: another model goes first (another key of the same model would
        # only repeat it)
        chain = [e for e in chain if e.split(":", 1)[1] != avoid_model] + \
            [e for e in chain if e.split(":", 1)[1] == avoid_model]
    if prefer_model:
        # a person asked for this model (core/hints.py): it goes first if the prompt fits it
        pick = [e for e in chain if e == prefer_model or e.split(":", 1)[1] == prefer_model.split(":", 1)[-1]]
        if pick:
            chain = pick + [e for e in chain if e not in pick]
        else:
            log.emit("notice", phase="build", task=task["id"],
                     what=f"the model a person asked for ({prefer_model}) cannot take this prompt or has no key; "
                          f"using {chain[0]}")
    read_files = lv["read"]
    if n:
        log.emit("guard", phase="build", task=task["id"], guard="prompt shrunk",
                 what=f"no model could take the full prompt; level {n}: repo map {lv['map']}, "
                      f"{len(read_files)} reference file(s), feedback cut to {lv['fb']} chars"
                      + (", test files not in the chat (the gate still runs them)" if lv.get("no_tests") else "")
                      + f" (~{min(sizes[e] for e in chain)} tokens)")
    last = ""
    ends = time.monotonic() + max(timeout, 30.0)       # the whole attempt, every model of the chain, ends by then
    for i, entry in enumerate(chain):
        if ends - time.monotonic() < 30:
            last = last or "TIME_UP: no time left in this attempt for another model"
            break
        provider = entry.split(":", 1)[0]
        cmd = ["aider", "--model", aider_model(entry), "--message", msg, "--yes-always", "--no-auto-commits",
               "--no-dirty-commits", "--no-show-model-warnings", "--no-check-update", "--no-analytics",
               "--no-pretty", "--no-stream", "--no-auto-lint", "--no-auto-test", "--no-suggest-shell-commands",
               "--edit-format", spec.get("edit_format", "diff"), "--map-tokens",
               str(lv["map"]),
               *[a for f in (read_files or []) if (part_dir / f).exists() for a in ("--read", f)],
               "--model-settings-file", str(_model_settings(aider_model(entry), spec)),
               "--timeout", str(int(spec.get("request_timeout_seconds", 240))),
               *_ignore_big(part_dir, lv["files"] + list(read_files or [])),
               *lv["files"]]
        # BROWSER: a harmless command, so Aider cannot open Groq/Aider help pages in the user's browser on a 429
        aider_env = {**os.environ, "PYTHONIOENCODING": "utf-8",
                     "BROWSER": f'"{sys.executable}" -c "pass" %s'}
        if provider == "ollama":
            aider_env["OLLAMA_API_BASE"] = env("OLLAMA_BASE_URL") or "http://localhost:11434"
        elif provider not in PROVIDER_PREFIX:
            from llm.gateway import provider_endpoint
            base, key = provider_endpoint(provider)
            aider_env.update(OPENAI_API_BASE=base, OPENAI_API_KEY=key or "none")
        est = sizes[entry]
        if not guards.fits(entry, est, reserved_output(entry, spec)):          # a rejection earlier in this loop may have taught us its real limit
            log.emit("fallback", phase="build", task=task["id"], role="builder", skipped=entry,
                     reason=f"prompt too large for this model's per-minute limit (~{est} tokens estimated)")
            continue
        guards.pace(entry, est, guards.tpm_of(entry), log=log)
        t0 = time.monotonic()
        out, code, cut = run_aider(cmd, part_dir, aider_env, timeout=int(max(30, ends - time.monotonic())),
                                   stall=float(spec.get("stall_seconds", 300)))
        if "timed out" in out[-300:] or "Timeout" in out[-2000:]:
            guards.note_slow(entry)              # slow or hanging: last in the chain for a while
        sent, recv = _tokens(out)
        guards.record(entry, sent + recv)
        if out.count("Tokens:") == 1 and sent:   # one model call: learn how far our size estimate is off
            guards.calibrate(est - reserved_output(entry, spec), sent)
        from core.trail import save_prompt
        save_prompt(log, "builder", task.get("id") if isinstance(task, dict) else getattr(task, "id", None),
                    entry, "Aider instruction:\n\n" + msg + "\n\nFiles: " + " ".join(files), out[-20000:])
        from llm.gateway import key_id
        log.emit("llm_call", phase="build", task=task["id"], role="builder", chain=spec["model_chain"],
                 model=entry, key_id=key_id(entry), prompt_tokens=sent, completion_tokens=recv,
                 latency_ms=int((time.monotonic() - t0) * 1000), attempt=attempt)
        # Success = Aider applied edits, or the model answered without an API error (e.g. "already done";
        # the gate then decides). Only real API/connection errors move on to the next model: switching after a
        # successful edit would let a second model work on top of the first one's change (fixed 11 Dec).
        applied = "Applied edit" in out
        api_error = re.search(r"(RateLimitError|AuthenticationError|APIConnectionError|NotFoundError|"
                              r"ServiceUnavailableError|InternalServerError|Timeout|timed out|"
                              r"BadRequestError|ContextWindowExceededError)", out)
        # an empty answer is not an answer: "has hit a token limit" with ~0 output tokens, or nothing received at
        # all, moves on to the next model in the same try instead of spending the try (rehearsal 12 Dec, 136d)
        empty = not applied and ("hit a token limit" in out or (recv == 0 and sent == 0 and code == 0))
        if applied or (code == 0 and not api_error and not empty):
            LAST_MODEL[task["id"]] = entry.split(":", 1)[1]
            wanted = [f for f in asked_files(out, part_dir) if f not in files]
            if wanted and not applied:
                WANTED[task["id"]] = list(dict.fromkeys(WANTED.get(task["id"], []) + wanted))
            return True, out[-3000:]
        last = out[-1500:]
        wanted = [f for f in asked_files(out, part_dir) if f not in files]
        if wanted:
            WANTED[task["id"]] = list(dict.fromkeys(WANTED.get(task["id"], []) + wanted))
        guards.note_too_large(entry, out, est, reserved_output(entry, spec))
        if "RateLimitError" in out:
            guards.note_daily_limit(entry, out)
        if i + 1 < len(chain):
            log.emit("fallback", phase="build", task=task["id"], role="builder", frm=entry, to=chain[i + 1],
                     reason=last[-300:], **({"fail_fast": True} if cut else {}))
    return False, last


BIG_FILE = 6000          # bytes: an existing file this large leaves little of a free-tier request for anything else
PATTERN_MAX = 3000       # bytes: a pattern file kept at the smaller levels (~750 tokens)


def _ignore_big(part_dir: Path, keep: list[str]) -> list[str]:
    """["--aiderignore", file] hiding the part's big files that are not in the chat, so Aider cannot add one the
    model asks for and resend a request no model takes (reruns 041f, 48ae, ebdf: 12-20K tokens refused). The model's
    ask is still read (asked_files) and the file comes as an outline next attempt. The repo map loses those files too."""
    from core.repo import walk
    root = next((p for p in [part_dir, *part_dir.parents] if (p / ".git").exists()), None)
    if root is None:
        return []
    big = [f for f in walk(part_dir) if f not in keep and (part_dir / f).stat().st_size > BIG_FILE]
    if not big:
        return []
    out = part_dir / ".factory" / "aiderignore"
    out.parent.mkdir(exist_ok=True)
    out.write_text("".join("/" + (part_dir / f).resolve().relative_to(root.resolve()).as_posix() + "\n" for f in big),
                   encoding="utf-8")
    return ["--aiderignore", str(out.resolve())]


LAST_MODEL: dict = {}        # task id -> the model (without provider/key) whose edit the last attempt used
WANTED: dict = {}            # task id -> existing files the model asked to have in the chat (added next attempt)


def asked_files(out: str, part_dir: Path) -> list[str]:
    """Existing files the model asked for ("Please add these files to the chat", or Aider's own "Add file to the
    chat?" prompt), relative to part_dir. Aider adds them mid-call and resends a much larger request, which the size
    check never saw; the factory adds them itself next attempt, where they are counted."""
    found, asking = [], False
    lines = (out or "").splitlines()
    for i, line in enumerate(lines):
        cand = []
        if "Add file to the chat?" in line and i:
            cand.append(lines[i - 1])
        if re.search(r"\badd\b.*\bto the chat\b", line, re.I):
            asking = True                     # "Please add these files to the chat:" then one bullet per file
        elif asking and not re.match(r"\s*([*\-]|\d+\.)\s", line):
            asking = False
        if asking:
            cand += re.findall(r"`([^`\s]+\.[A-Za-z0-9]{1,5})`", line)
        for c in cand:
            c = c.strip().lstrip(">*-0123456789. ").strip("`'\" ").replace("\\", "/")
            if not c or " " in c:
                continue
            p = Path(c)
            rel = None
            for base in (part_dir, *part_dir.parents[:3]):
                if (base / p).is_file():
                    try:
                        rel = (base / p).resolve().relative_to(part_dir.resolve()).as_posix()
                    except ValueError:
                        rel = None
                    break
            if rel and rel not in found:
                found.append(rel)
    return found[:4]


TEST_RX = re.compile(r"(^|/)(tests?|__tests__|spec)/|\.(test|spec)\.|(^|/)test_[^/]*$|conftest\.py$")


def is_test_file(rel: str) -> bool:
    return bool(TEST_RX.search(rel))


def message(task: dict, criteria: list[dict], conventions: str, feedback: str | None, compact: bool, note: str,
            tests_out: list[str], new: list[str]) -> str:
    """The builder's message at one size level: build_task() sends it, smallest_prompt() counts it."""
    msg = instruction(task, criteria, conventions, feedback, compact=compact) + ("\n\n" + note if note else "")
    if tests_out:
        msg += ("\n\nThe tests for this task are in " + ", ".join(tests_out) + " (not shown, do not edit them): "
                "they must pass. Follow the acceptance criteria and the API contract exactly.")
    if new:
        msg += "\n\nNew file(s) to create, empty in the chat: " + ", ".join(new) + ". Put the task's new code there."
    return msg


def smallest_prompt(part_dir: Path, task: dict, criteria: list[dict], conventions: str,
                    files: list[str]) -> tuple[int, dict]:
    """Tokens of the builder's smallest prompt (the last level: no map, no reference or test files, no feedback,
    the reply reserved): the same message and files build_task() sends at that level. conventions must be the
    text the builder gets (core/build_loop.py: _call_conventions)."""
    spec = config("agents")["builder"]
    note, _ = migration_hint(part_dir, files)
    new = [f for f in files if not (part_dir / f).exists() and not is_test_file(f)]
    tests_out = [f for f in files if (part_dir / f).exists() and is_test_file(f)]
    msg = message(task, criteria, conventions, None, True, note, tests_out, new)
    existing = [f for f in files if (part_dir / f).exists() and not is_test_file(f)]
    return request_tokens(part_dir, msg, existing, [], 0, 0), spec


MARGIN = 1.2    # our chars/4 estimate was ~15% under what Aider sent (rerun e06b: ~3,640 estimated, 4,200 sent), + room


def smallest_fits(part_dir: Path, task: dict, criteria: list[dict], conventions: str, files: list[str],
                  margin: float = 1.0) -> bool:
    """Would the builder's smallest prompt (no repo map, no reference or test files, no feedback) fit at least one
    usable model? margin: the prompt counted this much larger, for decisions taken before any call has measured our
    estimate. True in mock mode, or when nothing can be judged."""
    if mock_llm():
        return True
    from core import guards
    spec = config("agents")["builder"]
    chain = [e for e in config("models")["chains"][spec["model_chain"]]
             if not (config("models")["providers"].get(e.split(":", 1)[0]) or {}).get("key_env")
             or env(config("models")["providers"][e.split(":", 1)[0]]["key_env"])]
    chain = [e for e in chain if not guards.exhausted(e)]
    if not chain:
        return True
    base, _ = smallest_prompt(part_dir, task, criteria, conventions, files)
    base = int(base * margin)
    return any(guards.fits(e, base + reserved_output(e, spec), reserved_output(e, spec)) for e in chain)


def reserved_output(entry: str, spec: dict) -> int:
    """Output tokens Aider asks for (see _model_settings): Groq counts them against the limit with the prompt."""
    n = int(spec.get("max_output_tokens", 2500))
    return max(3000, n) if "gpt-oss" in entry else n


def request_tokens(part_dir: Path, msg: str, files: list[str], read_files: list[str], map_tokens: int,
                   reserved: int) -> int:
    """Estimated size of one builder request as the provider counts it: instruction + files + repo map + Aider's own
    system prompt (~1500) + the reserved reply. Rough (chars / 4); guards.fits() applies the calibrated ratio."""
    size = sum((part_dir / f).stat().st_size for f in list(files) + list(read_files) if (part_dir / f).is_file())
    return (len(msg) + size) // 4 + map_tokens + 1500 + reserved


def _short(feedback: str | None, limit: int) -> str | None:
    """Failure feedback kept to a size: the start holds the lint/build errors and the failing tests."""
    if not feedback or len(feedback) <= limit:
        return feedback
    return feedback[:limit] + "\n... (rest of the failure output trimmed)"


def _usable(entry: str, log: EventLog, task_id) -> bool:
    provider = entry.split(":", 1)[0]
    key_env = (config("models")["providers"].get(provider) or {}).get("key_env")
    if key_env and not env(key_env):
        log.emit("fallback", phase="build", task=task_id, role="builder", skipped=entry, reason=f"no API key ({key_env})")
        return False
    if provider == "ollama" and not ollama_running():
        log.emit("fallback", phase="build", task=task_id, role="builder", skipped=entry,
                 reason="Ollama is not running on this machine")
        return False
    return True


def _mock_build(part_dir: Path, task: dict, *, log: EventLog, attempt: int) -> tuple[bool, str]:
    src = ROOT / "llm" / "mock" / "builder" / str(task["id"])
    written = []
    if src.exists():
        for f in src.rglob("*"):
            if f.is_file():
                dest = part_dir / f.relative_to(src)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(f, dest)
                written.append(str(f.relative_to(src)))
    log.emit("llm_call", phase="build", task=task["id"], role="builder", chain="coder", model="mock",
             prompt_tokens=1500, completion_tokens=400, latency_ms=1, attempt=attempt)
    return True, "mock builder wrote: " + ", ".join(written)

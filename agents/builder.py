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
    from core import guards
    p = path_setting("runs") / ".aider.model.settings.yml"
    # the reply size and request fields come from the model's own config (models.yaml limits: reply, params) and
    # from replies cut short (guards.note_reply_cut); `model` here is Aider's name, `entry` the chain's
    entry = spec.get("_entry", model)
    extra = f"    max_tokens: {reserved_output(entry, spec)}\n" + "".join(
        f"    {k}: {v}\n" for k, v in (guards.limits_of(entry).get("params") or {}).items())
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
    if not sent:        # a reply cut at its limit prints no "Tokens:" line, only "Input tokens: ~6,201 of 131,072"
        i = re.search(r"Input tokens:\s*~?([\d.,]+k?)", text)
        o = re.search(r"Output tokens:\s*~?([\d.,]+k?)", text)
        sent, recv = (_num(i.group(1)) if i else 0), (_num(o.group(1)) if o else 0)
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
    lines += ([] if compact else ["", playbook("builder")]) + (
        ["", "Project conventions (follow them exactly):", conventions.strip()] if conventions.strip() else []) + ["",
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
               avoid_model: str | None = None, prefer_model: str | None = None,
               check=None) -> tuple[bool, str]:
    """read_files: reference docs Aider may read but not edit (e.g. the project's own pattern files)."""
    """Returns (ran_ok, output). ran_ok=False means Aider itself failed on every model (not a test failure)."""
    if mock_llm():
        return _mock_build(part_dir, task, log=log, attempt=attempt)
    if not shutil.which("aider"):
        return False, "Aider is not installed (run setup.ps1 / setup.sh)"
    spec = config("agents")["builder"]
    chain = config("models")["chains"][spec["model_chain"]]
    from core import guards
    base_map = int(spec.get("map_tokens_existing", 2048) if existing_repo else spec.get("map_tokens", 1024))
    usable = [e for e in chain if _usable(e, log, task["id"])]
    for e in [e for e in usable if guards.exhausted(e)]:
        log.emit("fallback", phase="build", task=task["id"], role="builder", skipped=e,
                 reason="daily limit used up until reset")
        usable.remove(e)
    if not usable:
        return False, "no builder model can be used (no API key set for any model in the coder chain)"
    # every model gets the best prompt its request can hold: the required part, then optional parts by priority
    # (fixed shrink levels tuned on one repo and one model left a 9.5 KB page with no way in: rerun ebdf, 14 Dec)
    plans = {e: plan_prompt(part_dir, task, criteria, conventions, feedback, files, read_files, e, spec, base_map)
             for e in usable}
    sizes = {e: p["size"] for e, p in plans.items() if p}
    chain = guards.order_by_room(list(sizes), sizes)
    if spec.get("fullest_first") and chain:
        fullest = guards.fullest_first(chain, {e: plans[e]["missing"] for e in chain}, sizes)
        if fullest[0] != chain[0]:
            log.emit("guard", phase="build", task=task["id"], guard="fullest prompt first",
                     what=f"{fullest[0]} before {chain[0]}, whose prompt would leave out: "
                          + (", ".join(plans[chain[0]]["left_out"]) or "parts of the required context"))
        chain = fullest
    chain = guards.demote_slow(chain)

    def without_aider(ends: float, all_ruled_out: bool = True) -> tuple[bool, str] | None:
        """The region edit, for files no request holds whole; else NO_MODEL_FITS (None when a model could still fit)."""
        smallest = min(required_tokens(part_dir, task, criteria, conventions, files, e, spec) for e in usable)
        from agents import region_edit
        if region_edit.possible(part_dir, files):
            log.emit("guard", phase="build", task=task["id"], guard="region edit",
                     what=f"the files to edit do not fit any model's request whole (~{smallest} tokens): the model "
                          "edits the lines it picks from each large file" if not spec.get("context_first") else
                          "the files to edit do not fit Aider's request beside the task's contract, tests and data "
                          f"(~{smallest} tokens): edited by region, whole where the smaller request holds them")
            return region_edit.run(part_dir, task, criteria, conventions, feedback, files, usable, log=log,
                                   attempt=attempt, check=check, ends=ends)
        if not all_ruled_out:
            return None
        big = sorted([f for f in files if (part_dir / f).is_file()], key=lambda f: -(part_dir / f).stat().st_size)[:2]
        why = (f"NO_MODEL_FITS: no model's request limit takes this task's required prompt (~{smallest} tokens with "
               f"the reply reserved); the largest files in it: "
               + ", ".join(f"{f} ({(part_dir / f).stat().st_size // 1024} KB)" for f in big))
        log.emit("fallback", phase="build", task=task["id"], role="builder", skipped=",".join(usable) or "-",
                 reason=why)
        return False, why

    if not chain:
        return without_aider(time.monotonic() + timeout)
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
    first = plans[chain[0]]
    if first["left_out"]:
        log.emit("guard", phase="build", task=task["id"], guard="prompt shrunk",
                 what=f"the full prompt does not fit {chain[0]}; left out: {', '.join(first['left_out'])} "
                      f"(~{first['size']} tokens)")
    last = ""
    ends = time.monotonic() + max(timeout, 30.0)       # the whole attempt, every model of the chain, ends by then
    for i, entry in enumerate(chain):
        if ends - time.monotonic() < 30:
            last = last or "TIME_UP: no time left in this attempt for another model"
            break
        provider = entry.split(":", 1)[0]
        lv = plans[entry]
        msg, read_files = lv["msg"], lv["read"]
        cmd = ["aider", "--model", aider_model(entry), "--message", msg, "--yes-always", "--no-auto-commits",
               "--no-dirty-commits", "--no-show-model-warnings", "--no-check-update", "--no-analytics",
               "--no-pretty", "--no-stream", "--no-auto-lint", "--no-auto-test", "--no-suggest-shell-commands",
               "--edit-format", spec.get("edit_format", "diff"), "--map-tokens",
               str(lv["map"]),
               *[a for f in (read_files or []) if (part_dir / f).exists() for a in ("--read", f)],
               "--model-settings-file", str(_model_settings(aider_model(entry), {**spec, "_entry": entry})),
               "--timeout", str(int(spec.get("request_timeout_seconds", 240))),
               *_ignore_big(part_dir, lv["files"] + list(read_files or []), lv["room_left"]),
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
        if not guards.fits(entry, lv["size"], reserved_output(entry, spec)) or lv["reply"] != reserved_output(entry, spec):
            # a rejection earlier in this loop taught us a smaller limit, or a cut reply a bigger reply: plan again
            lv = plans[entry] = plan_prompt(part_dir, task, criteria, conventions, feedback, files, read_files,
                                            entry, spec, base_map)
            if not lv:
                log.emit("fallback", phase="build", task=task["id"], role="builder", skipped=entry,
                         reason="the required prompt is too large for this model's limit")
                continue
            msg, read_files = lv["msg"], lv["read"]
            cmd = cmd[:cmd.index("--map-tokens") + 1] + [str(lv["map"])] + [
                a for f in read_files if (part_dir / f).exists() for a in ("--read", f)] + \
                ["--model-settings-file", str(_model_settings(aider_model(entry), {**spec, "_entry": entry})),
                 "--timeout", str(int(spec.get("request_timeout_seconds", 240))),
                 *_ignore_big(part_dir, lv["files"] + read_files, lv["room_left"]), *lv["files"]]
            cmd[cmd.index("--message") + 1] = msg
        est = lv["size"]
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
        if not applied and "hit a token limit" in out:      # cut short: the model gets more room to answer
            n = guards.note_reply_cut(entry, int(spec.get("max_output_tokens", 2500)))
            log.emit("guard", phase="build", task=task["id"], guard="reply cut",
                     what=f"{entry}" + (" used its whole reply for thinking" if only_thinking(out) else
                                        "'s reply was cut at its limit")
                          + f"; this model now gets {n} reply tokens and a smaller prompt")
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
    # a limit or a bigger reply learned above can rule a model out by size: the smaller request, in this same attempt
    # (rerun 309a task 1: every model was ruled out this way and the task ended "stuck")
    ruled_out = [not plan_prompt(part_dir, task, criteria, conventions, feedback, files, read_files, e, spec, base_map)
                 for e in chain]
    if any(ruled_out) and ends - time.monotonic() >= 30:
        return without_aider(ends, all(ruled_out)) or (False, last)
    return False, last


def only_thinking(out: str) -> bool:
    """Aider's report of a reply that reached its limit without one token of answer."""
    return "token limit" in out and bool(re.search(r"Output tokens:\s*~?0\b", out))


def _ignore_big(part_dir: Path, keep: list[str], room_left: float) -> list[str]:
    """["--aiderignore", file] hiding the part's files that are not in the chat and would not fit in what is left of
    the model's request (room_left tokens), so Aider cannot add one the model asks for and resend a request no model
    takes (reruns 041f, 48ae, ebdf: 12-20K tokens refused). The model's ask is still read (asked_files) and the file
    comes whole or as an outline next attempt. The repo map loses those files too."""
    from core.repo import walk
    root = next((p for p in [part_dir, *part_dir.parents] if (p / ".git").exists()), None)
    if root is None or room_left == float("inf"):
        return []
    big = [f for f in walk(part_dir) if f not in keep and (part_dir / f).stat().st_size / 4 > room_left]
    if not big:
        return []
    from core.settings import path_setting       # outside the project: nothing of the factory's gets committed there
    import hashlib
    out = path_setting("runs") / f".aiderignore-{hashlib.sha1(str(part_dir.resolve()).encode()).hexdigest()[:10]}"
    out.parent.mkdir(parents=True, exist_ok=True)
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


def _sections(conventions) -> list[tuple[str, str]]:
    """Context as (name, text) sections in priority order; a plain string is one optional "conventions" section."""
    if isinstance(conventions, str):
        return [("conventions", conventions)] if conventions.strip() else []
    return [(n, t) for n, t in conventions or [] if t and t.strip()]


REQUIRED_SECTIONS = {"where"}     # "where the code goes" (a big file's new sibling): the edit depends on it
# required too with agents.builder.context_first: left out, a weak model invents the paths and fields, the types of the
# ids, the helpers it imports and what the tests check (rerun 309a and its baseline, 25 Dec: each broke a build)
CONTEXT_SECTIONS = {"API contract", "tests", "data model", "project files"}
CONTEXT_SHARE = 1 / 3             # of a model's request, for all of these together: the rest is for the code
MAPS = (2048, 1024, 512, 256)     # repo map sizes tried, largest first (never above the configured one)


def fit_context(conventions, entry: str, spec: dict) -> tuple[list[tuple[str, str]], set[str]]:
    """The context sections for this model and the names of the required ones. With `context_first` the required ones
    share CONTEXT_SHARE of its request: the short ones whole, the long ones cut at a line, none left out."""
    from core import guards
    secs = _sections(conventions)
    if not spec.get("context_first"):
        return secs, REQUIRED_SECTIONS
    text = dict(secs)
    left = guards.room(entry, reserved_output(entry, spec)) * 4 * CONTEXT_SHARE           # characters
    parts = sorted(CONTEXT_SECTIONS & set(text), key=lambda n: len(text[n]))
    for i, n in enumerate(parts):
        most = left / (len(parts) - i)
        if len(text[n]) > most:
            text[n] = text[n][:int(most)].rsplit("\n", 1)[0] + "\n... (cut: the rest does not fit)"
        left -= len(text[n])
    return list(text.items()), REQUIRED_SECTIONS | CONTEXT_SECTIONS


def unseen_tests(part_dir: Path, task: dict, files: list[str], secs: list[tuple[str, str]]) -> list[str]:
    """The task's test files that the context does not show: all of them without a "tests" section, else only the old
    tests the task may update (they must be in the chat to be edited)."""
    shown = "tests" in dict(secs)
    return [f for f in files if is_test_file(f) and (part_dir / f).exists()
            and (not shown or f in (task.get("update_tests") or []))]


def plan_prompt(part_dir: Path, task: dict, criteria: list[dict], conventions, feedback: str | None,
                files: list[str], read_files: list[str] | None, entry: str, spec: dict, base_map: int,
                margin: float | None = None) -> dict | None:
    """The best prompt this model's request can hold, or None when even the required part does not fit.
    Required: the task, its criteria and notes, the files to edit (whole) and the new files; with `context_first` also
    CONTEXT_SECTIONS and the failure details, all counted with `margin`. Then, best first, each
    only while it fits: the first two context sections (the task's part of the API contract, project conventions),
    failure details, the
    test files, the migration file, a pattern file, the other sections (outlines, UI card, design brief), the
    playbook, longer failure details, other reference files, the repo map. Optional parts are counted with `margin`
    (our estimate is only checked after the first call), the required part as it is."""
    from core import guards
    margin = MARGIN if margin is None else margin
    first = bool(spec.get("context_first"))
    secs, need = fit_context(conventions, entry, spec)
    note, latest = migration_hint(part_dir, files)
    existing = [f for f in files if (part_dir / f).exists()]
    tests = unseen_tests(part_dir, task, files, secs)
    edit = [f for f in existing if not is_test_file(f)]
    new = [f for f in files if not (part_dir / f).exists() and not is_test_file(f)]
    reads = [f for f in dict.fromkeys(([latest] if latest else []) + list(read_files or [])) if (part_dir / f).is_file()]
    r = reserved_output(entry, spec)
    p = {"secs": [n for n, _ in secs if n in need], "fb": 900 if first and feedback else 0, "tests": False,
         "reads": [], "playbook": False, "map": 0}

    def size(p) -> int:
        text = "\n\n".join(t for n, t in secs if n in p["secs"])
        msg = message(task, criteria, text, _short(feedback, p["fb"]) if p["fb"] else None, not p["playbook"], note,
                      [] if p["tests"] else tests, new)
        chat = edit + (tests if p["tests"] else []) + new
        return request_tokens(part_dir, msg, chat, p["reads"], p["map"], r), msg, chat

    def ok(p, m) -> bool:
        return guards.fits(entry, int((size(p)[0] - r) * m) + r, r)
    if not ok(p, margin if first else 1.0):         # a refused request costs the attempt; the region edit does not
        return None
    optional = [n for n, _ in secs if n not in need]
    pattern = next((f for f in reads if f != latest and not f.endswith(".md")), None)
    lead = 1 if first else 2                        # the conventions; the contract before them when it is optional
    steps = [(n, {"secs": [n]}) for n in optional[:lead]]
    steps += [("failure details", {"fb": 900})] if feedback and not p["fb"] else []
    steps += [("test files", {"tests": True})] if tests else []
    steps += [(latest, {"reads": [latest]})] if latest else []
    steps += [(pattern, {"reads": [pattern]})] if pattern else []
    steps += [(n, {"secs": [n]}) for n in optional[lead:]]
    steps += [("playbook", {"playbook": True})]
    steps += [("longer failure details", {"fb": n}) for n in (1800, 3500)] if feedback else []
    steps += [(f, {"reads": [f]}) for f in reads if f not in (latest, pattern)]
    steps += [("repo map", {"map": m}) for m in [base_map] + [m for m in MAPS if m < base_map] if m > 0]
    left_out, missing = [], []
    for name, add in steps:
        if "map" in add and p["map"]:
            continue                                # a larger map already fitted
        trial = {k: (v + add[k] if isinstance(v, list) and k in add else add.get(k, v)) for k, v in p.items()}
        fitted = ok(trial, margin)
        if "map" not in add:
            missing.append(not fitted)
        if fitted:
            p = trial
        elif name not in left_out:
            left_out.append(name)
    if p["map"]:                                    # a smaller map fitted
        left_out = [n for n in left_out if n != "repo map"]
    tokens, msg, chat = size(p)
    return {"msg": msg, "files": chat, "read": p["reads"], "map": p["map"], "size": tokens, "left_out": left_out,
            "reply": r,
            # to compare models: is required context cut, then each optional part by priority, then the repo map
            "missing": (any(t != dict(_sections(conventions))[n] for n, t in secs), *missing,
                        any("map" in add for _, add in steps) and not p["map"]),
            "room_left": guards.room(entry, r) - (tokens - r)}


def required_tokens(part_dir: Path, task: dict, criteria: list[dict], conventions, files: list[str],
                    entry: str, spec: dict) -> int:
    """Size of the required part of the builder's prompt for this model, its reply reserved."""
    secs, need = fit_context(conventions, entry, spec)
    note, _ = migration_hint(part_dir, files)
    new = [f for f in files if not (part_dir / f).exists() and not is_test_file(f)]
    tests = unseen_tests(part_dir, task, files, secs)
    edit = [f for f in files if (part_dir / f).exists() and not is_test_file(f)]
    msg = message(task, criteria, "\n\n".join(t for n, t in secs if n in need), None, True, note, tests, new)
    return request_tokens(part_dir, msg, edit + new, [], 0, reserved_output(entry, spec))


def smallest_prompt(part_dir: Path, task: dict, criteria: list[dict], conventions,
                    files: list[str]) -> tuple[int, dict]:
    """Tokens of the builder's required prompt without the reply (the same text plan_prompt() always sends)."""
    spec = config("agents")["builder"]
    return required_tokens(part_dir, task, criteria, conventions, files, "-", {**spec, "max_output_tokens": 0}), spec


MARGIN = 1.2    # our chars/4 estimate was ~15% under what Aider sent (rerun e06b: ~3,640 estimated, 4,200 sent), + room


def builder_models() -> list[str]:
    """The builder chain's models that have a key and are not used up for the day."""
    from core import guards
    spec = config("agents")["builder"]
    providers = config("models")["providers"]
    return [e for e in config("models")["chains"][spec["model_chain"]]
            if (not (providers.get(e.split(":", 1)[0]) or {}).get("key_env")
                or env(providers[e.split(":", 1)[0]]["key_env"])) and not guards.exhausted(e)]


def budget() -> float:
    """The most input tokens any builder model takes in one request, its reply set aside (inf: no limit known)."""
    from core import guards
    spec = config("agents")["builder"]
    return max((guards.room(e, reserved_output(e, spec)) for e in builder_models()), default=float("inf"))


def smallest_fits(part_dir: Path, task: dict, criteria: list[dict], conventions, files: list[str],
                  margin: float = 1.0) -> bool:
    """Can the builder take this task: does its required prompt fit at least one usable model (counted `margin`
    larger, for decisions taken before any call has measured our estimate), or can a region edit do it? True in mock
    mode, or when nothing can be judged."""
    if mock_llm():
        return True
    from core import guards
    spec = config("agents")["builder"]
    chain = builder_models()
    if not chain:
        return True
    if any(guards.fits(e, int((required_tokens(part_dir, task, criteria, conventions, files, e, spec)
                                - reserved_output(e, spec)) * margin) + reserved_output(e, spec),
                       reserved_output(e, spec)) for e in chain):
        return True
    from agents import region_edit
    return region_edit.possible(part_dir, files) and region_edit.fits(part_dir, task, criteria, files, chain, margin,
                                                                      conventions)


def reserved_output(entry: str, spec: dict) -> int:
    """Output tokens Aider asks for (see _model_settings): Groq counts them against the limit with the prompt."""
    n = int(spec.get("max_output_tokens", 2500))
    from core import guards
    return guards.reply_tokens(entry, n)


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

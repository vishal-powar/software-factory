"""Guards: checks without a model call that stop a known failure BEFORE tokens are spent on it
(guardrails in the tools, not only in the prompt). Each guard logs what it did, so the report shows it.

1. invented_texts()  After the Requirements Analyst, in an existing codebase: an exact text in quotes that appears
                     neither in the problem statement nor anywhere in the codebase is an invention. The criterion
                     keeps its meaning but loses the exact wording ("a suitable message"), so no test can pin it.
                     (Rehearsal 11 Dec: invented "No products found" fought the app's "No products yet.")
2. pace()            Before a model call: if this model already used close to its tokens-per-minute in the last
                     60 s, wait a few seconds instead of being rejected (Groq free tier: 8K/min per model; a
                     rejected Aider call lost ~70 s each time).
3. existing wins     In the build loop (core/build_loop.py): when the project's OWN tests keep regressing on a task,
                     the builder is told the existing test wins and a new test may stay failing; the task can then
                     be delivered as partial instead of stuck.
"""
from __future__ import annotations

import re
import time
from datetime import datetime, timezone
from pathlib import Path

QUOTED = re.compile(r"""["'“‘]([^"'“”‘’\n]{3,80})["'”’]""")


def _looks_like_code(s: str) -> bool:
    """Paths, routes, identifiers, numbers, CSS selectors and code are not 'texts' a user reads."""
    s = s.strip()
    if s.startswith(("/", ".", "#", "-", "$", "{", "<", "http")) or any(ch in s for ch in "=()_{}[];:"):
        return True
    if re.fullmatch(r"[a-z][A-Za-z0-9]*", s):          # a field or variable name: stock, inStock, price
        return True
    if re.fullmatch(r"[\d.,%]+", s) or re.fullmatch(r"[A-Z]{2,}[ -]?\d*", s):   # numbers, codes like AC-3, GET
        return True
    return False


def _corpus(ws: Path, limit_files: int = 4000) -> str:
    from core.repo import walk
    chunks, n = [], 0
    for rel in walk(ws, max_depth=7):
        if rel.endswith((".js", ".jsx", ".ts", ".tsx", ".vue", ".py", ".java", ".html", ".md", ".json", ".go",
                         ".cs", ".kt", ".rb", ".php", ".yml", ".yaml", ".txt")) and "lock" not in rel:
            try:
                chunks.append((Path(ws) / rel).read_text(encoding="utf-8", errors="replace").lower())
            except OSError:
                continue
            n += 1
            if n >= limit_files:
                break
    return "\n".join(chunks)


def invented_texts(reqs: dict, spec: str, ws: Path | None) -> tuple[dict, list[str]]:
    """Rewrite criteria whose quoted exact texts appear nowhere in the problem or the codebase.
    Returns (requirements, notes)."""
    known = spec.lower() + "\n" + (_corpus(ws) if ws else "")
    notes = []
    for c in reqs.get("criteria", []):
        text = c.get("text", "")
        new = text
        for m in QUOTED.finditer(text):
            inner = m.group(1).strip()
            if _looks_like_code(inner) or inner.lower().rstrip(".!") in known:
                continue
            # keep the meaning, drop the exactness: "An "Edit plan" mode" became "An a suitable text (exact wording
            # is free) mode" before (rerun 041f, 14 Dec), and nobody could tell what to build
            new = new.replace(m.group(0), f"{m.group(0)} (example wording; the exact text is free)", 1)
            notes.append(f"{c.get('id')}: invented text \"{inner}\" marked as example wording (not in the problem "
                         "or the codebase)")
        c["text"] = new
    return reqs, notes


# ---------------------------------------------------------------- pacing
_recent: dict[str, list[tuple[float, int]]] = {}


def record(model: str, tokens: int) -> None:
    _recent.setdefault(model, []).append((time.monotonic(), int(tokens)))


def pace(model: str, estimate: int, tpm: int | None, log=None, max_wait: float = 45.0) -> float:
    """Wait until `estimate` more tokens fit in this model's tokens-per-minute window. Returns seconds waited."""
    if not tpm or model.startswith(("ollama:", "mock")):
        return 0.0
    waited = 0.0
    while waited < max_wait:
        now = time.monotonic()
        window = [(t, n) for t, n in _recent.get(model, []) if now - t < 60]
        _recent[model] = window
        used = sum(n for _, n in window)
        if used + estimate <= tpm or not window:
            break
        wait = min(max(1.0, 60 - (now - window[0][0]) + 0.5), max_wait - waited)
        if log is not None:
            log.emit("rate_limit", model=model, wait_s=round(wait, 1), reason="pacing: tokens per minute",
                     used_last_minute=used, next_call=estimate)
        time.sleep(wait)
        waited += wait
    return waited


def wait_needed(model: str, estimate: int, tpm: int | None) -> float:
    """Seconds until `estimate` tokens fit in this model's minute (0 = fits now)."""
    if not tpm:
        return 0.0
    now = time.monotonic()
    window = [(t, n) for t, n in _recent.get(model, []) if now - t < 60]
    used = sum(n for _, n in window)
    if used + estimate <= tpm or not window:
        return 0.0
    freed, need = 0, used + estimate - tpm
    for t, n in window:                                   # oldest first: when enough has left the window
        freed += n
        if freed >= need:
            return max(0.0, 60 - (now - t) + 0.5)
    return 60.0


def order_by_room(chain: list[str], estimate: int | dict[str, int]) -> list[str]:
    """Models that can take the call NOW first (chain order kept among them), then the soonest free ones.
    Groq's free tier gives each model its own 8K tokens a minute: switching model beats waiting
    (rehearsal 11 Dec: waits of 45 s and Aider 429s while another model was idle).
    estimate: the call's tokens, or each model's own when their prompts differ."""
    size = estimate if isinstance(estimate, dict) else dict.fromkeys(chain, estimate)
    # Only models with a tokens-per-minute limit swap places. A model without one (e.g. a slow shared endpoint
    # listed last as a fallback) always "has room" and jumped ahead of Groq right after every Groq call
    # (practice run 7d88: 4-10 minutes on it instead of a 45 s wait): it keeps its place in the chain.
    limited = [i for i, e in enumerate(chain) if tpm_of(e)]
    scored = [(wait_needed(chain[i], size[chain[i]], tpm_of(chain[i])), i, chain[i]) for i in limited]
    ordered = iter(e for _, _, e in sorted(scored, key=lambda x: (x[0] > 0, x[0], x[1])))
    return [next(ordered) if i in limited else e for i, e in enumerate(chain)]


def fullest_first(chain: list[str], missing: dict[str, tuple], sizes: dict[str, int]) -> list[str]:
    """`chain` (as order_by_room left it) with the most complete prompt first; equal ones keep their order.
    missing: what each model's prompt leaves out, most important first (builder.plan_prompt), compared in that order.
    A model that has no room this minute is not put before a free one for its fuller prompt."""
    busy = {e for e in chain if wait_needed(e, sizes[e], tpm_of(e))}
    best_free = min((missing[e] for e in chain if e not in busy), default=())
    return sorted(chain, key=lambda e: max(missing[e], best_free) if e in busy else missing[e])


# ---------------------------------------------------------------- slow or hanging models
# A model that timed out or went silent is put last in its chain for a while (a shared endpoint under load answered
# in 4-10 minutes on 12 Dec; a hanging call held the attempt for the whole Aider timeout).
_slow: dict[str, float] = {}             # model -> epoch seconds until which it goes last


def note_slow(entry: str, minutes: float = 15.0) -> None:
    import time
    _slow[entry] = max(_slow.get(entry, 0), time.time() + minutes * 60)


def demote_slow(chain: list[str]) -> list[str]:
    import time
    now = time.time()
    return [e for e in chain if _slow.get(e, 0) <= now] + [e for e in chain if _slow.get(e, 0) > now]


# ---------------------------------------------------------------- fit-aware routing (final run 9baa, 12 Dec)
# Groq rejects a prompt bigger than a model's per-minute limit ("Request too large ... Limit 7000, Requested 14254")
# after ~70 s of retries. Remember what was rejected and how far our estimate undercounts, and skip models a prompt
# cannot fit instead of calling them again.
_too_large: dict[str, int] = {}          # model -> its limit as the API stated it
_too_large_kind: dict[str, str] = {}     # model -> "input" (an ITPM limit) or "total" (TPM, or not stated)
_ratio = [1.0]                           # real prompt size / our estimate, learned from rejections
_reply: dict[str, int] = {}              # model (without its key's provider) -> reply tokens it needs, learned


def reply_tokens(entry: str, default: int) -> int:
    """Reply tokens to ask this model for: what a cut reply taught us, else its configured `reply`, else default."""
    return _reply.get(entry.split(":", 1)[-1]) or int(limits_of(entry).get("reply") or default)


def note_reply_cut(entry: str, default: int) -> int:
    """A reply cut at its limit: the model needs more room to answer. 1.5x, at most half of what one request may
    hold (the rest stays for the prompt). Learned per model, not per key: another key of the same model would be cut
    the same way (smoke test 23 Dec: qwen cut at 2,000 on all three keys). Returns the new reply size."""
    now = reply_tokens(entry, default)
    caps = [c for c in (tpm_of(entry), limits_of(entry).get("context")) if c]
    cap = min(caps) // 2 if caps else now * 4
    _reply[entry.split(":", 1)[-1]] = new = max(now, min(cap, int(now * 1.5)))
    return new


MID_CALL_ADD = re.compile(r"Add (file|url) to the chat\?|Added .* to the chat\.(?! \(read-only\))")


def note_too_large(entry: str, output: str, estimate: int, reserved: int = 0) -> bool:
    """Remember the limit the API stated. Learn how far our estimate undercounts only when the rejected request was
    the one we estimated: not when Aider added files mid-call (rerun 48ae, 14 Dec: 6,100 tokens fitted, Aider added
    schema.ts and voyages.ts, 13,867 was refused, the factory learned "estimates are 1.94x low" and judged every later
    task too big). The stated "Requested" of an input limit is input only: compared with the estimate's input."""
    # Aider wraps long lines: "Limit 7000, \nRequested 12569" (rerun 041f, 14 Dec: the lesson was never learned)
    m = re.search(r"Limit (\d+),\s*Requested (\d+)", output or "")
    if not m:
        return False
    limit, requested = int(m.group(1)), int(m.group(2))
    if re.search(r"OTPM|output tokens per minute", output[max(0, m.start() - 200):m.start()]):
        # Groq's output limit says nothing about the prompt, and does not always hold: replies of 2,000 tokens passed
        # 26 times and were refused 7 times under "Limit 1000" (309a runs). Taken for the size of a whole request, it
        # left the model out for the rest of the run. Last in the chain for a minute instead.
        note_slow(entry, 1)
        return True
    _too_large[entry] = min(limit, _too_large.get(entry, limit))
    _too_large_kind[entry] = "input" if re.search(r"ITPM|input tokens per minute", output) else "total"
    # only the prompt is estimated; the reply asked for is exact. A total limit's "Requested" holds both, so the
    # reply comes off it before comparing (smoke test 23 Dec: requested/estimate with the reply in both learned
    # 1.21 for a 1.27 undercount, and the same refused request went to the model's other two keys)
    base = estimate - reserved
    if _too_large_kind[entry] != "input":
        requested -= reserved
    later = "Tokens:" in output[:m.start()] or MID_CALL_ADD.search(output[:m.start()])   # an earlier call went through
    if base > 0 and requested > 0 and not later:
        _ratio[0] = max(_ratio[0], min(RATIO_CAP, requested / base))
    return True


RATIO_CAP = 1.5     # no single rejection may make the factory count every later prompt more than 1.5x larger


def calibrate(estimated_prompt: int, actual_prompt: int) -> None:
    """Learn from a real call how far the chars/4 estimate is off (both ways, smoothed, never below 0.8)."""
    if estimated_prompt <= 0 or actual_prompt <= 0:
        return
    r = actual_prompt / estimated_prompt
    _ratio[0] = max(0.8, 0.7 * _ratio[0] + 0.3 * r) if r < _ratio[0] else max(_ratio[0], r)


def room(entry: str, reserved: int = 0) -> float:
    """The most input tokens (our chars/4 estimate) one request to this model may carry when `reserved` reply tokens
    are asked for: the smallest of its input-per-minute limit, its tokens-per-minute limit minus the reply, its
    context window minus the reply, and any limit the API itself stated; divided by how far our estimate undercounts
    (_ratio). Infinite when nothing is known. Groq counts the input alone against an input limit (ITPM) and input +
    reply against the token limit (TPM) (rerun e06b, 14 Dec: counting the reply twice left nothing fitting)."""
    itpm, tpm, ctx = itpm_of(entry), tpm_of(entry), limits_of(entry).get("context")
    if entry in _too_large:                       # what the API itself said
        if _too_large_kind.get(entry) == "input":
            itpm = min(itpm or _too_large[entry], _too_large[entry])
        else:
            tpm = min(tpm or _too_large[entry], _too_large[entry])
            itpm = min(itpm or _too_large[entry], _too_large[entry]) if not reserved else itpm
    caps = [c for c in (itpm, tpm and tpm - reserved, ctx and ctx - reserved) if c]
    return max(0.0, min(caps) / _ratio[0]) if caps else float("inf")


def fits(entry: str, estimate: int, reserved: int = 0) -> bool:
    """False when this prompt cannot fit the model's limits (so calling it only wastes time). estimate includes
    `reserved`, the reply tokens asked for."""
    return max(0, estimate - reserved) <= room(entry, reserved)


# ---------------------------------------------------------------- daily limit (tokens/requests per day)
# A 429 "Rate limit reached ... tokens per day (TPD) ... Please try again in 1h2m3.5s" means the model+key is used up
# until then: skip it instead of waiting and retrying every call. Saved to runs/_daily_limits.json so a resumed or
# next run on this machine knows too.
_exhausted: dict[str, float] = {}        # model -> epoch seconds when it may be used again


def _limits_file():
    from core.settings import ROOT, config
    return ROOT / config("factory")["paths"]["runs"] / "_daily_limits.json"


def _load_exhausted() -> None:
    import json
    import time
    try:
        data = json.loads(_limits_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    now = time.time()
    for k, v in (data or {}).items():
        if isinstance(v, (int, float)) and v > now:
            _exhausted[k] = max(_exhausted.get(k, 0), float(v))


def _wait_seconds(text: str) -> float:
    m = re.search(r"try again in\s+((?:\d+(?:\.\d+)?[hms]\s*)+)", text or "", re.I)
    if not m:
        return 3600.0
    total = 0.0
    for n, unit in re.findall(r"(\d+(?:\.\d+)?)([hms])", m.group(1)):
        total += float(n) * {"h": 3600, "m": 60, "s": 1}[unit]
    return total or 3600.0


def note_daily_limit(entry: str, text: str) -> bool:
    """Record a daily-limit refusal. True when text was one."""
    import json
    import time
    if not re.search(r"per day|\bTPD\b|\bRPD\b|daily", text or "", re.I):
        return False
    _exhausted[entry] = time.time() + _wait_seconds(text)
    try:
        f = _limits_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(_exhausted), encoding="utf-8")
    except OSError:
        pass
    return True


_dead: set[str] = set()                  # models the start-of-run check found unusable (bad key, gone, unreachable)


def mark_dead(entry: str) -> None:
    _dead.add(entry)


def exhausted(entry: str) -> bool:
    """True when the model cannot be used now: daily limit used up, or failed the start-of-run check."""
    import time
    if entry in _dead:
        return True
    if not _exhausted:
        _load_exhausted()
    return _exhausted.get(entry, 0) > time.time()


def limits_of(entry: str) -> dict:
    """config/models.yaml `limits` of one model: tpm, itpm (tokens / input tokens a minute), context (window)."""
    from core.settings import config
    return ((config("models").get("limits") or {}).get(entry) or {})


def itpm_of(entry: str) -> int | None:
    return limits_of(entry).get("itpm")


def tpm_of(entry: str) -> int | None:
    return limits_of(entry).get("tpm")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ---------------------------------------------------------------- criteria in the right part
API_RX = re.compile(r"\b(GET|POST|PUT|PATCH|DELETE)\s+/\S*|\bendpoint\b|\bAPI\b|status (code )?\d{3}|returns? (a )?\d{3}")
UI_RX = re.compile(r"\b(page|screen|button|checkbox|badge|input|search box|form|table|row|displays?|shows?|"
                   r"click|types?|rendered|visible|hidden|UI|list on)\b", re.I)


def part_of(text: str) -> str | None:
    """'backend' for an API-only criterion, 'frontend' for a UI-only one, None when it mentions both or neither."""
    api, ui = bool(API_RX.search(text)), bool(UI_RX.search(text))
    if api and not ui:
        return "backend"
    if ui and not api:
        return "frontend"
    return None


def route_criteria(sup, log=None) -> list[str]:
    """A frontend task cannot satisfy an API criterion (and the other way round): its test can never pass.
    Move such criteria to a task of the right part (a waiting one, or a new one placed before the frontend task).
    (Rehearsal 11 Dec: "GET /products?inStock=true" landed in the frontend change task -> always partial.)"""
    from core import state as st
    parts = set((sup.state.extra.get("parts") or {}).keys()) or {p.role for p in sup.blueprint().parts}
    if not {"backend", "frontend"} <= parts:
        return []
    reqs = sup.read_json("requirements.json")
    text = {c["id"]: c["text"] for c in reqs.get("criteria", [])}
    notes = []
    for t in list(sup.state.tasks):
        if t.status != "waiting":
            continue
        wrong = [c for c in t.criteria if part_of(text.get(c, "")) not in (None, t.part)]
        if not wrong:
            continue
        target_part = part_of(text[wrong[0]])
        target = next((x for x in sup.state.tasks if x.part == target_part and x.status == "waiting" and x.id != t.id),
                      None)
        if target is None:
            target = st.Task(id=max(x.id for x in sup.state.tasks) + 1, part=target_part, changes=list(t.changes),
                             title=f"{t.title} ({target_part} part)"[:160],
                             files=[])
            idx = sup.state.tasks.index(t)
            sup.state.tasks.insert(idx if target_part == "backend" else idx + 1, target)
        t.criteria = [c for c in t.criteria if c not in wrong]
        target.criteria += [c for c in wrong if c not in target.criteria]
        notes.append(f"{', '.join(wrong)} moved from task {t.id} ({t.part}) to task {target.id} ({target_part})")
        if not t.criteria:                       # nothing left for this task: it is not needed
            t.status, t.stuck_reason = "dropped", "its criteria belong to another part"
    if notes:
        sup.save()
        for n in notes:
            (log or sup.log).emit("guard", phase=sup.state.phase, guard="criteria in the right part", what=n)
    return notes


# --- guard "plain matchers" (rehearsal 12 Dec, run 136d) --------------------------------------------------------
# The test writer used jest-dom matchers (toBeChecked) in a Vitest project without @testing-library/jest-dom:
# "Invalid Chai property: toBeChecked" -> 3 tries wasted on code that was right. Rewritten mechanically, 0 tokens.
_E = r"expect\(((?:[^()]|\([^()]*\))+)\)"
_RX = r"(/(?:\\.|[^/\\\s])(?:\\.|[^/\\\n])*/[a-z]*)"      # a JS regex literal (no space after the slash: a division)
_MATCHERS = [
    (_E + r"\.not\.toBeInTheDocument\(\)", r"expect(\1).toBeNull()"),
    (_E + r"\.toBeInTheDocument\(\)", r"expect(\1).toBeTruthy()"),
    (_E + r"\.not\.toBeChecked\(\)", r"expect((\1).checked).toBe(false)"),
    (_E + r"\.toBeChecked\(\)", r"expect((\1).checked).toBe(true)"),
    (_E + r"\.not\.toBeDisabled\(\)", r"expect((\1).disabled).toBe(false)"),
    (_E + r"\.toBeDisabled\(\)", r"expect((\1).disabled).toBe(true)"),
    (_E + r"\.toBeEnabled\(\)", r"expect((\1).disabled).toBe(false)"),
    (_E + r"\.not\.toBeVisible\(\)", r"expect(\1).toBeFalsy()"),
    (_E + r"\.toBeVisible\(\)", r"expect(\1).toBeTruthy()"),
    (_E + r"\.toHaveTextContent\(" + _RX + r"\)", r"expect((\1).textContent).toMatch(\2)"),
    (r"\.toContain\(" + _RX + r"\)", r".toMatch(\1)"),          # no text contains a pattern: it could never pass
    (_E + r"\.toHaveTextContent\(([^()]*)\)", r"expect((\1).textContent).toContain(\2)"),
    (_E + r"\.toHaveValue\(([^()]*)\)", r"expect(String((\1).value)).toBe(String(\2))"),
    (_E + r"\.toHaveAttribute\(([^(),]*)\)", r"expect((\1).hasAttribute(\2)).toBe(true)"),
]
JEST_DOM = re.compile(r"\.(not\.)?(toBeInTheDocument|toBeChecked|toBeDisabled|toBeEnabled|toBeVisible|"
                      r"toHaveTextContent|toHaveValue|toHaveAttribute|toHaveClass|toHaveStyle)\(")


def plain_matchers(text: str, test_libs: list[str] | None) -> tuple[str, int]:
    """Rewrite jest-dom matchers to plain assertions when @testing-library/jest-dom is not installed (or not set up).
    Returns (new text, number of rewrites)."""
    if any("jest-dom" in x for x in (test_libs or [])) and "jest-dom" in text:
        return text, 0                               # installed and imported by the test: leave it
    n = 0
    for pat, rep in _MATCHERS:
        text, k = re.subn(pat, rep, text)
        n += k
    text = re.sub(r"^\s*import\s+['\"]@testing-library/jest-dom[^'\"]*['\"];?\s*\n", "", text, flags=re.M) \
        if not any("jest-dom" in x for x in (test_libs or [])) else text
    return text, n

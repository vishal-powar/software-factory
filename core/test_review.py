"""The Test Judge, before the build: is each new test a fair, correct check of its criterion?

Tests are the baseline the code is graded against, so they are settled BEFORE building and stay fixed after.
Final run fc61: tests called routes the app does not have, invented fields, and asserted a flag the code reports
about itself (expect(plan.safetySatisfied).toBe(true)); correct code could never pass, wrong code passed easily.

One verdict per test from a fixed list (VERDICTS), judged on intent, never on wording:
1. weak_patterns(): free regex checks (self-reported flags, empty checks, optimise without an exact answer);
2. judge(): one call to the reviewer chain (not the test writer's or the doctor's model) with the criteria, the API
   contract, the app's routes and test helper. Facts code can check (routes, the helper's prefix) are checked by code
   first (core/test_context.call_problems), so the judge is not asked to guess them;
3. contradictions(): one small call for API tests whose contract has a 409: does the test create what the call needs?
quality.test_review: "ai" (default) | "rules" | "off".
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


VERDICTS = ("ok", "wrong_call", "wrong_shape", "contradicts", "not_in_criterion", "over_specified", "weak", "unclear")
PROBLEMS = ("wrong_call", "wrong_shape", "contradicts", "not_in_criterion", "over_specified", "weak")
WRONG = ("wrong_call", "wrong_shape", "contradicts")          # the test cannot be right: dropped if a rewrite does not fix it
INSTRUCT = {
    "wrong_call": "call only routes the app defines (or the one the task adds, per the API contract), through the "
                  "project's test helper",
    "wrong_shape": "use exactly the paths, fields and statuses of the API contract",
    "contradicts": "the API contract answers this call with an error in the state the test sets up: first make the calls "
                   "that create the state a success needs, or expect the contract's error status. Never invent a route",
    "not_in_criterion": "remove the assertions the criterion does not ask for",
    "over_specified": "check the behaviour (a status, the one field that proves it, 'contains'), not exact text, "
                      "order or numbers the criterion does not give",
    "weak": "assert the real result, so a wrong implementation fails",
}


def _planned_call(evidence: str, planned: list[tuple[str, str]]) -> bool:
    """True when the judge's evidence names a call (METHOD /path) that the API contract plans."""
    from core.test_context import _matches, _norm
    for m in re.finditer(r"\b(GET|POST|PUT|PATCH|DELETE)\s+(/[^\s,;)]*)", evidence or ""):
        method, path = m.group(1), _norm(m.group(2))
        if any(pm == method and (_matches(pp, path) or _norm(pp) == path) for pm, pp in planned):
            return True
    return False


def state_errors(c: dict) -> list[tuple[str, str]]:
    """[(call, error)] of the contract's 409s: "409 no draft" depends on what was done before the call."""
    return [(f"{e.get('method', '')} {e.get('path', '')}".strip(), part.strip())
            for e in c.get("endpoints") or [] for part in re.split(r"[;\n]", str(e.get("errors") or ""))
            if re.search(r"\b409\b", part)]


def contradictions(sup, task, texts: dict[str, str]) -> list[dict]:
    """API tests that expect a success where the contract answers 409, because nothing in the test creates what the call
    needs: correct code can never pass them (309a task 2 approved a voyage without a plan). The model must copy the line
    that creates it; none means the test meets the error. Asked for a verdict, or for the status, the same model saw this
    in 1 of 8 tries: the test's title told it that there was a plan.
    shortcut: "already done" errors and other statuses are not checked; add them when a real test fails that way."""
    from agents.base import run_agent
    from core import contract
    errors = state_errors(contract.for_task(contract.load(sup.rd), task)) if getattr(task, "part", "") == "backend" else []
    # another task may add the call that creates the state: named, or the test writer invents one
    makers = [f"{e['method']} {e['path']} {e.get('request') or ''}".strip() for e in contract.load(sup.rd).get("endpoints") or []
              if str(e.get("method", "")).upper() not in ("", "GET")]
    out = []
    for rel, text in texts.items():
        if not errors:
            break
        reply = run_agent("test_state", {"errors": "\n".join(f"- {c}: {e}" for c, e in errors), "tests": text[:5000]},
                          log=sup.log, phase="build", task=task.id)
        for v in reply.get("checks") or []:
            if isinstance(v, dict) and v.get("kind") == "missing" and "line" in v and not v["line"] \
                    and str(v.get("expects"))[:1] == "2":
                out.append({"file": rel, "test": str(v.get("test", ""))[:160], "criterion": "", "verdict": "contradicts",
                            "evidence": f"{v.get('call')}: the API contract answers {v.get('error')}, and no line of the test "
                                        f"does this first: {v.get('needs')}; the test expects {v.get('expects')}"[:300],
                            "calls": [m for m in makers if not m.startswith(str(v.get("call")))]})
    return out


def judge(sup, task, criteria: list[dict], texts: dict[str, str], pdir=None, failure: str = "") -> list[dict]:
    """One call to the Test Judge. Returns one dict per test: file, test, criterion, verdict, evidence."""
    from agents.base import run_agent
    from core import contract
    app, planned = "", contract.routes(sup.rd)
    if pdir is not None:
        from core import test_context as tc
        from core.build_loop import _test_helpers
        # without the planned routes a judge spent its one verdict per test on "route not defined" (rerun 309a)
        soon = "Planned by the API contract (they exist when these tests run):\n" + "\n".join(
            f"{m} {p}" for m, p in planned) if planned else ""
        app = "\n\n".join(x for x in (tc.route_index(pdir, list(getattr(task, "files", []) or []), 1800), soon,
                                       _test_helpers(pdir, 1500)) if x)
    tests = "\n\n".join(f"--- {p} ---\n{t[:5000]}" for p, t in texts.items())
    if failure:
        tests += "\n\nHow these tests fail on the code built for them:\n" + failure[-1500:]
    out = run_agent("test_review", {
        "criteria": "\n".join(f"- {c['id']}: {c['text']}" for c in criteria),
        "contract": contract.text_for(sup.rd, task) or "(none)", "app": app or "(not available)", "tests": tests},
        log=sup.log, phase="build", task=task.id)
    found = []
    for v in out.get("tests") or []:
        if not isinstance(v, dict):
            continue
        verdict = str(v.get("verdict", "")).strip().lower()
        if verdict == "wrong_call" and _planned_call(str(v.get("evidence", "")), planned):
            # a fact code can check: the contract plans this route, a task adds it (rerun 041f, 14 Dec: the judge
            # called POST /voyages/:id/auto-plan "not defined" and every test of task 1 was dropped)
            sup.log.emit("guard", phase="build", task=task.id, guard="test judge",
                         what=f"verdict overruled: {str(v.get('evidence', ''))[:160]} -- the API contract plans this route")
            verdict = "ok"
        found.append({"file": str(v.get("file", "")), "test": str(v.get("test", ""))[:160],
                      "criterion": str(v.get("criterion", "")), "verdict": verdict if verdict in VERDICTS else "unclear",
                      "evidence": str(v.get("evidence", ""))[:300]})
    return found


def review(sup, task, criteria: list[dict], pdir, files: list[str]) -> list[dict]:
    """Verdicts that need a rewrite (PROBLEMS only), from the free checks and the judge. Never raises."""
    m = mode()
    if m == "off" or not files:
        return []
    texts = {}
    for rel in files:
        try:
            texts[rel] = (pdir / rel).read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
    found = [{"file": rel, "test": "", "criterion": "", "verdict": "weak", "evidence": w}
             for rel, t in texts.items() for w in weak_patterns(t, criteria)]
    if m == "ai":
        for check in (lambda: contradictions(sup, task, texts), lambda: judge(sup, task, criteria, texts, pdir)):
            try:
                found += check()
            except Exception as e:  # noqa: BLE001 - an optional check
                sup.log.emit("notice", phase="build", task=task.id, what=f"test judge skipped: {e}"[:200])
    out, seen = [], set()
    for v in found:
        k = (v["file"], v["test"], v["verdict"], v["evidence"])
        if v["verdict"] in PROBLEMS and k not in seen:
            seen.add(k)
            out.append(v)
    return out


def line(v: dict) -> str:
    return f"{v['file']}{' :: ' + v['test'] if v['test'] else ''} [{v['verdict']}] {v['evidence']}".strip()


def feedback(verdicts: list[dict]) -> str:
    """For the test writer: grouped by verdict, each group with one fixed instruction (no word-for-word demands)."""
    parts = ["A judge checked your tests against the criteria, the API contract and the app. Rewrite ONLY these; keep "
             "every other test as it is:"]
    for kind in PROBLEMS:
        group = [v for v in verdicts if v["verdict"] == kind]
        if group:
            parts.append(f"\n{kind} -> {INSTRUCT[kind]}:")
            parts += [f"- {line(v)}" for v in group[:8]]
            if calls := list(dict.fromkeys(c for v in group for c in v.get("calls") or [])):
                parts.append("  Calls the contract plans, one of them may create that state: " + "; ".join(calls[:8]))
    return "\n".join(parts)


def count_tests(text: str) -> int:
    return len(re.findall(r"^\s*(?:it|test)(?:\.\w+)?\(|^\s*(?:async\s+)?def test_|@Test\b|^func Test\w+\(",
                          text or "", re.M))

"""Fixes from the gap review of 13 Dec (one section per plan item)."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest


# ---------------------------------------------------------------- item 1: post-contest safe defaults
def test_push_only_when_asked():
    from core.supervisor import push_requested
    assert push_requested({"push": "yes"}) and push_requested({"push": "TRUE"}) and push_requested({"push": 1})
    assert not push_requested({}) and not push_requested({"push": "no"}) and not push_requested({"push": ""})


def test_target_branch_alone_does_not_push(tmp_path, monkeypatch):
    from core import supervisor
    rd = tmp_path / "r"
    rd.mkdir()
    sup = supervisor.Supervisor.__new__(supervisor.Supervisor)
    sup.rd = rd
    monkeypatch.setattr(supervisor, "config", lambda name: {"delivery": {"target_branch": "main"}})
    assert sup.target_branch() == "main"
    assert not sup.push_enabled()
    (rd / "options.json").write_text(json.dumps({"push": "yes"}), encoding="utf-8")
    assert sup.push_enabled()


def test_contest_config_is_safe_after_the_contest():
    from core.settings import config
    f = config("factory")
    assert not (f.get("delivery") or {}).get("target_branch")
    assert f["budgets"]["run_tokens"] <= 600000


# ---------------------------------------------------------------- item 2: a new test must fail before the build
class _Log:
    def __init__(self):
        self.events = []

    def emit(self, type_, **data):
        self.events.append((type_, data))


def _fake_sup(tmp_path, criteria_text="Generates a plan"):
    from types import SimpleNamespace
    rd = tmp_path / "run"
    (rd / "docs").mkdir(parents=True)
    (rd / "docs" / "requirements.json").write_text(json.dumps(
        {"criteria": [{"id": "AC-1", "text": criteria_text}]}), encoding="utf-8")
    sup = SimpleNamespace(rd=rd, log=_Log(), state=SimpleNamespace(extra={}, tasks=[]))
    sup.read_json = lambda name: json.loads((rd / "docs" / name).read_text(encoding="utf-8"))
    return sup


def _task(**kw):
    from core import state as st
    return st.Task(id=1, title="t", criteria=kw.get("criteria", ["AC-1"]), files=["app/x.py"], part="backend")


def _setup_writer(monkeypatch, tmp_path, pass_before):
    from core import build_loop
    calls = {"writer": 0}

    def fake_write(*a, **k):
        calls["writer"] += 1
        calls["feedback"] = k.get("feedback")
        return {"visible": [{"path": "x", "content": "def test_ac_1_x():\n    assert True\n"}], "held_back": []}
    monkeypatch.setattr(build_loop, "write_tests", fake_write)
    monkeypatch.setattr(build_loop, "_check_tests", lambda *a, **k: None)
    monkeypatch.setattr(build_loop, "_pre_build_results",
                        lambda pdir, prof, files: {f"{files[0]}::test_ac_1_x": pass_before} if files else {})
    monkeypatch.setattr(build_loop, "run_step", lambda *a, **k: build_loop.StepResult(ok=True))
    monkeypatch.setattr(build_loop.git, "commit", lambda *a, **k: None)
    pdir = tmp_path / "ws"
    pdir.mkdir()
    prof = {"test_one": "x", "new_test": "tests/test_task_{id}{n}.py", "held_back": False}
    return build_loop, calls, pdir, prof


def test_tests_passing_before_the_build_go_back_then_are_dropped(monkeypatch, tmp_path):
    build_loop, calls, pdir, prof = _setup_writer(monkeypatch, tmp_path, pass_before=True)
    sup = _fake_sup(tmp_path)
    files = build_loop._write_task_tests(sup, pdir, pdir, prof, _task(), [{"id": "AC-1", "text": "x"}], "")
    assert calls["writer"] == 2 and "ALREADY PASS" in calls["feedback"]
    assert files == [] and not (pdir / "tests/test_task_1.py").exists()
    assert any(t == "guard" and d["guard"] == "tests must fail first" for t, d in sup.log.events)


def test_failing_new_tests_are_kept(monkeypatch, tmp_path):
    build_loop, calls, pdir, prof = _setup_writer(monkeypatch, tmp_path, pass_before=False)
    files = build_loop._write_task_tests(_fake_sup(tmp_path), pdir, pdir, prof, _task(), [{"id": "AC-1", "text": "x"}], "")
    assert calls["writer"] == 1 and files == ["tests/test_task_1.py"]


def test_keep_working_criteria_may_pass_already(monkeypatch, tmp_path):
    build_loop, calls, pdir, prof = _setup_writer(monkeypatch, tmp_path, pass_before=True)
    sup = _fake_sup(tmp_path, criteria_text="Existing API tests continue to pass unchanged")
    files = build_loop._write_task_tests(sup, pdir, pdir, prof, _task(), [{"id": "AC-1", "text": "x"}], "")
    assert calls["writer"] == 1 and files == ["tests/test_task_1.py"]


# ---------------------------------------------------------------- item 3: new tests must run; test config protected
def _git_repo(tmp_path):
    import subprocess
    ws = tmp_path / "repo"
    ws.mkdir()
    for args in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"]):
        subprocess.run(["git", *args], cwd=ws, check=True)
    return ws


def _commit_all(ws, msg="c"):
    import subprocess
    subprocess.run(["git", "add", "-A"], cwd=ws, check=True)
    subprocess.run(["git", "commit", "-q", "-m", msg], cwd=ws, check=True)
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=ws, capture_output=True, text=True).stdout.strip()


def test_gate_fails_when_a_new_test_file_runs_nothing(monkeypatch, tmp_path):
    from core import build_loop
    pdir = tmp_path
    (pdir / "test").mkdir()
    (pdir / "test" / "task_1.test.ts").write_text("it('x', () => {})", encoding="utf-8")
    sup = _fake_sup(tmp_path)
    from types import SimpleNamespace
    sup.state = SimpleNamespace(extra={}, baseline_tests=["backend:test/a.test.ts::a"], tasks=[])
    sup.existing_repo = False
    results = {"test/a.test.ts::a": True}               # the new file is missing from the results
    monkeypatch.setattr(build_loop, "run_step", lambda pdir, prof, step, files=None:
                        build_loop.StepResult(ok=True, tests=dict(results), passed=1, total=1))
    ok, info, res = build_loop._gate(sup, "backend", pdir, {"test": "x"}, (), ("test/task_1.test.ts",))
    assert not ok and info["silent_tests"] == ["test/task_1.test.ts"] and "ran NO test" in res.output
    results["test/task_1.test.ts::x"] = True
    ok, info, _ = build_loop._gate(sup, "backend", pdir, {"test": "x"}, (), ("test/task_1.test.ts",))
    assert ok and info["silent_tests"] == []


def test_builder_changes_to_test_config_and_test_scripts_are_undone(tmp_path):
    from core import build_loop
    ws = _git_repo(tmp_path)
    (ws / "vitest.config.ts").write_text("export default { test: { include: ['test/**'] } }\n", encoding="utf-8")
    (ws / "package.json").write_text(json.dumps({"name": "a", "scripts": {"test": "vitest run", "dev": "vite"},
                                                 "dependencies": {}}, indent=2) + "\n", encoding="utf-8")
    base = _commit_all(ws)
    (ws / "vitest.config.ts").write_text("export default { test: { exclude: ['test/task_*'] } }\n", encoding="utf-8")
    (ws / "jest.config.js").write_text("module.exports = {}\n", encoding="utf-8")
    (ws / "package.json").write_text(json.dumps({"name": "a", "scripts": {"test": "echo ok", "dev": "vite --host"},
                                                 "dependencies": {"zod": "^3"}}, indent=2) + "\n", encoding="utf-8")
    sup = _fake_sup(tmp_path)
    build_loop._protect_tests(sup, ws, ws, {}, _task(), base, [])
    assert "include" in (ws / "vitest.config.ts").read_text(encoding="utf-8")
    assert not (ws / "jest.config.js").exists()
    pkg = json.loads((ws / "package.json").read_text(encoding="utf-8"))
    assert pkg["scripts"]["test"] == "vitest run"          # put back
    assert pkg["scripts"]["dev"] == "vite --host" and pkg["dependencies"] == {"zod": "^3"}   # kept


# ---------------------------------------------------------------- item 4: held-back tests get the load check
def test_broken_held_back_tests_are_not_kept(monkeypatch, tmp_path):
    build_loop, calls, pdir, prof = _setup_writer(monkeypatch, tmp_path, pass_before=False)
    prof["held_back"] = True
    monkeypatch.setattr(build_loop, "write_tests", lambda *a, **k: {
        "visible": [{"path": "x", "content": "def test_ac_1_x():\n    assert False\n"}],
        "held_back": [{"path": "a", "content": "GOOD"}, {"path": "b", "content": "BROKEN"}]})

    def check(pdir, prof, files, task_files=None):
        text = (pdir / files[0]).read_text(encoding="utf-8")
        return build_loop.StepResult(ok=False, output="SyntaxError") if "BROKEN" in text else None
    monkeypatch.setattr(build_loop, "_check_tests", check)
    sup = _fake_sup(tmp_path)
    build_loop._write_task_tests(sup, pdir, pdir, prof, _task(), [{"id": "AC-1", "text": "x"}], "")
    kept = sorted(f.read_text(encoding="utf-8") for f in (sup.rd / "held_back" / "backend").glob("*"))
    assert kept == ["GOOD"]
    assert not list((pdir / "tests").glob("heldback_*"))          # the temporary copies are gone
    assert any(d.get("guard") == "held-back tests load" for t, d in sup.log.events)


# ---------------------------------------------------------------- item 5: coverage recorded, not guessed
def test_coverage_from_recorded_test_files(tmp_path):
    from types import SimpleNamespace
    from core import build_loop
    (tmp_path / "test").mkdir()
    for f in ("task_1.test.ts", "task_2.test.ts"):
        (tmp_path / "test" / f).write_text("x", encoding="utf-8")
    sup = SimpleNamespace(state=SimpleNamespace(extra={"test_criteria": {"backend": {
        "test/task_1.test.ts": ["AC-3", "AC-4"], "test/task_2.test.ts": ["AC-11"], "test/gone.test.ts": ["AC-1"]}}}))
    res = build_loop.StepResult(ok=True, tests={"test/task_1.test.ts::plan > works": True,
                                                "test/task_1.test.ts::plan > best": True,
                                                "test/task_2.test.ts::approve": False}, passed=2, total=3)
    got = build_loop._recorded_coverage(sup, "backend", tmp_path, {}, res, ["AC-1", "AC-3", "AC-4", "AC-11"])
    assert got == {"AC-3", "AC-4"}          # task 2's test fails, the missing file counts for nothing


# ---------------------------------------------------------------- item 7: better context for the test writer
def _mini_api(tmp_path):
    d = tmp_path / "api"
    (d / "src" / "routes").mkdir(parents=True)
    (d / "src" / "db").mkdir(parents=True)
    (d / "test").mkdir()
    (d / "src" / "app.ts").write_text('app.register(voyageRoutes, { prefix: "/api" });\n', encoding="utf-8")
    (d / "src" / "routes" / "voyages.ts").write_text(
        "import x from 'y';\n" + "// filler\n" * 400 +
        'export const voyageRoutes = async (app) => {\n  app.get("/voyages", async () => []);\n'
        '  app.post("/voyages", async () => ({}));\n};\n', encoding="utf-8")
    (d / "src" / "db" / "seed.ts").write_text("export const users = [{ email: 'planner@x.test' }];\n", encoding="utf-8")
    (d / "test" / "operations.test.ts").write_text(
        "it('creates a voyage', async () => { await api(ctx).post('/voyages', {}); });\n", encoding="utf-8")
    (d / "test" / "auth.test.ts").write_text("it('logs in', () => {});\n", encoding="utf-8")
    return d


def test_route_index_finds_routes_and_prefix(tmp_path):
    from core import test_context as tc
    idx = tc.route_index(_mini_api(tmp_path))
    assert "src/routes/voyages.ts: GET /voyages, POST /voyages" in idx and "/api" in idx


def test_tests_are_chosen_by_content_not_only_name(tmp_path):
    from core import test_context as tc
    out = tc.tests_by_content(_mini_api(tmp_path), ["src/routes/voyages.ts"], "Voyage auto-plan endpoint")
    assert "operations.test.ts" in out and "auth.test.ts" not in out


def test_long_file_keeps_an_outline_instead_of_a_blind_cut():
    from core import test_context as tc
    text = "import a\n" + "x = 1\n" * 2000 + 'app.post("/voyages", h)\n'
    out = tc.fit_code(text, 1000)
    assert len(out) < 1300 and 'app.post("/voyages"' in out


def test_related_tests_include_routes_content_tests_and_seed(tmp_path):
    from core import build_loop
    d = _mini_api(tmp_path)
    out = build_loop._related_tests(d, _task_files(["src/routes/voyages.ts", "src/lib/autoPlan.ts"], "Voyage plan"))
    for want in ("ROUTES THE CODE DEFINES", "operations.test.ts", "SEED DATA", 'app.post("/voyages"'):
        assert want in out, want


def _task_files(files, title):
    from core import state as st
    return st.Task(id=1, title=title, criteria=["AC-1"], files=files, part="backend")


# ---------------------------------------------------------------- item 8: new tests checked against the app
def _helpers_api(d):
    (d / "test" / "helpers.ts").write_text(
        "export function api(ctx, role) { const call = (m) => (url, p) => ctx.app.inject({ method: m, "
        "url: `/api${url}` }); return { get: call('GET'), post: call('POST') }; }\n", encoding="utf-8")


def test_raw_url_and_missing_routes_are_found(tmp_path):
    from core import test_context as tc
    d = _mini_api(tmp_path)
    _helpers_api(d)
    helpers = (d / "test" / "helpers.ts").read_text(encoding="utf-8")
    bad = ('await ctx.app.inject({ method: "POST", url: "/voyages", payload: {} });\n'
           'await api(ctx).get("/terminals");\n'
           'await api(ctx).post(`/vessels/${id}/voyages`, {});\n')
    probs = tc.call_problems(bad, d, ["src/routes/voyages.ts"], "Voyage auto-plan", helpers)
    assert any("raw call without the prefix /api" in p for p in probs)
    assert any("/terminals" in p and "no such route" in p for p in probs)
    good = 'await api(ctx).post("/voyages", {}); await api(ctx).post(`/voyages/${id}/auto-plan`, {});'
    assert tc.call_problems(good, d, ["src/routes/voyages.ts"], "Voyage auto-plan", helpers) == []


def test_bad_calls_send_the_tests_back_once(monkeypatch, tmp_path):
    build_loop, calls, pdir, prof = _setup_writer(monkeypatch, tmp_path, pass_before=False)
    seen = []
    monkeypatch.setattr(build_loop, "_bad_calls", lambda p, t, f, *a: (seen.append(1) or ["POST /x: no such route"]))
    sup = _fake_sup(tmp_path)
    files = build_loop._write_task_tests(sup, pdir, pdir, prof, _task(), [{"id": "AC-1", "text": "x"}], "")
    assert calls["writer"] == 2 and "cannot work on the app" in calls["feedback"]
    assert files == ["tests/test_task_1.py"]        # second try: reported, not dropped


# ---------------------------------------------------------------- item 9: a safer test doctor
def test_all_unreachable():
    from core import build_loop
    info = {"failing_tests": ["t::a", "t::b"]}
    assert build_loop._all_unreachable("AssertionError: expected 404 to be 201\nAssertionError: expected 404 to be 201", info)
    assert not build_loop._all_unreachable("AssertionError: expected 404 to be 201\nexpected 3 to be 4", info)


def _doctor_setup(monkeypatch, tmp_path, new_content, after_tests):
    from core import build_loop
    import agents.base as base
    ws = _git_repo(tmp_path)
    (ws / "test").mkdir()
    (ws / "test" / "task_1.test.ts").write_text("OLD", encoding="utf-8")
    base_sha = _commit_all(ws)
    monkeypatch.setattr(base, "run_agent", lambda *a, **k: {"verdict": "test", "why": "w", "content": new_content})
    monkeypatch.setattr(build_loop, "_check_tests", lambda *a, **k: None)
    monkeypatch.setattr(build_loop, "_bad_calls", lambda p, t, f, *a: ["bad"] if "OLD" in (p / f[0]).read_text() else [])
    monkeypatch.setattr(build_loop, "run_step", lambda *a, **k: build_loop.StepResult(ok=True, tests=after_tests))
    info = {"failing_tests": ["test/task_1.test.ts::a", "test/task_1.test.ts::b"]}
    sup = _fake_sup(tmp_path)
    ok = build_loop._test_doctor(sup, ws, ws, {"test_one": "x"}, _task(), [], ["test/task_1.test.ts"], info, "out",
                                 base_sha)
    return ok, (ws / "test" / "task_1.test.ts").read_text(encoding="utf-8"), sup


def test_doctor_fix_is_kept_when_it_improves(monkeypatch, tmp_path):
    ok, text, _ = _doctor_setup(monkeypatch, tmp_path, "NEW", {"test/task_1.test.ts::a": False})
    assert ok and text == "NEW"


def test_doctor_fix_is_rejected_when_nothing_improves(monkeypatch, tmp_path):
    ok, text, sup = _doctor_setup(monkeypatch, tmp_path, "OLD still",
                                  {"test/task_1.test.ts::a": False, "test/task_1.test.ts::b": False})
    assert not ok and text == "OLD"
    assert any("correction rejected" in d.get("what", "") for t, d in sup.log.events)


# ---------------------------------------------------------------- item 10: API contract step
def test_contract_is_made_saved_and_used(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from core import contract, state as st
    import agents.base as base
    d = _mini_api(tmp_path)
    sup = _fake_sup(tmp_path, criteria_text="Clicking Generate plan creates a plan")
    sup.existing_repo = True
    sup.state = SimpleNamespace(tasks=[st.Task(id=1, title="Plan endpoint", criteria=["AC-1"],
                                               files=["src/routes/voyages.ts"], part="backend")],
                                extra={"profiles": {"backend": {}}, "part_dirs": {"backend": "."},
                                       "workspace": str(d)})
    sup.repo_context = lambda: "ctx"
    sup.run_id = "r-test"
    sup.doc = lambda name, text, phase: (sup.rd / "docs" / name).write_text(text, encoding="utf-8")
    seen = {}
    monkeypatch.setattr(base, "run_agent", lambda name, v, **k: seen.update(v) or {
        "endpoints": [{"task": 1, "method": "POST", "path": "/voyages/:id/auto-plan", "request": "{orderIds}",
                       "response": "200 {plan}"}],
        "api_criteria": {"AC-1": "POST /voyages/:id/auto-plan returns 200 with a plan"}})
    c = contract.make(sup)
    assert c, sup.log.events
    assert c["endpoints"][0]["path"] == "/voyages/:id/auto-plan" and "POST /voyages" in seen["routes"]
    assert "POST /voyages/:id/auto-plan" in (sup.rd / "docs" / "contract.md").read_text(encoding="utf-8")
    assert "API CONTRACT" in contract.text_for(sup.rd)
    crit = contract.api_criteria(sup.rd, [{"id": "AC-1", "text": "Clicking Generate plan creates a plan"}])
    assert "As API behaviour: POST /voyages/:id/auto-plan" in crit[0]["text"]


def test_contract_failure_never_stops_the_run(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from core import contract, state as st
    import agents.base as base
    sup = _fake_sup(tmp_path)
    sup.existing_repo = True
    sup.state = SimpleNamespace(tasks=[st.Task(id=1, title="t", criteria=["AC-1"], files=[], part="backend")],
                                extra={"profiles": {"backend": {}}, "part_dirs": {"backend": "."},
                                       "workspace": str(tmp_path)})
    sup.repo_context = lambda: ""
    sup.run_id = "r-test"

    def boom(*a, **k):
        raise RuntimeError("all models failed")
    monkeypatch.setattr(base, "run_agent", boom)
    assert contract.make(sup) == {} and contract.text_for(sup.rd) == ""


# ---------------------------------------------------------------- item 11: test review before the build
def test_weak_patterns_find_self_reported_flags_and_empty_checks():
    from core.test_review import weak_patterns
    fc61 = ("expect(body.plan.safetySatisfied).toBe(true);\n"
            "expect(typeof plan.netRevenueUsd).toBe(\"number\");\nexpect(plan.netRevenueUsd).toBeGreaterThanOrEqual(0);\n")
    crit = [{"id": "AC-4", "text": "The generated plan maximises net revenue"}]
    found = weak_patterns(fc61, crit)
    assert len(found) == 4, found                      # flag, typeof, >= 0, no exact answer for "maximises"
    good = "expect(plan.tanks[0].orderReference).toBe('HIGH');\nexpect(plan.netRevenueUsd).toBe(1800);\n"
    assert weak_patterns(good, crit) == []


def test_weak_tests_go_back_once(monkeypatch, tmp_path):
    build_loop, calls, pdir, prof = _setup_writer(monkeypatch, tmp_path, pass_before=False)
    from core import test_review
    monkeypatch.setattr(test_review, "review", lambda *a, **k: [
        {"file": "tests/test_task_1.py", "test": "test_ac_1", "criterion": "AC-1", "verdict": "weak",
         "evidence": "passes for anything"}])
    files = build_loop._write_task_tests(_fake_sup(tmp_path), pdir, pdir, prof, _task(), [{"id": "AC-1", "text": "x"}], "")
    assert calls["writer"] == 2 and "weak ->" in calls["feedback"] and files == ["tests/test_task_1.py"]


# ---------------------------------------------------------------- item 12: smaller prompt when nothing fits
def _builder_env(monkeypatch, sizes_by_map):
    from agents import builder
    from core import guards
    monkeypatch.setattr(builder, "mock_llm", lambda: False)
    monkeypatch.setattr(builder.shutil, "which", lambda name: "aider")
    for k in ("GROQ_API_KEY", "GROQ_API_KEY_2", "GROQ_API_KEY_3"):
        monkeypatch.setenv(k, "test-key")
    monkeypatch.setattr(guards, "_too_large", {})
    monkeypatch.setattr(guards, "_exhausted", {"-": 0})
    monkeypatch.setattr(guards, "_ratio", [1.0])
    monkeypatch.setattr(guards, "_recent", {})
    monkeypatch.setattr(guards, "pace", lambda *a, **k: 0.0)
    monkeypatch.setattr(builder, "request_tokens", lambda pdir, msg, f, r, map_tokens, reserved: sizes_by_map(map_tokens))
    cmds = []
    monkeypatch.setattr(builder, "run_aider", lambda cmd, cwd, env, timeout=600, **k: (
        cmds.append(cmd) or ("Applied edit to x\nTokens: 3.0k sent, 200 received.", 0, False)))
    monkeypatch.setattr("core.trail.save_prompt", lambda *a, **k: None)
    return builder, cmds


def test_builder_steps_down_to_a_prompt_that_fits(monkeypatch, tmp_path):
    builder, cmds = _builder_env(monkeypatch, lambda m: 0)
    # the message counts, and any repo map is far too big: the builder fills what fits, by priority
    monkeypatch.setattr(builder, "request_tokens", lambda pdir, msg, f, r, map_tokens, reserved:
                        len(msg) // 4 + 3800 + (20000 if map_tokens else 0) + reserved)
    log = _Log()
    ok, out = builder.build_task(tmp_path, {"id": 1, "title": "t"}, [], "", "x" * 9000, [], log=log, attempt=1,
                                 existing_repo=True, read_files=[])
    assert ok and len(cmds) == 1
    assert cmds[0][cmds[0].index("--map-tokens") + 1] == "0"
    assert any(d.get("guard") == "prompt shrunk" for t, d in log.events)
    msg = cmds[0][cmds[0].index("--message") + 1]
    assert "rest of the failure output trimmed" in msg                 # the feedback was cut, not dropped
    assert (len(msg) // 4 + 3800) * builder.MARGIN <= 6000            # and what is sent fits qwen (7K in, 8K - 2K)


def test_builder_says_when_no_model_can_fit(monkeypatch, tmp_path):
    builder, cmds = _builder_env(monkeypatch, lambda m: 50000)
    ok, out = builder.build_task(tmp_path, {"id": 1, "title": "t"}, [], "", None, [], log=_Log(), attempt=1)
    assert not ok and out.startswith("NO_MODEL_FITS") and cmds == []


def test_reserved_output_counts_the_bigger_gpt_oss_reply():
    from agents import builder
    assert builder.reserved_output("groq:openai/gpt-oss-120b", {"max_output_tokens": 2000}) == 3000
    assert builder.reserved_output("groq:qwen/qwen3.8-27b", {"max_output_tokens": 2000}) == 2000


def test_calibration_learns_both_ways(monkeypatch):
    from core import guards
    monkeypatch.setattr(guards, "_ratio", [1.0])
    guards.calibrate(1000, 1500)
    assert guards._ratio[0] == 1.5                       # an undercount is learnt at once
    guards.calibrate(1000, 1000)
    assert 1.0 < guards._ratio[0] < 1.5                  # an overcount only slowly


# ---------------------------------------------------------------- item 13: same fit check in the gateway
class _Resp:
    def __init__(self, code, text="", data=None):
        self.status_code, self.text, self._data, self.headers = code, text, data, {}

    def json(self):
        return self._data

    def raise_for_status(self):
        pass


def _gateway_env(monkeypatch, responses):
    from llm import gateway
    from core import guards
    monkeypatch.setattr(gateway, "mock_llm", lambda: False)
    for k in ("GROQ_API_KEY", "GROQ_API_KEY_2", "GROQ_API_KEY_3"):
        monkeypatch.setenv(k, "test-key")
    monkeypatch.setattr(guards, "_too_large", {})
    monkeypatch.setattr(guards, "_exhausted", {"-": 0})
    monkeypatch.setattr(guards, "_ratio", [1.0])
    monkeypatch.setattr(guards, "_recent", {})
    monkeypatch.setattr(guards, "pace", lambda *a, **k: 0.0)
    monkeypatch.setattr("core.trail.save_prompt", lambda *a, **k: None)
    calls = []

    def post(url, json=None, headers=None, timeout=None):
        calls.append(json["model"])
        return responses(json["model"], len(calls))
    monkeypatch.setattr(gateway.httpx, "post", post)
    monkeypatch.setattr(gateway.time, "sleep", lambda s: None)
    return gateway, calls


def test_gateway_skips_models_the_request_cannot_fit(monkeypatch):
    ok = _Resp(200, data={"choices": [{"message": {"content": "{}"}}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}})
    gateway, calls = _gateway_env(monkeypatch, lambda model, n: ok)
    big = [{"role": "user", "content": "x" * 25000}]           # ~7,750: over qwen 7,000, under gpt-oss 8,000
    log = _Log()
    gateway.call_model("coder", big, log=log, agent="t")
    assert calls and "qwen" not in calls[0]
    assert any(t == "fallback" and "too large" in d.get("reason", "") for t, d in log.events)


def test_gateway_moves_on_at_once_on_request_too_large(monkeypatch):
    ok = _Resp(200, data={"choices": [{"message": {"content": "{}"}}], "usage": {}})
    tl = _Resp(429, text="Request too large for model: Limit 8000, Requested 9500")
    gateway, calls = _gateway_env(monkeypatch, lambda model, n: tl if n == 1 else ok)
    gateway.call_model("planner", [{"role": "user", "content": "hi"}], log=_Log(), agent="t")
    assert len(calls) == 2                                     # no waiting and retrying the same model
    from core import guards
    assert any(v == 8000 for v in guards._too_large.values())


# ---------------------------------------------------------------- item 14: daily quota
def test_daily_limit_is_noted_saved_and_skipped(monkeypatch, tmp_path):
    from core import guards
    monkeypatch.setattr(guards, "_exhausted", {})
    monkeypatch.setattr(guards, "_limits_file", lambda: tmp_path / "_daily_limits.json")
    msg = ("Rate limit reached for model `qwen` on tokens per day (TPD): Limit 200000, Used 199000. "
           "Please try again in 1h2m3.5s.")
    assert guards.note_daily_limit("groq:q", msg)
    assert guards.exhausted("groq:q") and not guards.exhausted("groq2:q")
    assert 3700 < guards._exhausted["groq:q"] - __import__("time").time() <= 3724
    assert not guards.note_daily_limit("groq:q", "Rate limit reached on tokens per minute (TPM)")
    guards._exhausted.clear()
    assert guards.exhausted("groq:q")                       # loaded back from the file


def test_gateway_moves_on_at_once_on_a_daily_limit(monkeypatch, tmp_path):
    from core import guards
    ok = _Resp(200, data={"choices": [{"message": {"content": "{}"}}], "usage": {}})
    tpd = _Resp(429, text="Rate limit reached on tokens per day (TPD). Please try again in 20m.")
    gateway, calls = _gateway_env(monkeypatch, lambda model, n: tpd if n == 1 else ok)
    monkeypatch.setattr(guards, "_exhausted", {})
    monkeypatch.setattr(guards, "_limits_file", lambda: tmp_path / "_daily_limits.json")
    gateway.call_model("planner", [{"role": "user", "content": "hi"}], log=_Log(), agent="t")
    assert len(calls) == 2 and guards.exhausted("groq:openai/gpt-oss-120b")
    log = _Log()
    gateway.call_model("planner", [{"role": "user", "content": "hi"}], log=log, agent="t")
    assert any("daily limit" in d.get("reason", "") for t, d in log.events)   # skipped without a call


# ---------------------------------------------------------------- item 15: right-sized tasks
def test_split_big_keeps_order_and_renumbers():
    from core import sizing, state as st
    tasks = [st.Task(id=1, title="a", criteria=["AC-1"]),
             st.Task(id=2, title="b", criteria=[f"AC-{i}" for i in range(2, 9)], files=["x.ts"])]
    out, n = sizing.split_big(tasks, 3)
    assert n == 1 and [t.id for t in out] == [1, 2, 3, 4]
    assert [t.criteria for t in out[1:]] == [["AC-2", "AC-3", "AC-4"], ["AC-5", "AC-6", "AC-7"], ["AC-8"]]
    assert all(t.files == ["x.ts"] for t in out[1:]) and out[1].title == "b (part 1/3)"


def test_split_task_puts_the_rest_right_after():
    from core import sizing, state as st
    tasks = [st.Task(id=1, title="a", criteria=["AC-1", "AC-2", "AC-3"]), st.Task(id=2, title="b", criteria=["AC-4"])]
    new = sizing.split_task(tasks, tasks[0])
    assert tasks[0].criteria == ["AC-1", "AC-2"] and new.criteria == ["AC-3"] and new.id == 3
    assert [t.id for t in tasks] == [1, 3, 2]
    assert sizing.split_task(tasks, tasks[2]) is None


def test_smallest_fits_judges_the_smallest_prompt(monkeypatch, tmp_path):
    builder, _ = _builder_env(monkeypatch, lambda m: 0)
    monkeypatch.setattr(builder, "request_tokens", lambda *a, **k: 5000)
    assert builder.smallest_fits(tmp_path, {"id": 1, "title": "t"}, [], "", [])
    monkeypatch.setattr(builder, "request_tokens", lambda *a, **k: 50000)
    assert not builder.smallest_fits(tmp_path, {"id": 1, "title": "t"}, [], "", [])


# ---------------------------------------------------------------- item 16: attempts respect the deadline
def test_aider_gets_only_the_time_left(monkeypatch, tmp_path):
    builder, cmds = _builder_env(monkeypatch, lambda m: 3000)
    seen = []
    monkeypatch.setattr(builder, "run_aider", lambda cmd, cwd, env, timeout=600, **k: (
        seen.append(timeout) or ("Applied edit to x\nTokens: 3.0k sent, 200 received.", 0, False)))
    ok, _ = builder.build_task(tmp_path, {"id": 1, "title": "t"}, [], "", None, [], log=_Log(), attempt=1,
                               timeout=200)
    assert ok and seen and 170 <= seen[0] <= 200


def test_no_attempt_starts_without_time_to_finish(monkeypatch):
    from core import build_loop
    monkeypatch.setattr(build_loop, "config", lambda name: {"budgets": {"reserve_minutes": 6,
                                                                         "min_attempt_seconds": 180}})
    assert build_loop._reserve_s() == 360 and build_loop._min_attempt_s() == 180


# ---------------------------------------------------------------- item 17: resume keeps the deadline and resets
def _sup_for_time(tmp_path, monkeypatch, status, phases, saved=None, opts=None):
    import json as _j
    from types import SimpleNamespace
    from core import supervisor
    from core.guard import Guard
    rd = tmp_path / "run"
    rd.mkdir(exist_ok=True)
    (rd / "options.json").write_text(_j.dumps(opts or {"minutes": 60}), encoding="utf-8")
    sup = supervisor.Supervisor.__new__(supervisor.Supervisor)
    sup.rd = rd
    sup.state = SimpleNamespace(extra={"deadline": saved} if saved else {}, phases_done=phases, status=status)
    sup.guard = Guard(300, 1, 1, 1)
    sup._apply_time_options()
    return sup


def test_resume_keeps_the_saved_deadline(tmp_path, monkeypatch):
    import time
    first = _sup_for_time(tmp_path, monkeypatch, "created", [])
    saved = first.state.extra["deadline"]
    assert 3590 < first.guard.time_left() <= 3600
    saved = {**saved, "epoch": time.time() + 600}          # 50 minutes of the hour were used before the crash
    again = _sup_for_time(tmp_path, monkeypatch, "running", ["intake", "plan"], saved)
    assert 590 < again.guard.time_left() <= 600
    reopened = _sup_for_time(tmp_path, monkeypatch, "done", ["intake", "plan"], saved)     # change request
    assert reopened.guard.time_left() > 3500
    changed = _sup_for_time(tmp_path, monkeypatch, "stopped", ["intake"], saved, {"minutes": 90})
    assert changed.guard.time_left() > 5000


def test_resume_resets_the_workspace_to_green(tmp_path):
    from types import SimpleNamespace
    from core import supervisor, state as st
    ws = _git_repo(tmp_path)
    (ws / "a.txt").write_text("green", encoding="utf-8")
    green = _commit_all(ws)
    (ws / "a.txt").write_text("half-made", encoding="utf-8")
    (ws / "new.txt").write_text("x", encoding="utf-8")
    sup = supervisor.Supervisor.__new__(supervisor.Supervisor)
    sup.log, sup.save = _Log(), lambda: None
    sup.state = SimpleNamespace(extra={"workspace": str(ws)}, green_sha=green, phases_done=["plan"],
                                tasks=[st.Task(id=1, title="t", status="building"), st.Task(id=2, title="u", status="done")])
    sup._resume_workspace()
    assert (ws / "a.txt").read_text(encoding="utf-8") == "green" and not (ws / "new.txt").exists()
    assert [t.status for t in sup.state.tasks] == ["waiting", "done"]


# ---------------------------------------------------------------- item 18: keep the best attempt
def test_snapshot_and_restore_the_best_attempt(tmp_path):
    from core import build_loop
    from tools import git
    ws = _git_repo(tmp_path)
    (ws / "a.txt").write_text("base", encoding="utf-8")
    (ws / "old.txt").write_text("x", encoding="utf-8")
    base = _commit_all(ws)
    (ws / "a.txt").write_text("best", encoding="utf-8")
    (ws / "new.txt").write_text("n", encoding="utf-8")
    (ws / "old.txt").unlink()
    snap = build_loop._snapshot(ws, base)
    assert snap and git.head(ws) == base and (ws / "a.txt").read_text(encoding="utf-8") == "best"
    git.revert_to(ws, base)                                   # a later, worse attempt starts from the task base
    (ws / "a.txt").write_text("worse", encoding="utf-8")
    git.revert_to(ws, base)
    git._git(ws, "read-tree", "-m", "-u", base, snap)
    assert (ws / "a.txt").read_text(encoding="utf-8") == "best"
    assert (ws / "new.txt").exists() and not (ws / "old.txt").exists()


def test_partial_ok():
    from core.build_loop import _partial_ok
    good = {"regressions": 0, "lint_ok": True, "build_ok": True, "suite_ran": True, "failing": 2}
    assert _partial_ok(good) and not _partial_ok({**good, "regressions": 1}) and not _partial_ok({})


# ---------------------------------------------------------------- item 19: fixer; another model after a repeat
def test_fixer_feedback_sends_only_errors_and_files(monkeypatch, tmp_path):
    from core import build_loop
    import agents.base as base
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.ts").write_text("const x: number = 'a'\n", encoding="utf-8")
    seen = {}
    monkeypatch.setattr(base, "run_agent", lambda name, v, **k: seen.update(name=name, **v) or {
        "cause": "string assigned to a number", "instruction": "src/a.ts line 1: make x a number"})
    fb = ("Build errors:\nsrc/a.ts:1:7 - error TS2322: Type 'string' is not assignable to type 'number'.\n"
          "Found 1 error.\n" + "noise line\n" * 200)
    out = build_loop._fixer_feedback(_fake_sup(tmp_path), _task(), tmp_path, fb, ["src/a.ts"])
    assert seen["name"] == "fixer" and "noise" not in seen["failure"] and "const x" in seen["code"]
    assert out.startswith("The code does not compile/lint") and "make x a number" in out and "noise" not in out


def test_builder_puts_another_model_first(monkeypatch, tmp_path):
    builder, cmds = _builder_env(monkeypatch, lambda m: 3000)
    builder.build_task(tmp_path, {"id": 7, "title": "t"}, [], "", None, [], log=_Log(), attempt=2,
                       avoid_model="qwen/qwen3.8-27b")
    assert "qwen" not in cmds[0][cmds[0].index("--model") + 1]
    assert builder.LAST_MODEL[7] != "qwen/qwen3.8-27b"


# ---------------------------------------------------------------- item 20: slow or hanging model
def test_slow_models_go_last(monkeypatch):
    from core import guards
    monkeypatch.setattr(guards, "_slow", {})
    guards.note_slow("a:m")
    assert guards.demote_slow(["a:m", "b:m", "c:m"]) == ["b:m", "c:m", "a:m"]


def test_run_aider_stops_a_silent_process(tmp_path):
    import sys
    import time
    from agents import builder
    t0 = time.monotonic()
    out, code, cut = builder.run_aider([sys.executable, "-c", "print('hi', flush=True); import time; time.sleep(60)"],
                                       tmp_path, {}, timeout=60, stall=2)
    assert code == -1 and "stalled" in out and time.monotonic() - t0 < 20


def test_gateway_moves_on_after_a_timeout(monkeypatch):
    import httpx
    from core import guards
    ok = _Resp(200, data={"choices": [{"message": {"content": "{}"}}], "usage": {}})

    def resp(model, n):
        if n == 1:
            raise httpx.ReadTimeout("slow")
        return ok
    gateway, calls = _gateway_env(monkeypatch, resp)
    monkeypatch.setattr(guards, "_slow", {})
    gateway.call_model("planner", [{"role": "user", "content": "hi"}], log=_Log(), agent="t")
    assert len(calls) == 2
    assert guards._slow


# ---------------------------------------------------------------- item 21: task dependencies
def test_split_big_and_split_task_keep_dependencies():
    from core import sizing, state as st
    tasks = [st.Task(id=1, title="api", criteria=["AC-1", "AC-2", "AC-3", "AC-4"]),
             st.Task(id=2, title="ui", criteria=["AC-5"], depends_on=[1])]
    out, _ = sizing.split_big(tasks, 3)
    assert [t.id for t in out] == [1, 2, 3] and out[2].depends_on == [2]     # the last part of "api"
    new = sizing.split_task(out, out[1])
    assert new is None                                                          # one criterion: no split
    tasks = [st.Task(id=1, title="api", criteria=["AC-1", "AC-2"]), st.Task(id=2, title="ui", depends_on=[1])]
    new = sizing.split_task(tasks, tasks[0])
    assert tasks[2].depends_on == [1, new.id]


def test_a_task_whose_dependency_failed_is_skipped():
    from core import sizing, state as st
    tasks = [st.Task(id=1, title="api", status="stuck"), st.Task(id=2, title="ui", depends_on=[1]),
             st.Task(id=3, title="other", status="unverified"), st.Task(id=4, title="x", depends_on=[3])]
    assert sizing.blocked_by(tasks, tasks[1]) == [1] and sizing.blocked_by(tasks, tasks[3]) == []


# ---------------------------------------------------------------- item 22: stop the run's database at the end
def test_database_stop_runs_compose_down(monkeypatch, tmp_path):
    from core import database
    (tmp_path / "docker-compose.yml").write_text("services:\n  db:\n    image: postgres:17\n", encoding="utf-8")
    ran = []
    monkeypatch.setattr(database, "_run", lambda cmd, cwd, timeout=300: ran.append(cmd) or (True, ""))
    log = _Log()
    assert database.stop(tmp_path, log.emit) and "down" in ran[0] and "-v" not in ran[0]
    assert database.stop(tmp_path / "none", log.emit) and len(ran) == 1          # nothing to stop


def test_run_end_stops_the_database(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from core import database, supervisor
    (tmp_path / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    stopped = []
    monkeypatch.setattr(database, "stop", lambda ws, emit: stopped.append(ws) or True)
    sup = supervisor.Supervisor.__new__(supervisor.Supervisor)
    sup.log = _Log()
    sup.state = SimpleNamespace(extra={"workspace": str(tmp_path), "repo": "x"})
    monkeypatch.setattr(supervisor.Supervisor, "existing_repo", property(lambda self: True))
    sup._stop_database()
    assert stopped == [tmp_path]


# ---------------------------------------------------------------- item 23: Aider pinned; its output parsed
AIDER_OUT = """Aider v0.86.2
Model: groq/openai/gpt-oss-120b with diff edit format
Repo-map: using 256 tokens, auto refresh
Tokens: 3.4k sent, 265 received.
Applied edit to src/routes/voyages.ts
Tokens: 2.1k sent, 1.0k cache hit, 300 received.
"""


def test_aider_output_parsing():
    from agents import builder
    assert builder._tokens(AIDER_OUT) == (5500, 565)
    assert builder._tokens("Tokens: 12 sent, 3 received.") == (12, 3)
    assert "Applied edit" in AIDER_OUT
    tl = ("litellm.RateLimitError: RateLimitError: GroqException - Request too large for model `openai/gpt-oss-120b` "
          "... on tokens per minute (TPM): Limit 8000, Requested 9512")
    assert builder._too_large_line(tl)
    assert not builder._too_large_line("litellm.RateLimitError: ... tokens per minute (TPM): Limit 8000, Used 7900")


def test_setup_scripts_pin_the_parsed_aider_version():
    from agents.builder import AIDER_VERSION
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    for f in ("setup.ps1", "setup.sh"):
        assert f"aider-chat=={AIDER_VERSION}" in (root / f).read_text(encoding="utf-8")


# ---------------------------------------------------------------- item 24: model check at run start
def test_model_check_skips_unusable_models(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from core import guards, supervisor
    import llm.gateway as gw
    monkeypatch.setattr(guards, "_dead", set())
    monkeypatch.setattr(guards, "_slow", {})
    monkeypatch.setattr(guards, "_exhausted", {})
    monkeypatch.setattr(guards, "_limits_file", lambda: tmp_path / "_daily_limits.json")
    monkeypatch.setattr(supervisor, "config", lambda name: {"chains": {"a": ["p:good", "p:gone", "p:tpd"],
                                                                         "b": ["p:good", "p:minute"]}}
                        if name == "models" else {})
    monkeypatch.setattr("core.settings.mock_llm", lambda: False)
    answers = {"p:good": (True, "ok in 300 ms"), "p:gone": (False, "HTTP 404: model_not_found"),
               "p:tpd": (False, "HTTP 429: Rate limit reached on tokens per day (TPD). Please try again in 2h"),
               "p:minute": (False, "HTTP 429: Rate limit reached on tokens per minute (TPM)")}
    calls = []
    monkeypatch.setattr(gw, "check_model", lambda e: calls.append(e) or answers[e])
    sup = supervisor.Supervisor.__new__(supervisor.Supervisor)
    sup.log = _Log()
    sup._model_check()
    assert sorted(calls) == sorted(answers)                      # each model+key once
    assert guards.exhausted("p:gone") and guards.exhausted("p:tpd")
    assert not guards.exhausted("p:good") and not guards.exhausted("p:minute")
    ev = [d for t, d in sup.log.events if t == "model_check"][0]
    assert len(ev["unusable"]) == 2


# ---------------------------------------------------------------- item 25: factory keys out of project commands
def test_project_commands_do_not_see_factory_keys(monkeypatch, tmp_path):
    import sys
    from tools import runner
    monkeypatch.setenv("GROQ_API_KEY", "gsk_secret_value_123")
    monkeypatch.setenv("GH_TOKEN", "ghp_secret_value_456")
    monkeypatch.setenv("HARMLESS_SETTING", "kept")
    env = __import__("core.settings", fromlist=["x"]).project_env({"PORT": "1"})
    assert "GROQ_API_KEY" not in env and "GH_TOKEN" not in env
    assert env["HARMLESS_SETTING"] == "kept" and env["PORT"] == "1" and "PATH" in env
    prof = {"test": f'"{sys.executable}" -c "import os; print(os.environ.get(\'GROQ_API_KEY\', \'none\'))"',
            "results": "exit"}
    res = runner.run_step(tmp_path, prof, "test")
    assert "gsk_" not in res.output and "none" in res.output


# ---------------------------------------------------------------- item 26: reinstall after a manifest change
def test_reinstall_once_per_manifest_change(monkeypatch, tmp_path):
    from core import build_loop
    (tmp_path / "package.json").write_text('{"dependencies": {"zod": "^3"}}', encoding="utf-8")
    runs = []
    monkeypatch.setattr(build_loop, "run_step", lambda pdir, prof, step, *a: runs.append(step) or
                        build_loop.StepResult(ok=True, output=""))
    sup = _fake_sup(tmp_path)
    prof = {"install": "pnpm install"}
    assert build_loop._reinstall_if_needed(sup, "backend", tmp_path, tmp_path, prof, ["src/a.ts"], 1) is None
    assert runs == []                                                   # no manifest: no install
    build_loop._reinstall_if_needed(sup, "backend", tmp_path, tmp_path, prof, ["package.json"], 1)
    build_loop._reinstall_if_needed(sup, "backend", tmp_path, tmp_path, prof, ["package.json"], 1)
    assert runs == ["install"]                                          # the same content: once
    (tmp_path / "package.json").write_text('{"dependencies": {"zod": "^3", "nope-pkg": "9"}}', encoding="utf-8")
    monkeypatch.setattr(build_loop, "run_step", lambda *a: build_loop.StepResult(ok=False, output="404 nope-pkg"))
    fb = build_loop._reinstall_if_needed(sup, "backend", tmp_path, tmp_path, prof, ["package.json"], 1)
    assert fb and "install FAILED" in fb and "nope-pkg" in fb


# ---------------------------------------------------------------- item 27: toolchain check before the run
def test_tool_of_finds_the_program():
    from core.build_loop import _tool_of
    assert _tool_of("pnpm --filter api test") == "pnpm"
    assert _tool_of("cd api && mvn -q test") == "mvn"
    assert _tool_of(["go", "test", "./..."]) == "go"
    assert _tool_of("CI=1 npx vitest run") == "npx"
    assert _tool_of("") is None


def test_toolchain_missing_names_who_needs_it(monkeypatch, tmp_path):
    import shutil
    from types import SimpleNamespace
    from core import build_loop
    (tmp_path / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
    sup = SimpleNamespace(run_id="r-test", state=SimpleNamespace(extra={
        "workspace": str(tmp_path), "parts": {"backend": "existing", "frontend": "existing"},
        "part_dirs": {"backend": "api", "frontend": "web"},
        "profiles": {"backend": {"install": "pnpm install", "test": "pnpm test", "build": "tsc -p ."},
                     "frontend": {"install": "pnpm install", "test": "mvn test"}}}))
    have = {"tsc", "mvn"}
    monkeypatch.setattr(shutil, "which", lambda t: f"/bin/{t}" if t in have else None)
    missing = build_loop.toolchain_missing(sup, tmp_path)
    assert missing == ["pnpm (needed by backend install, backend test, frontend install)",
                       "docker (needed by the database (Docker Compose))"]


def test_builder_puts_the_model_a_person_asked_for_first(monkeypatch, tmp_path):
    # CLAUDE.md item 9: "use model X" in a hint must switch the model, not only reach the builder as text
    builder, cmds = _builder_env(monkeypatch, lambda m: 3000)
    builder.build_task(tmp_path, {"id": 8, "title": "t"}, [], "", None, [], log=_Log(), attempt=3,
                       prefer_model="openai/gpt-oss-120b", avoid_model="openai/gpt-oss-120b")
    assert cmds[0][cmds[0].index("--model") + 1].endswith("openai/gpt-oss-120b")


def test_a_persons_hint_reaches_the_test_doctor(monkeypatch, tmp_path):
    from core import build_loop
    import agents.base as base
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_task_1.py").write_text("def test_a():\n    assert False\n", encoding="utf-8")
    seen = {}
    monkeypatch.setattr(base, "run_agent", lambda name, v, **k: seen.update(name=name, **v) or {
        "verdict": "code", "why": "the test is right"})
    ok = build_loop._test_doctor(_fake_sup(tmp_path), tmp_path, tmp_path, {}, _task(), [{"id": "AC-1", "text": "x"}],
                                 ["tests/test_task_1.py"], {"failing_tests": ["tests/test_task_1.py::test_a"]},
                                 "assert False", "HEAD", hint="the test is wrong, the API is under /api")
    assert not ok and seen["name"] == "test_doctor" and "under /api" in seen["hint"]


def test_model_check_puts_much_slower_models_last(monkeypatch, tmp_path):
    # CLAUDE.md item 10: chains ordered by measured speed (a model 3x slower than the fastest, over 8 s, goes last)
    from core import guards, supervisor
    import llm.gateway as gw
    monkeypatch.setattr(guards, "_dead", set())
    monkeypatch.setattr(guards, "_slow", {})
    monkeypatch.setattr(supervisor, "config", lambda name: {"chains": {"a": ["p:slow", "p:fast", "p:ok"]}}
                        if name == "models" else {})
    monkeypatch.setattr("core.settings.mock_llm", lambda: False)
    answers = {"p:slow": (True, "ok in 12000 ms"), "p:fast": (True, "ok in 900 ms"), "p:ok": (True, "ok in 2500 ms")}
    monkeypatch.setattr(gw, "check_model", lambda e: answers[e])
    sup = supervisor.Supervisor.__new__(supervisor.Supervisor)
    sup.log = _Log()
    sup._model_check()
    assert guards.demote_slow(["p:slow", "p:fast", "p:ok"]) == ["p:fast", "p:ok", "p:slow"]
    ev = [d for t, d in sup.log.events if t == "model_check"][0]
    assert ev["seconds"] == {"p:slow": 12.0, "p:fast": 0.9, "p:ok": 2.5}

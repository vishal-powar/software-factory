"""Fixes from the rerun of the final (r-20261214-053959-041f, 14 Dec): every task ended stuck."""
import subprocess

from core import state as st


def test_too_large_is_learned_when_aider_wraps_the_line():
    from core import guards
    guards._too_large.pop("p:m", None)
    assert guards.note_too_large("p:m", "input tokens per minute (ITPM): Limit 7000, \nRequested 12569, please", 5825)
    assert guards._too_large["p:m"] == 7000 and not guards.fits("p:m", 7000)


def test_a_command_in_brackets_names_its_program():
    from core.build_loop import _tool_of
    assert _tool_of("(pnpm run typecheck) && (pnpm run build)") == "pnpm"
    assert _tool_of("cd apps/api && npm test") == "npm"


def _ts_repo(root):
    (root / "src" / "routes").mkdir(parents=True)
    (root / "src" / "lib").mkdir()
    for n in ("activity", "auth", "orders"):
        (root / "src" / "routes" / f"{n}.ts").write_text(
            'import { parse } from "../lib/validate.js";\nimport { offset } from "../lib/pagination.js";\n')
    for n in ("validate", "pagination", "errors", "money"):
        (root / "src" / "lib" / f"{n}.ts").write_text("export const x = 1;\n")
    (root / "src" / "app.ts").write_text("".join(f'import {{ r{n} }} from "./routes/{n}.js";\n'
                                                 for n in ("activity", "auth", "orders")))
    (root / "src" / "routes" / "orders.ts").write_text(
        'import { parse } from "../lib/validate.js";\nexport const routes = ["GET /orders"];\n'
        'app.get("/orders", h);\napp.post("/voyages/:id/cancel", h);\n')
    return root


def test_a_new_route_file_brings_the_file_that_registers_routes(tmp_path):
    from core import repo
    _ts_repo(tmp_path)
    # TypeScript ESM: "./routes/activity.js" is src/routes/activity.ts; lib/ is a helper folder, nothing to register
    assert repo.registration_files(tmp_path, ["src/routes/autoPlan.ts", "src/lib/autoPlan.ts"]) == ["src/app.ts"]
    assert "src/lib/validate.ts" in repo._imports_of(tmp_path, "src/routes/activity.ts")
    assert repo.registration_files(tmp_path, ["src/app.ts"]) == []            # nothing new: nothing added


def test_files_the_model_asks_for_are_added_next_attempt(tmp_path):
    from agents.builder import asked_files
    _ts_repo(tmp_path)
    out = ("Please add these files to the chat:\n*   `src/app.ts`\n*   `src/routes/orders.ts`\n"
           "src\\lib\\money.ts\nAdd file to the chat? (Y)es/(N)o [Yes]: y\n"
           "I will create `src/lib/autoPlan.ts` as a new file.\n")
    assert asked_files(out, tmp_path) == ["src/app.ts", "src/routes/orders.ts", "src/lib/money.ts"]


def test_routes_the_contract_plans_are_not_missing_routes(tmp_path):
    from core import test_context as tc
    from core.test_review import _planned_call
    text = ("await api(ctx).post(`/voyages/${id}/auto-plan`, {}); await api(ctx).post(`/voyages/${id}/approve-plan`, {});"
            " await api(ctx).post(`/voyages/${id}/nonsense`, {});")
    planned = [("POST", "/voyages/:id/approve-plan")]
    got = tc.call_problems(text, _ts_repo(tmp_path), ["src/routes/autoPlan.ts"], "Add the auto plan route",
                           planned=planned)
    if got:                                     # the route index found the app: only the made-up route is a problem
        assert len(got) == 1 and "nonsense" in got[0]
    assert _planned_call("POST /voyages/:id/approve-plan is not defined in the current routes", planned)
    assert not _planned_call("GET /voyages/:id/other is not defined", planned)


def _t(i, part, files, deps):
    return st.Task(id=i, title=f"t{i}", part=part, files=files, depends_on=deps)


def test_only_real_dependencies_block_a_task():
    from core import sizing
    tasks = [_t(1, "backend", ["src/routes/autoPlan.ts"], []),
             _t(2, "frontend", ["src/AutoPlanTab.tsx", "src/router.tsx"], [1]),
             _t(3, "frontend", ["src/AutoPlanTab.tsx"], [1, 2]),
             _t(4, "frontend", ["src/Help.tsx"], [2, 3])]
    exists = lambda part, f: f == "src/router.tsx"                               # noqa: E731
    notes = sizing.verify_deps(tasks, exists, has_contract=True)
    assert [(t.depends_on, t.soft_depends_on) for t in tasks] == [([], []), ([], [1]), ([2], [1]), ([], [])]
    assert any("2, 3 dropped" in n for n in notes)
    tasks[0].status = "stuck"
    assert sizing.blocked_by(tasks, tasks[1]) == [] and sizing.blocked_by(tasks, tasks[2]) == []
    tasks[1].status = "stuck"
    assert sizing.blocked_by(tasks, tasks[2]) == [2]                          # same file: truly blocked
    no_contract = [_t(1, "backend", ["a.ts"], []), _t(2, "frontend", ["b.tsx"], [1])]
    sizing.verify_deps(no_contract, exists, has_contract=False)
    assert no_contract[1].depends_on == [1]                                   # nothing to build against: stays


def test_existing_tests_keep_passing_is_not_a_task():
    from core.supervisor import REGRESSION_RX
    assert REGRESSION_RX.search("Existing tests for the application continue to pass.")
    assert REGRESSION_RX.search("All existing functionality keeps working")
    assert not REGRESSION_RX.search('Clicking "Approve plan" persists the plan to the voyage')


def test_an_earlier_runs_database_is_stopped_but_nothing_else(tmp_path, monkeypatch):
    from core import database
    (tmp_path / "docker-compose.yml").write_text(
        "services:\n  db:\n    image: postgres:17\n    ports:\n      - \"${DB_PORT:-5432}:5432\"\n")
    compose = database.compose_file(tmp_path)
    assert database.host_ports(compose, "db") == [5432]
    held = "r-20261212-121233-fc61-db-1|r-20261212-121233-fc61\nsomebody-pg|myproject\n"
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, held, ""))
    ran, said = [], []
    monkeypatch.setattr(database, "_run", lambda cmd, cwd, timeout=300: ran.append(cmd) or (True, ""))
    database.free_port_from_old_runs(tmp_path, compose, "db", lambda kind, **k: said.append((kind, k)))
    assert ran == ["docker compose -p r-20261212-121233-fc61 down"]          # only the factory run's container
    assert said[0][0] == "notice" and "fc61" in said[0][1]["what"] and "earlier" not in said[0][1]["what"]
    assert said[1][0] == "error" and "somebody-pg" in said[1][1]["error"]


def test_the_port_the_app_prints_is_checked(tmp_path):
    from tools.localrun import _ports_said
    log = tmp_path / "app.log"
    log.write_text('{"msg":"Server listening at http://127.0.0.1:4000"}\n  Local:   http://localhost:5173/\n')
    assert _ports_said(log) == [4000, 5173]
    assert _ports_said(tmp_path / "none.log") == []


def test_invented_text_keeps_its_meaning():
    from core import guards
    reqs = {"criteria": [{"id": "AC-9", "text": 'An "Edit plan" mode can be entered.'}]}
    out, notes = guards.invented_texts(reqs, "the planner can change the plan", None)
    assert out["criteria"][0]["text"] == 'An "Edit plan" (example wording; the exact text is free) mode can be entered.'
    assert notes and "example wording" in notes[0]


# ---------------------------------------------------------------- second rerun (r-20261214-073548-e06b)
def test_input_limit_and_total_limit_are_separate(monkeypatch):
    from core import guards
    monkeypatch.setattr(guards, "_ratio", [1.0])
    monkeypatch.setattr(guards, "itpm_of", lambda e: 7000 if "qwen" in e else None)
    monkeypatch.setattr(guards, "tpm_of", lambda e: 8000)
    assert guards.fits("groq:qwen", 8000, 2000)            # input 6,000 <= 7,000 and 8,000 <= 8,000
    assert not guards.fits("groq:qwen", 8100, 2000)        # 8,100 > 8,000
    assert not guards.fits("groq:qwen", 7200, 0)           # no reply asked: the input alone is over 7,000
    assert guards.fits("groq:gpt", 8000, 3000) and not guards.fits("groq:gpt", 8001, 3000)


def test_a_big_file_gives_way_to_a_new_file_and_its_registry(tmp_path):
    from core import build_loop
    from core import state as st
    _ts_repo(tmp_path)
    (tmp_path / "src" / "routes" / "voyages.ts").write_text("// big\n" + "x" * 11000)
    (tmp_path / "src" / "app.ts").write_text("".join(f'import {{ r{n} }} from "./routes/{n}.js";\n'
                                                     for n in ("activity", "auth", "orders", "voyages")))
    t = st.Task(id=1, title="Add backend auto-plan service and route", files=["src/routes/voyages.ts",
                                                                             "src/lib/validate.ts"])
    note = build_loop._place_in_new_file(tmp_path, t)
    assert t.files == ["src/lib/validate.ts", "src/routes/autoPlan.ts", "src/app.ts"]
    assert "src/routes/autoPlan.ts" in note and "Do not edit src/routes/voyages.ts" in note
    page = st.Task(id=2, title="Auto plan tab", files=["src/lib/money.ts"])
    (tmp_path / "src" / "lib" / "money.ts").write_text("y" * 9000)     # lib/ has no registry: it must stay
    assert build_loop._place_in_new_file(tmp_path, page) is None and page.files == ["src/lib/money.ts"]


def _build_one_until_tests(monkeypatch, tmp_path, fits):
    from types import SimpleNamespace
    from core import build_loop, repo
    from core import state as st
    t = st.Task(id=1, title="t", criteria=["AC-1", "AC-2", "AC-3"], files=["src/lib/validate.ts"])
    sup = SimpleNamespace(rd=tmp_path / "run", log=_Log(), existing_repo=True, save=lambda: None,
                          state=SimpleNamespace(extra={}, tasks=[t], current_task=None))
    monkeypatch.setattr(build_loop, "part_info", lambda s, r, k: (tmp_path, {}))
    monkeypatch.setattr(build_loop, "_criteria", lambda s, ids: [{"id": i, "text": i} for i in ids])
    monkeypatch.setattr(repo, "conventions", lambda *a, **k: "")
    monkeypatch.setattr(build_loop.builder_mod, "smallest_fits", lambda p, task, crit, conv, files, margin=1.0: fits(crit))
    monkeypatch.setattr(build_loop.builder_mod, "smallest_prompt", lambda *a: (8000, {}))
    wrote = []

    def stop(*a, **k):
        wrote.append(1)
        raise RuntimeError("tests")
    monkeypatch.setattr(build_loop, "_write_task_tests", stop)
    monkeypatch.setattr(build_loop.git, "head", lambda ws: "sha")
    try:
        build_loop.build_one(sup, tmp_path, t, "existing", None)
    except RuntimeError:
        pass
    return t, sup, wrote


class _Log:
    def __init__(self):
        self.events = []

    def emit(self, kind, **k):
        self.events.append((kind, k))


def test_no_split_and_no_tests_when_the_files_are_the_reason(monkeypatch, tmp_path):
    _ts_repo(tmp_path)
    t, sup, wrote = _build_one_until_tests(monkeypatch, tmp_path, lambda crit: False)
    assert len(sup.state.tasks) == 1 and t.status == "stuck" and not wrote
    assert "no model's request limit" in t.stuck_reason and "larger limit" in t.stuck_reason


def test_split_when_the_criteria_are_the_reason(monkeypatch, tmp_path):
    _ts_repo(tmp_path)
    t, sup, wrote = _build_one_until_tests(monkeypatch, tmp_path, lambda crit: len(crit) == 1)
    assert [x.criteria for x in sup.state.tasks] == [["AC-1"], ["AC-2"], ["AC-3"]] and wrote


def test_the_builders_last_level_leaves_the_tests_out(tmp_path):
    from agents import builder
    assert builder.is_test_file("test/task_1.test.ts") and builder.is_test_file("src/components/task_2.test.tsx")
    assert not builder.is_test_file("src/routes/voyages.ts")
    (tmp_path / "a.ts").write_text("x" * 400)
    (tmp_path / "test").mkdir()
    (tmp_path / "test" / "a.test.ts").write_text("y" * 4000)
    base, _ = builder.smallest_prompt(tmp_path, {"id": 1, "title": "t"}, [], "", ["a.ts", "test/a.test.ts"])
    with_tests = builder.request_tokens(tmp_path, builder.instruction({"id": 1, "title": "t"}, [], "", None, compact=True),
                                        ["a.ts", "test/a.test.ts"], [], 0, 0)
    assert 900 < with_tests - base < 1000      # the 4,000-character test file is not counted, its one-line note is


def test_fresh_check_uses_the_long_temp_path():
    import inspect
    from core import fresh_check
    assert ".resolve()" in inspect.getsource(fresh_check.run)


# ---------------------------------------------------------------- third rerun (r-20261214-083704-48ae)
def test_a_rejection_after_aider_added_files_teaches_no_ratio(monkeypatch):
    from core import guards
    monkeypatch.setattr(guards, "_ratio", [1.0])
    out = ("Please add these files to the chat:\n1. `apps/api/src/db/schema.ts`\nTokens: 6.1k sent, 81 received.\n"
           "apps\\api\\src\\db\\schema.ts\nlitellm.RateLimitError: input tokens per minute (ITPM): Limit 7000, "
           "Requested 13867, please reduce")
    assert guards.note_too_large("g:a", out, 7158, 2000)
    assert guards._ratio == [1.0] and guards._too_large["g:a"] == 7000      # the limit is kept, no ratio learned
    guards.note_too_large("g:b", "Request too large: (ITPM): Limit 7000, Requested 9000", 7000, 2000)
    assert guards._ratio == [1.5]                                           # 9000/5000 = 1.8, capped at 1.5


def test_a_big_asked_for_file_comes_as_an_outline(monkeypatch, tmp_path):
    from core import build_loop, repo
    from core import state as st
    from agents import builder
    (tmp_path / "src" / "db").mkdir(parents=True)
    cols = "".join(f"  col{i}: text(\"col{i}\").notNull(),\n" for i in range(250))
    (tmp_path / "src" / "db" / "schema.ts").write_text(
        'import { pgTable } from "drizzle-orm/pg-core";\nexport const voyages = pgTable("voyages", {\n' + cols + "});\n")
    (tmp_path / "src" / "small.ts").write_text("export const x = 1;\n")
    t = st.Task(id=9, title="t", files=["src/new.ts"])
    builder.WANTED[9] = ["src/db/schema.ts", "src/small.ts"]
    monkeypatch.setattr(builder, "budget", lambda: 6000.0)     # a quarter of it: 1,500 tokens (~6 KB)
    try:
        assert build_loop._wanted(tmp_path, t) == (["src/small.ts"], ["src/db/schema.ts"])
    finally:
        builder.WANTED.pop(9, None)
    o = repo.outline(tmp_path, "src/db/schema.ts")
    assert o.startswith('const voyages = pgTable("voyages", { col0 text, col1 text') and len(o) < 6100


def test_outline_lists_routes_at_any_depth(tmp_path):
    from core import repo
    (tmp_path / "r.ts").write_text('export const voyageRoutes = async (app) => {\n  app.get("/voyages", h);\n'
                                   '  app.post(`/voyages/:id/plan`, h);\n};\n')
    assert repo.outline(tmp_path, "r.ts").splitlines()[1:] == ["  GET /voyages", "  POST /voyages/:id/plan"]


# ---------------------------------------------------------------- fourth rerun (r-20261214-091215-ebdf)
def test_new_files_go_to_aider_and_big_files_are_hidden(monkeypatch, tmp_path):
    import subprocess as sp
    from tests.test_fixes_13dec import _builder_env, _Log as L
    builder, cmds = _builder_env(monkeypatch, lambda m: 7400)   # qwen: 5,400 of 6,000 input used, 600 left
    sp.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "src" / "routes").mkdir(parents=True)
    (tmp_path / "src" / "app.ts").write_text("x")
    (tmp_path / "src" / "routes" / "voyages.ts").write_text("y" * 11000)     # big: hidden from Aider's add-file
    ok, _ = builder.build_task(tmp_path, {"id": 1, "title": "t"}, [], "", None,
                               ["src/app.ts", "src/routes/autoPlan.ts"], log=L(), attempt=1, existing_repo=True)
    cmd = cmds[0]
    assert ok and cmd[-2:] == ["src/app.ts", "src/routes/autoPlan.ts"]      # the new file is in the chat
    assert "New file(s) to create" in cmd[cmd.index("--message") + 1]
    ignore = cmd[cmd.index("--aiderignore") + 1]
    assert open(ignore).read() == "/src/routes/voyages.ts\n"


def test_the_size_check_counts_what_the_builder_gets(tmp_path):
    from types import SimpleNamespace
    from core import build_loop, design
    from core import state as st
    run = tmp_path / "run"
    (run / "docs").mkdir(parents=True)
    (run / "docs" / "design.md").write_text("# Design\n" + "brief " * 400)
    sup = SimpleNamespace(rd=run, existing_repo=False)
    t = st.Task(id=1, title="t", part="frontend")
    conv = [("conventions", "CONV")]
    secs = build_loop._call_conventions(sup, tmp_path, t, "frontend", conv)
    look = design.text_for(run)
    assert look and secs == [("conventions", "CONV"), ("design brief", look)]   # the brief and polish bar are counted
    assert build_loop._call_conventions(sup, tmp_path, t, "backend", conv) == conv


def test_schema_outline_has_column_types(tmp_path):
    from core import repo
    (tmp_path / "s.ts").write_text('export const voyages = pgTable("voyages", {\n  id: serial("id").primaryKey(),\n'
                                   '  vesselId: text("vessel_id").notNull(),\n  status: voyageStatus("status"),\n});\n')
    assert repo.outline(tmp_path, "s.ts") == 'const voyages = pgTable("voyages", { id serial, vesselId text, status voyageStatus }'


def test_the_pattern_file_comes_before_other_reference_files(monkeypatch, tmp_path):
    from tests.test_fixes_13dec import _builder_env, _Log as L
    builder, cmds = _builder_env(monkeypatch, lambda m: 0)
    # each reference file costs 1,500 tokens and any repo map 20,000: one reference file fits (qwen: 6,000 / 1.2)
    monkeypatch.setattr(builder, "request_tokens", lambda pdir, msg, f, r, map_tokens, reserved:
                        3000 + 1500 * len(r) + (20000 if map_tokens else 0) + reserved)
    (tmp_path / "activity.ts").write_text("app.db.select()" * 10)
    (tmp_path / "guide.md").write_text("docs")
    builder.build_task(tmp_path, {"id": 1, "title": "t"}, [], "", None, [], log=L(), attempt=1,
                       existing_repo=True, read_files=["guide.md", "activity.ts"])
    cmd = cmds[0]
    assert cmd[cmd.index("--map-tokens") + 1] == "0"
    assert [cmd[i + 1] for i, a in enumerate(cmd) if a == "--read"] == ["activity.ts"]   # the pattern, not the doc


def test_sizecheck_reports_each_open_task(monkeypatch, tmp_path, capsys):
    import json
    import factory
    from core import state as st, supervisor
    rd = tmp_path / "r-1"
    (rd / "docs").mkdir(parents=True)
    (rd / "docs" / "requirements.json").write_text(json.dumps({"criteria": [{"id": "AC-1", "text": "list items"}]}))
    ws = tmp_path / "ws"
    (ws / "backend" / "app").mkdir(parents=True)
    (ws / "backend" / "app" / "main.py").write_text("app = 1\n")
    state = st.RunState(run_id="r-1", tasks=[st.Task(id=1, title="list", part="backend", criteria=["AC-1"],
                                                       files=["app/main.py", "app/routes/items.py"]),
                                               st.Task(id=2, title="old", part="backend", status="done")])
    state.extra.update(workspace=str(ws), parts={"backend": "python-fastapi"})
    st.save(rd, state)
    monkeypatch.setattr(supervisor, "run_dir_for", lambda rid: rd)
    monkeypatch.delenv("FACTORY_MOCK_LLM", raising=False)
    assert factory.cmd_sizecheck(type("A", (), {"run_id": "r-1"})()) == 0
    out = capsys.readouterr().out
    assert "task 1 backend  FITS" in out and "app/main.py, app/routes/items.py" in out and "task 2" not in out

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
    assert said[0][0] == "notice" and "fc61" in said[0][1]["what"]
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

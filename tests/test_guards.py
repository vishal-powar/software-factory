"""Playbooks and guards (core/guards.py, standards/skills/agents/)."""

import pytest


def test_invented_text_is_removed_but_real_texts_stay(tmp_path):
    from core.guards import invented_texts
    (tmp_path / "ProductList.jsx").write_text("if (!products.length) return <p>No products yet.</p>;")
    reqs = {"criteria": [
        {"id": "AC-13", "text": 'If the list is empty, the UI shows "No products found"'},       # invented
        {"id": "AC-2", "text": 'An empty list still shows "No products yet."'},                   # in the code
        {"id": "AC-5", "text": 'Products with stock 0 show "Out of stock"'},                       # in the problem
        {"id": "AC-7", "text": 'PATCH /products/:id/stock returns code "validation_error"'},        # code-like
    ]}
    spec = 'Every product shows a badge: "Out of stock" when stock is 0.'
    out, notes = invented_texts(reqs, spec, tmp_path)
    texts = {c["id"]: c["text"] for c in out["criteria"]}
    # kept as an example, never as an exact text to assert (rerun 041f: replacing it lost the meaning)
    assert texts["AC-13"].endswith('"No products found" (example wording; the exact text is free)')
    assert '"No products yet."' in texts["AC-2"] and '"Out of stock"' in texts["AC-5"]
    assert '"validation_error"' in texts["AC-7"]
    assert len(notes) == 1 and "AC-13" in notes[0]


def test_pacing_waits_when_the_minute_is_full():
    from core import guards
    guards._recent.clear()
    guards.record("groq:test", 7000)
    waited = guards.pace("groq:test", 2000, 8000, max_wait=0.3)
    assert waited > 0
    assert guards.pace("groq:other", 2000, 8000) == 0                    # another model has its own minute


def test_every_agent_gets_constitution_and_its_playbook(monkeypatch, tmp_path):
    from agents import base
    from core.events import EventLog
    seen = {}

    def fake_call(chain, messages, **k):
        seen["messages"] = messages
        return '{"title": "t", "criteria": [{"id": "AC-1", "text": "x"}]}'
    monkeypatch.setattr(base, "call_model", fake_call)
    base.run_agent("requirements", {"spec": "x", "context": ""}, log=EventLog(tmp_path, "r"), phase="requirements")
    system = seen["messages"][0]
    assert system["role"] == "system" and "CONSTITUTION" in system["content"]
    assert "PLAYBOOK · Requirements Analyst" in system["content"]
    from agents.builder import instruction
    assert "PLAYBOOK · Builder" in instruction({"title": "t"}, [], "conv", None)


def test_api_criterion_in_a_frontend_task_moves_to_a_backend_task(monkeypatch):
    import json
    import os
    os.environ["FACTORY_MOCK_LLM"] = "1"
    from core import guards
    from core import state as st
    from core.supervisor import Supervisor, create_run, run_dir_for
    rid = create_run("shop", None)
    rd = run_dir_for(rid)
    (rd / "docs" / "requirements.json").write_text(json.dumps({"criteria": [
        {"id": "AC-11", "text": "When the product page is rendered, products with stock 0 are hidden by default."},
        {"id": "AC-13", "text": "GET /products?inStock=true returns only products whose stock is greater than 0."}]}))
    sup = Supervisor(rid)
    sup.state.extra["parts"] = {"backend": "existing", "frontend": "existing"}
    sup.state.tasks = [st.Task(id=1, title="api", part="backend", status="done", criteria=[]),
                       st.Task(id=3, title="Change: hide out of stock", part="frontend", criteria=["AC-11", "AC-13"])]
    notes = guards.route_criteria(sup)
    by = {t.id: t for t in sup.state.tasks}
    assert by[3].criteria == ["AC-11"] and notes
    new = next(t for t in sup.state.tasks if t.id == 4)
    assert new.part == "backend" and new.criteria == ["AC-13"]
    assert [t.id for t in sup.state.tasks].index(4) < [t.id for t in sup.state.tasks].index(3)   # API first


def test_model_with_room_this_minute_goes_first(monkeypatch):
    from core import guards
    guards._recent.clear()
    monkeypatch.setattr(guards, "tpm_of", lambda e: 8000)
    guards.record("groq:a", 7000)
    assert guards.order_by_room(["groq:a", "groq:b"], 3000) == ["groq:b", "groq:a"]
    assert guards.order_by_room(["groq:a", "groq:b"], 500) == ["groq:a", "groq:b"]     # a still has room


def test_test_doctor_corrects_a_wrong_test_and_the_task_passes(tmp_path, monkeypatch):
    """Search 'pen' must not expect 'Pencil' hidden: the doctor fixes the test, the gate passes, task done."""
    import subprocess
    from types import SimpleNamespace

    from core import build_loop
    from tools.runner import StepResult
    (tmp_path / "t.test.js").write_text("it('test_ac_7_search', () => { expect(hidden('Pencil')).toBe(true) })\n")
    for c in (["git", "init", "-q", "-b", "main"], ["git", "add", "-A"],
              ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "i"]):
        subprocess.run(c, cwd=tmp_path, check=True)
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True).stdout.strip()
    from agents import base as agents_base
    monkeypatch.setattr(agents_base, "run_agent", lambda *a, **k: {
        "verdict": "test", "why": "Pencil contains pen", "content": "it('test_ac_7_search', () => {})\n"})
    monkeypatch.setattr(build_loop, "_check_tests", lambda *a, **k: None)
    events = []
    sup = SimpleNamespace(log=SimpleNamespace(emit=lambda t, **k: events.append((t, k))))
    task = SimpleNamespace(id=2)
    fixed = build_loop._test_doctor(sup, tmp_path, tmp_path, {}, task, [{"id": "AC-7", "text": "name contains"}],
                                    ["t.test.js"], {"failing_tests": ["t.test.js::test_ac_7_search"]}, "fail", base)
    assert fixed and "{})" in (tmp_path / "t.test.js").read_text()
    log = subprocess.run(["git", "log", "--oneline"], cwd=tmp_path, capture_output=True, text=True).stdout
    assert "test doctor" in log and any(k.get("guard") == "test doctor" for _, k in events)
    assert isinstance(StepResult(ok=True, output=""), StepResult)


def test_ask_human_only_when_enabled_once_per_task(monkeypatch):
    from types import SimpleNamespace

    from core import build_loop, questions
    cfg = {"human_help": {"mode": "off", "wait_seconds": 1, "max_per_run": 2}}
    monkeypatch.setattr(build_loop, "config", lambda name: cfg if name == "factory" else {})
    asked = []
    monkeypatch.setattr(questions, "ask", lambda rd, log, q, **k: asked.append(q) or "use includes() not ===")
    sup = SimpleNamespace(rd=None, state=SimpleNamespace(extra={}), save=lambda: None,
                          log=SimpleNamespace(emit=lambda *a, **k: None))
    task = SimpleNamespace(id=2, title="search UI")
    info = {"failing_tests": ["a.test.js::x > test_ac_7_search"], "regressions": 0}
    assert build_loop._ask_human(sup, task, info, "AssertionError") is None and not asked     # off: never asks
    cfg["human_help"]["mode"] = "on_stuck"
    assert build_loop._ask_human(sup, task, info, "AssertionError: 1 != 2" + SOURCE) == "use includes() not ==="
    assert build_loop._ask_human(sup, task, info, "AssertionError") is None                  # once per task
    assert len(asked) == 1 and "counts as a human intervention" in asked[0]
    assert "Key error: AssertionError: 1 != 2. " in asked[0]


def test_plain_matchers_rewrites_jest_dom_when_not_installed():
    from core.guards import plain_matchers
    src = ("import '@testing-library/jest-dom';\n"
           "expect(checkbox).not.toBeChecked();\nexpect(screen.getByRole('checkbox', { name: /x/i })).toBeChecked();\n"
           "expect(screen.queryByText('Pen')).not.toBeInTheDocument();\nexpect(el).toHaveTextContent('Out of stock');\n")
    out, n = plain_matchers(src, ["vitest", "@testing-library/react"])
    assert n == 4 and "jest-dom" not in out
    assert "expect((checkbox).checked).toBe(false)" in out
    assert "expect((screen.getByRole('checkbox', { name: /x/i })).checked).toBe(true)" in out
    assert "expect(screen.queryByText('Pen')).toBeNull()" in out
    assert "expect((el).textContent).toContain('Out of stock')" in out
    # installed and imported: untouched
    assert plain_matchers(src, ["@testing-library/jest-dom"])[1] == 0


def test_coverage_recognises_every_naming_style():
    from core.build_loop import keep_working_criteria, names_criterion
    assert names_criterion("tests/task_1.test.js::test_ac_4_updates_stock", "AC-4")
    assert names_criterion("ProductList AC-7 badge display > shows out-of-stock badge", "AC-7")
    assert names_criterion("ac7 works", "AC-7") and names_criterion("AC 10 keeps prices", "AC-10")
    assert not names_criterion("ProductList AC-70 thing", "AC-7")
    assert not names_criterion("test_ac_10_existing", "AC-1")
    reqs = {"criteria": [{"id": "AC-9", "text": "Existing API endpoints continue to behave as defined by current tests"},
                         {"id": "AC-10", "text": "Existing frontend functionality continues to work"},
                         {"id": "AC-1", "text": "GET /products?search=term filters products"}]}
    assert keep_working_criteria(reqs, ["AC-1", "AC-9", "AC-10"]) == {"AC-9", "AC-10"}


def test_change_request_test_paths_are_made_part_relative():
    from types import SimpleNamespace

    from core.changes import _part_paths
    sup = SimpleNamespace(state=SimpleNamespace(extra={"part_dirs": {"backend": "backend", "frontend": "frontend"}}))
    assert _part_paths(sup, "backend", ["backend/tests/products.test.js", "tests/task_1.test.js",
                                        "backend\\tests\\x.test.js", "./tests/y.test.js", None]) == \
        ["tests/products.test.js", "tests/task_1.test.js", "tests/x.test.js", "tests/y.test.js"]
    assert _part_paths(sup, "frontend", ["frontend/src/components/ProductList.test.jsx"]) == \
        ["src/components/ProductList.test.jsx"]


def test_builder_reads_the_projects_patterns():
    from pathlib import Path

    from core.repo import reference_files
    lib = Path(__file__).resolve().parent.parent / "practice" / "repos" / "library"
    refs = reference_files(lib, ["app/models.py", "app/store.py", "app/routes/loans.py", "app/main.py",
                                 "tests/test_task_1.py"])
    assert "app/routes/books.py" in refs and "app/errors.py" in refs     # a sibling + the error helper
    assert not any("test" in r for r in refs) and "app/main.py" not in refs
    shop = Path(__file__).resolve().parent.parent / "practice" / "repos" / "shop" / "backend"
    assert reference_files(shop, ["src/routes/products.js", "src/store.js"]) == ["src/errors.js"]


def test_junit_ids_use_forward_slashes_and_keep_js_paths(tmp_path):
    from tools.junit import parse_junit
    f = tmp_path / "j.xml"
    f.write_text('<testsuites><testsuite>'
                 '<testcase classname="tests\\products.test.js" name="lists all products"/>'
                 '<testcase classname="tests.test_books" name="test_health"/>'
                 '<testcase classname="com.shop.test.ProductControllerTest" name="testAc4UpdatesStock"/>'
                 '<testcase classname="src/components/task_2.test.jsx" name="AC-7 badge"/>'
                 '</testsuite></testsuites>')
    ids = set(parse_junit(f))
    assert "tests/products.test.js::lists all products" in ids            # Windows jest-junit
    assert "tests/test_books.py::test_health" in ids                      # pytest
    assert "com.shop.test.ProductControllerTest::testAc4UpdatesStock" in ids   # JUnit: left as is
    assert "src/components/task_2.test.jsx::AC-7 badge" in ids


def test_camel_case_criterion_names():
    from core.build_loop import names_criterion
    assert names_criterion("com.shop.ProductControllerTest::testAc4UpdatesStock", "AC-4")
    assert names_criterion("TestAC7ShowsBadge", "AC-7") and not names_criterion("testAc70Thing", "AC-7")


def test_test_writer_sees_current_code_and_earlier_factory_tests(tmp_path):
    from types import SimpleNamespace

    from core import state as st
    from core.build_loop import _related_tests
    (tmp_path / "app" / "routes").mkdir(parents=True)
    (tmp_path / "tests").mkdir()
    (tmp_path / "app" / "routes" / "loans.py").write_text("class LoanIn(BaseModel):\n    book_id: int\n    member: str\n")
    (tmp_path / "tests" / "test_task_1.py").write_text("def test_ac_1(client):\n    client.post('/loans', json={'book_id': 1, 'member': 'ann'})\n")
    (tmp_path / "tests" / "test_task_11.py").write_text("unrelated")
    t1 = st.Task(id=1, title="loans", files=["app/routes/loans.py"], part="backend", status="done")
    t2 = st.Task(id=2, title="limit", files=["app/routes/loans.py"], part="backend")
    sup = SimpleNamespace(state=SimpleNamespace(tasks=[t1, t2]))
    text = _related_tests(tmp_path, t2, sup=sup)
    assert "CURRENT CODE app/routes/loans.py" in text and "member: str" in text
    assert "tests/test_task_1.py" in text and "unrelated" not in text


def test_junit_class_ids_map_to_java_files(tmp_path):
    from tools.junit import map_class_ids
    d = tmp_path / "src" / "test" / "java" / "com" / "shop"
    d.mkdir(parents=True)
    (d / "Task1Test.java").write_text("class Task1Test {}")
    ids = {"com.shop.Task1Test::testAc1Creates": True, "com.shop.Task1Test$Nested::x": False,
           "com.other.OldTest::y": True}
    out = map_class_ids(ids, tmp_path)
    assert out == {"src/test/java/com/shop/Task1Test.java::testAc1Creates": True,
                   "src/test/java/com/shop/Task1Test.java::x": False, "com.other.OldTest::y": True}


def test_node_profile_keeps_jest_config_esm_and_leaves_pnpm_alone(tmp_path):
    import json

    from core.repo import _node
    (tmp_path / "package.json").write_text(json.dumps({
        "type": "module", "scripts": {"test": "node --experimental-vm-modules node_modules/.bin/jest -c jest.api.json"},
        "dependencies": {"express": "4"}, "devDependencies": {"jest": "29"}}))
    (tmp_path / "pnpm-lock.yaml").write_text("")
    p = _node(tmp_path)
    assert "--config jest.api.json" in p["test"] and "--config jest.api.json" in p["test_one"]
    assert p["env"]["NODE_OPTIONS"] == "--experimental-vm-modules"
    assert "pnpm" in p["install"] and "npm install --no-save --no-audit --no-fund jest-junit" not in p["install"]
    assert "--prefix" in p["install"] and ".tools/node_modules/jest-junit" in p["test"]
    plain = tmp_path.parent / (tmp_path.name + "-plain")      # outside the pnpm folder (lockfiles are looked up)
    plain.mkdir()
    (plain / "package.json").write_text(json.dumps({"scripts": {"test": "jest"}, "devDependencies": {"jest": "29"},
                                                     "dependencies": {"express": "4"}}))
    q = _node(plain)
    assert q["test"] == "npx jest --ci --reporters=default --reporters=jest-junit" and "NODE_OPTIONS" not in q["env"]


def test_angular_with_vitest_gets_per_test_results(tmp_path):
    import json

    from core.repo import _node
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": {"@angular/core": "^22"},
                                                       "devDependencies": {"@angular/build": "^22", "vitest": "^5"}}))
    p = _node(tmp_path)
    assert p["results"] == "junit" and "--reporters=junit --output-file=.factory/junit.xml" in p["test"]
    assert "{include_files}" in p["test_one"]
    karma = tmp_path / "k"
    karma.mkdir()
    (karma / "package.json").write_text(json.dumps({"dependencies": {"@angular/core": "^17"},
                                                    "devDependencies": {"karma": "^6", "jasmine-core": "^5"}}))
    assert _node(karma)["results"] == "exit" and "ChromeHeadless" in _node(karma)["test"]


def test_a_text_pattern_is_matched_not_contained():
    # rerun 309a task 3: our own rewrite made toContain(/\\d/), which no text can pass
    from core.guards import plain_matchers
    src = ("expect(box).toHaveTextContent(/net (rev|cost)\\/day/i);\nexpect(box.textContent).toContain(/\\d/);\n"
           "expect(box).toHaveTextContent('a/b');\nexpect(list).toContain(a / b / c);\n")
    out, _ = plain_matchers(src, ["vitest"])
    assert out == ("expect((box).textContent).toMatch(/net (rev|cost)\\/day/i);\nexpect(box.textContent).toMatch(/\\d/);\n"
                   "expect((box).textContent).toContain('a/b');\nexpect(list).toContain(a / b / c);\n")


SOURCE = ("\n\nWhat the failing tests do (make the code satisfy exactly this):\n--- test/a.test.ts ---\n"
          '  it("shows an error", async () => {\n    expect(res.json()).toHaveProperty("error");\n    });')


@pytest.mark.parametrize("feedback,shown", [
    # rerun 309a asked "Key error:     });", the last line of the test's source
    ("Failing tests:\n- test/a.test.ts::notes > returns an error for a bad note\n\nKey output lines:\n"
     "AssertionError: expected 404 to be 200 // Object.is equality" + SOURCE,
     "AssertionError: expected 404 to be 200 // Object.is equality"),
    # final run: "Error: Transform failed with 1 error:" said nothing, the compiler had said where
    ("Build errors:\n\n> api@1.0.0 typecheck C:\\x\n> tsc --noEmit\n\nsrc/a.ts(237,48): error TS1109: Expression expected.\n"
     " ELIFECYCLE  Command failed with exit code 2.\n\nKey output lines:\nError: Transform failed with 1 error:",
     "src/a.ts(237,48): error TS1109: Expression expected"),
    ("Failing tests:\n- tests/test_a.py::test_error\n\nKey output lines:\n>       assert r.status_code == 200\n"
     "E       assert 404 == 200\nFAILED tests/test_a.py::test_error - assert 404 == 200", "assert 404 == 200"),
    ("These tests passed before and fail now (regressions):\ntest/a.test.ts::notes > shows an error\n\n"
     "Key output lines:\nTypeError: x is not a function", "TypeError: x is not a function"),
    ("A PERSON looked at this failure and says: fix the type error\n\nFailing tests:\n\nKey output lines:\n"
     "Error: connect ECONNREFUSED", "Error: connect ECONNREFUSED"),
    ("Your previous attempt changed no code (it made no edit). Reply with SHORT blocks.\n\nThe failure to fix is "
     "still:\nKey output lines:\nAssertionError: expected 1 to be 2", "AssertionError: expected 1 to be 2"),
    ("Your previous attempt changed no code (it made no edit). Reply with SHORT blocks.",
     "Your previous attempt changed no code (it made no edit). Reply with SHORT blocks"),
    # the gate keeps the end of a long compiler output: the line with the place can be gone
    ("Build errors:\nring | X): SQL<unknown>', gave the following error.\n    Argument of type 'string[]' is not assignable to "
     "parameter of type 'number'.\n ELIFECYCLE  Command failed", "Argument of type 'string[]' is not assignable to "
     "parameter of type 'number'"),
    ("Failing tests:\n- a::b", "-"), ("", "-"), (None, "-")])
def test_the_question_shows_the_error_not_the_last_line(feedback, shown):
    from tools.junit import key_error
    assert key_error(feedback) == shown

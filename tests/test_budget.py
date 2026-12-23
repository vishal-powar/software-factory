"""The builder's prompt budget and the region edit, on made-up repos at made-up model limits (not one project)."""
import pytest

from agents import builder, region_edit
from core import guards

SPEC = {"max_output_tokens": 1000, "model_chain": "coder"}
LIMITS = {"4k": {"tpm": 4000}, "8k": {"tpm": 8000, "itpm": 7000}, "32k": {"context": 32000}, "none": {}}


@pytest.fixture
def limits(monkeypatch):
    monkeypatch.setattr(guards, "_ratio", [1.0])
    monkeypatch.setattr(guards, "_too_large", {})
    monkeypatch.setattr(guards, "itpm_of", lambda e: LIMITS[e.split(":")[1]].get("itpm"))
    monkeypatch.setattr(guards, "tpm_of", lambda e: LIMITS[e.split(":")[1]].get("tpm"))
    monkeypatch.setattr(guards, "limits_of", lambda e: LIMITS[e.split(":")[1]])


def _repo(tmp_path, page_kb: float):
    (tmp_path / "src" / "pages").mkdir(parents=True)
    line = "      <div className=\"row\">{item.name}</div>\n"
    (tmp_path / "src" / "pages" / "Page.tsx").write_text(
        "export function Page() {\n  return (\n    <section>\n" + line * int(page_kb * 1024 / len(line))
        + "    </section>\n  );\n}\n")
    (tmp_path / "src" / "pages" / "Other.tsx").write_text("export const Other = () => null;\n" * 30)
    (tmp_path / "README.md").write_text("docs\n" * 200)
    sections = [("conventions", "c" * 2000), ("API contract", "a" * 1200), ("design brief", "b" * 2400)]
    return sections, ["src/pages/Page.tsx", "src/pages/New.tsx"], ["src/pages/Other.tsx", "README.md"]


def test_room_comes_from_the_models_limits(limits):
    assert guards.room("x:8k", 2000) == 6000            # input 7,000 a minute; 8,000 - 2,000 reply
    assert guards.room("x:4k", 1000) == 3000
    assert guards.room("x:32k", 1000) == 31000          # the context window
    assert guards.room("x:none", 1000) == float("inf")


@pytest.mark.parametrize("limit", ["4k", "8k", "32k", "none"])
def test_every_limit_gets_a_prompt_that_fits_or_a_region_edit(limits, tmp_path, limit):
    sections, files, reads = _repo(tmp_path, page_kb=9.5)
    entry = "x:" + limit
    plan = builder.plan_prompt(tmp_path, {"id": 1, "title": "Add a tab"}, [{"id": "AC-1", "text": "a tab"}],
                               sections, "error " * 400, files, reads, entry, SPEC, 1024)
    if plan is None:                                     # the page does not fit whole: a region edit must
        assert limit == "4k"
        assert region_edit.fits(tmp_path, {"title": "Add a tab"}, [], files, [entry])
        return
    r = builder.reserved_output(entry, SPEC)
    assert plan["size"] - r <= guards.room(entry, r)    # what is sent fits
    assert "src/pages/Page.tsx" in plan["files"] and "src/pages/New.tsx" in plan["files"]
    if limit in ("32k", "none"):                         # room for everything: nothing left out, the full map
        assert plan["left_out"] == [] and plan["map"] == 1024 and plan["read"] == ["src/pages/Other.tsx", "README.md"]
    else:                                                # a small box: required in, the rest by priority
        assert plan["left_out"] and "repo map" in plan["left_out"]


def test_optional_parts_come_in_by_priority(limits, tmp_path):
    sections, files, reads = _repo(tmp_path, page_kb=2)
    plan = builder.plan_prompt(tmp_path, {"id": 1, "title": "t"}, [], sections, None, files, reads, "x:8k", SPEC, 1024)
    # conventions and the API contract come before the design brief; the pattern file before the README
    assert "c" * 2000 in plan["msg"] and "a" * 1200 in plan["msg"]
    assert plan["read"][:1] == ["src/pages/Other.tsx"]
    order = [n for n in ("conventions", "API contract", "design brief", "README.md", "repo map")
             if n in plan["left_out"]]
    assert order == plan["left_out"][-len(order):] or not order


def test_skeleton_keeps_the_shape_and_samples_deep_lines_to_fit():
    text = "def a():\n    if x:\n        deep()\n    return 1\n" * 50          # 200 lines
    full = region_edit.skeleton(text, 10 ** 6)
    small = region_edit.skeleton(text, 300)
    assert full.count("deep()") == 50
    rows = small.splitlines()
    assert len(small) <= 300 * 4 and rows[0] == "1: def a():"
    deep = [int(r.split(":")[0]) for r in rows if "deep()" in r]
    assert 0 < len(deep) < 50 and max(deep) > 150             # some deep lines, spread to the end of the file


def test_blocks_are_parsed_and_applied_only_when_unique(tmp_path):
    (tmp_path / "a.ts").write_text("const x = 1;   \nconst y = 2;\nconst y = 2;\n")
    reply = ("a.ts\n```ts\n<<<<<<< SEARCH\nconst x = 1;\n=======\nconst x = 10;\n>>>>>>> REPLACE\n```\n"
             "a.ts\n<<<<<<< SEARCH\nconst y = 2;\n=======\nconst y = 3;\n>>>>>>> REPLACE\n"
             "other.ts\n<<<<<<< SEARCH\nz\n=======\nw\n>>>>>>> REPLACE\n"
             "new.ts\n<<<<<<< SEARCH\n=======\nexport const n = 1;\n>>>>>>> REPLACE\n")
    blocks = region_edit.parse_blocks(reply)
    assert [b[0] for b in blocks] == ["a.ts", "a.ts", "other.ts", "new.ts"]
    applied, problems = region_edit.apply_blocks(tmp_path, ["a.ts", "new.ts"], blocks)
    assert applied == ["Applied edit to a.ts", "Applied edit to new.ts (new file)"]
    assert len(problems) == 2 and "2 times" in problems[0] and "not one of this task's files" in problems[1]
    assert (tmp_path / "a.ts").read_text().startswith("const x = 10;")
    assert (tmp_path / "new.ts").read_text() == "export const n = 1;\n"


def test_picked_ranges_are_widened_merged_and_capped(tmp_path):
    (tmp_path / "big.ts").write_text("x\n" * 500)
    picked = [{"file": "big.ts", "start": 10, "end": 20}, {"file": "big.ts", "start": 22, "end": 30},
              {"file": "nope.ts", "start": 1, "end": 5}, {"file": "big.ts", "start": 400, "end": 499}]
    r = region_edit._ranges(picked, ["big.ts"], tmp_path, max_lines=60)
    assert r == {"big.ts": [(7, 33), (397, 424)]}   # 7-23 and 19-33 merged; the last cut to what is left of 60 lines


def test_a_page_too_big_for_any_model_is_edited_by_region(limits, monkeypatch, tmp_path):
    from tests.test_fixes_13dec import _Log
    sections, files, reads = _repo(tmp_path, page_kb=9.5)
    monkeypatch.setattr(builder, "mock_llm", lambda: False)
    monkeypatch.setattr(builder.shutil, "which", lambda name: "aider")
    monkeypatch.setattr(builder, "config", lambda name: {"agents": {"builder": SPEC},
                                                        "models": {"chains": {"coder": ["x:4k"]}, "providers": {}}}[name])
    monkeypatch.setattr(region_edit, "config", lambda name: {"builder": SPEC})
    monkeypatch.setattr(builder, "run_aider", lambda *a, **k: pytest.fail("Aider cannot take this file"))
    replies = iter(['{"ranges": [{"file": "src/pages/Page.tsx", "start": 2, "end": 4}]}',
                    "src/pages/Page.tsx\n<<<<<<< SEARCH\n  return (\n    <section>\n=======\n  return (\n"
                    "    <section>\n      <AutoPlanTab />\n>>>>>>> REPLACE\n"])
    sent = []
    monkeypatch.setattr("llm.gateway.call_model", lambda chain, messages, **k: sent.append(messages[-1]["content"])
                        or next(replies))
    ok, out = builder.build_task(tmp_path, {"id": 1, "title": "Add a tab"}, [], sections, None, files, log=_Log(),
                                 attempt=1, existing_repo=True, read_files=reads)
    assert ok and "Applied edit to src/pages/Page.tsx" in out
    assert "<AutoPlanTab />" in (tmp_path / "src" / "pages" / "Page.tsx").read_text()
    assert len(sent[1]) // 4 + 1000 <= 4000                                    # the edit request fits the 4K box
    assert "lines 1-7 of" in sent[1] and "{item.name}" in sent[1]               # a slice, not the page


def test_trailing_spaces_do_not_stop_a_match(tmp_path):
    (tmp_path / "a.py").write_text("def f():  \n    return 1\n")
    applied, _ = region_edit.apply_blocks(tmp_path, ["a.py"], [("a.py", "def f():\n    return 1", "def f():\n    return 2")])
    assert applied and (tmp_path / "a.py").read_text() == "def f():\n    return 2\n"


def test_a_task_gets_the_part_of_the_contract_it_builds_or_calls():
    from core import contract
    from core import state as st
    c = {"endpoints": [{"task": 1, "method": "POST", "path": "/plans"}, {"task": 7, "method": "GET", "path": "/users"},
                       {"task": 8, "method": "GET", "path": "/ports"}],
         "api_criteria": {"AC-1": "POST /plans returns 200", "AC-9": "GET /users lists users"}}
    builds = contract.for_task(c, st.Task(id=1, title="plan endpoint", criteria=["AC-1"]))
    assert [e["path"] for e in builds["endpoints"]] == ["/plans"] and list(builds["api_criteria"]) == ["AC-1"]
    calls = contract.for_task(c, st.Task(id=2, title="Ports page", criteria=["AC-2"], soft_depends_on=[1]))
    assert [e["path"] for e in calls["endpoints"]] == ["/plans", "/ports"]   # its dependency's, and the one it names
    assert contract.for_task(c, st.Task(id=3, title="styling", criteria=[])) == c   # nothing matches: all of it


def test_a_cut_reply_gives_the_model_more_room(limits, monkeypatch):
    monkeypatch.setattr(guards, "_reply", {})
    assert guards.reply_tokens("k1:8k", 2000) == 2000
    assert guards.note_reply_cut("k1:8k", 2000) == 3000
    assert guards.reply_tokens("k2:8k", 2000) == 3000             # the same model on another key learned it too
    assert guards.note_reply_cut("k1:8k", 2000) == 4000           # capped at half of the 8,000 a minute
    assert guards.note_reply_cut("k1:8k", 2000) == 4000


def test_token_counts_of_a_reply_cut_at_its_limit():
    out = "Model has hit a token limit!\nInput tokens: ~6,201 of 131,072\nOutput tokens: ~1,820 of 16,384\n"
    assert builder._tokens(out) == (6201, 1820)
    assert builder._tokens("Tokens: 4.4k sent, 648 received.") == (4400, 648)


def test_region_edit_asks_for_more_lines_once(limits, monkeypatch, tmp_path):
    from tests.test_fixes_13dec import _Log
    sections, files, reads = _repo(tmp_path, page_kb=9.5)
    monkeypatch.setattr(region_edit, "config", lambda name: {"builder": SPEC})
    replies = iter(['{"ranges": [{"file": "src/pages/Page.tsx", "start": 1, "end": 5}]}',
                    "NEED src/pages/Page.tsx 200-210",
                    "src/pages/Page.tsx\n<<<<<<< SEARCH\n    </section>\n=======\n      <Tab />\n    </section>\n"
                    ">>>>>>> REPLACE\n"])
    sent = []
    monkeypatch.setattr("llm.gateway.call_model", lambda chain, messages, **k: sent.append(messages) or next(replies))
    ok, out = region_edit.run(tmp_path, {"id": 1, "title": "Add a tab"}, [], sections, None, files, ["x:4k"],
                              log=_Log(), attempt=1)
    assert ok and "Applied edit to src/pages/Page.tsx" in out and len(sent) == 3
    assert "lines 197-213 of" in sent[2][1]["content"] and sent[2][0]["role"] == "system"


def test_a_refused_total_teaches_the_prompt_undercount(limits, monkeypatch):
    out = "Request too large for model on tokens per minute (TPM): Limit 8000, Requested 8300"
    assert guards.note_too_large("x:8k", out, 6873, 2000)
    assert guards._ratio[0] == pytest.approx(6300 / 4873)          # prompt only: the 2,000 reply is exact
    assert not guards.fits("x:8k", 6873, 2000)                      # so the same request is not sent again


def test_region_edit_works_in_rounds(limits, monkeypatch, tmp_path):
    from tests.test_fixes_13dec import _Log
    sections, files, reads = _repo(tmp_path, page_kb=9.5)
    monkeypatch.setattr(region_edit, "config", lambda name: {"builder": SPEC})
    replies = iter(['{"ranges": [{"file": "src/pages/Page.tsx", "start": 190, "end": 210}]}',
                    "src/pages/Page.tsx\n<<<<<<< SEARCH\n    </section>\n=======\n      <Tab />\n    </section>\n"
                    ">>>>>>> REPLACE\nNEED src/pages/Page.tsx 1-2",
                    "src/pages/Page.tsx\n<<<<<<< SEARCH\nexport function Page() {\n=======\nimport { Tab } from './Tab';\n"
                    "export function Page() {\n>>>>>>> REPLACE\n"])
    monkeypatch.setattr("llm.gateway.call_model", lambda chain, messages, **k: next(replies))
    ok, out = region_edit.run(tmp_path, {"id": 1, "title": "Add a tab"}, [], sections, None, files, ["x:4k"],
                              log=_Log(), attempt=1)
    page = (tmp_path / "src" / "pages" / "Page.tsx").read_text()
    assert ok and out.count("Applied edit to src/pages/Page.tsx") == 2
    assert page.startswith("import { Tab } from './Tab';") and "<Tab />" in page


def test_pick_replies_in_any_usual_shape():
    want = [{"file": "a.ts", "start": 1, "end": 9}]
    assert region_edit.picked_ranges('{"ranges": [{"file": "a.ts", "start": 1, "end": 9}]}') == want
    assert region_edit.picked_ranges('[{"file": "a.ts", "start": 1, "end": 9}]') == want
    assert region_edit.picked_ranges('Here: ```json\n{"file": "a.ts", "start": 1, "end": 9}\n```') == want
    assert region_edit.picked_ranges("no idea") == []


def test_the_plan_phase_logs_a_size_line_per_task(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from core import build_loop, supervisor
    from core import state as st
    from tests.test_fixes_13dec import _Log
    results = {1: {"tokens": 3000, "fits": ["qwen"], "region": False, "moved": None},
               2: {"tokens": 9000, "fits": [], "region": True, "moved": None},
               3: {"tokens": 99000, "fits": [], "region": False, "moved": None}}

    def fake(sup, ws, task, stack):
        task.files.append("changed.ts")                     # a copy: the plan must not change
        return results[task.id]
    monkeypatch.setattr(build_loop, "size_report", fake)
    tasks = [st.Task(id=i, title=f"t{i}", part="backend") for i in (1, 2, 3)]
    sup = SimpleNamespace(state=SimpleNamespace(tasks=tasks, extra={"workspace": str(tmp_path),
                                                                    "parts": {"backend": "x"}}),
                          run_id="r", log=_Log())
    supervisor.Supervisor._size_report(sup)
    lines = [d["what"] for t, d in sup.log.events if d.get("guard") == "task size"]
    assert lines[0].endswith("FITS: qwen") and "REGION" in lines[1] and "NO FIT" in lines[2]
    assert all(t.files == [] for t in tasks)

"""agents.builder.region_checks (P1.3): the region edit checks its own reply each round and sends what is wrong back to
the model: a reply cut at its limit, blocks that change nothing, a search text not found, type errors in the task's
files. A made-up project, scripted replies, made-up limits."""
import time

import pytest

from agents import region_edit
from core.settings import config
from tests.test_budget import limits  # noqa: F401 - a fixture
from tests.test_fixes_13dec import _Log

PAGE, NEW, OTHER = "src/Page.tsx", "src/Tab.tsx", "src/api.ts"
TAB = "export function Tab({ id }: { id: string }) {\n  return <b>{id}</b>;\n}"
ERROR = f"src/Page.tsx(2,16): error TS2322: Type 'number' is not assignable to type 'string'.\n{OTHER}(1,1): error TS1: old.\n"


def _block(path: str, search: str, replace: str) -> str:
    return f"{path}\n<<<<<<< SEARCH\n{search}{chr(10) if search else ''}=======\n{replace}{chr(10) if replace else ''}>>>>>>> REPLACE\n"


USE = _block(PAGE, "  return <p>page</p>;", "  return <Tab id={7} />;")


def _run(monkeypatch, tmp_path, replies, check=None, on=True, page_rows=0, limit="32k", ends=float("inf")):
    """(ok, output, requests sent, the log) of one region edit answered by these replies."""
    (tmp_path / "src").mkdir()
    (tmp_path / PAGE).write_text("export function Page() {\n  return <p>page</p>;\n}\n" + "// filler row of the page\n" * page_rows)
    (tmp_path / OTHER).write_text("export function get(path: string) {\n  return fetch(path);\n}\n")
    (tmp_path / ".env").write_text("export const TOKEN = 'not-for-a-model'\n")
    monkeypatch.setitem(config("agents")["builder"], "region_checks", on)
    monkeypatch.setitem(config("agents")["builder"], "context_first", on)
    monkeypatch.setitem(config("agents")["builder"], "max_output_tokens", 1000)
    left, sent = iter(replies), []
    monkeypatch.setattr("llm.gateway.call_model",
                        lambda chain, messages, **k: sent.append(messages[-1]["content"]) or next(left))
    log = _Log()
    ok, out = region_edit.run(tmp_path, {"id": 1, "title": "Add a tab"}, [], [], None, [PAGE, NEW], ["x:" + limit],
                              log=log, attempt=1, check=check, ends=ends)
    return ok, out, sent, log


def test_a_cut_reply_keeps_its_edits_and_the_rest_is_asked_for(limits, monkeypatch, tmp_path):  # noqa: F811
    cut = _block(NEW, "", TAB) + f"{PAGE}\n<<<<<<< SEARCH\n  return <p>page</p>;\n=======\n  return <Ta"
    checked = []
    ok, _, sent, _ = _run(monkeypatch, tmp_path, [cut, USE], check=lambda: checked.append(1) or "")
    assert ok and "<Tab id={7} />" in (tmp_path / PAGE).read_text() and "function Tab" in (tmp_path / NEW).read_text()
    assert len(sent) == 2 and "cut off" in sent[1] and "it exports: Tab(" in sent[1]    # it knows what is there
    assert len(checked) == 1                                    # a half change is not checked


def test_blocks_that_change_nothing_are_sent_back_with_the_outlines_asked_for(limits, monkeypatch, tmp_path):  # noqa: F811
    asks = "I need to see more files.\n" + "".join(_block(p, "", "") for p in (
        "apps/web/src/api.ts", ".env", "../../secret.ts", "src/missing.ts", NEW))
    ok, _, sent, _ = _run(monkeypatch, tmp_path, [asks, _block(NEW, "", TAB) + USE])
    assert ok and len(sent) == 2
    assert "changed nothing" in sent[1] and "get(path: string)" in sent[1]
    assert "not-for-a-model" not in sent[1]
    assert (tmp_path / NEW).read_text().startswith("export function Tab")      # not the empty file of the first reply


def test_a_type_error_in_the_tasks_files_is_sent_back_with_its_line(limits, monkeypatch, tmp_path):  # noqa: F811
    results = iter([ERROR, ""])
    fix = _block(PAGE, "  return <Tab id={7} />;", '  return <Tab id="7" />;')
    ok, _, sent, _ = _run(monkeypatch, tmp_path, [_block(NEW, "", TAB) + USE, fix], check=lambda: next(results))
    assert ok and 'id="7"' in (tmp_path / PAGE).read_text() and len(sent) == 2
    assert "error TS2322" in sent[1] and "return <Tab id={7} />;" in sent[1].split("error TS2322")[1]
    assert "TS1: old" not in sent[1]                            # an error in a file the task does not touch


def test_a_file_this_edit_created_may_be_written_again(limits, monkeypatch, tmp_path):  # noqa: F811
    results = iter([f"{NEW}:1:1 - error TS1005: ';' expected.", ""])
    ok, _, sent, _ = _run(monkeypatch, tmp_path, [_block(NEW, "", "export functio Tab"), _block(NEW, "", TAB)],
                          check=lambda: next(results))
    assert ok and (tmp_path / NEW).read_text() == TAB + "\n"


def test_a_search_text_not_found_is_sent_back(limits, monkeypatch, tmp_path):  # noqa: F811
    wrong = _block(NEW, "", TAB) + _block(PAGE, "  return <p>pages</p>;", "  return <Tab />;")
    ok, _, sent, _ = _run(monkeypatch, tmp_path, [wrong, USE], check=lambda: "")
    assert ok and len(sent) == 2 and "found 0 times" in sent[1]


def test_a_clean_edit_is_one_call_and_the_rounds_end(limits, monkeypatch, tmp_path):  # noqa: F811
    good = _block(NEW, "", TAB) + USE + _block(OTHER, "a", "b")      # a refused file does not cost another call
    ok, _, sent, _ = _run(monkeypatch, tmp_path, [good], check=lambda: "")
    assert ok and len(sent) == 1


@pytest.mark.parametrize("late,calls", [(False, 2), (True, 1)])
def test_it_stops_after_two_replies_without_an_edit_or_when_the_time_is_up(limits, monkeypatch, tmp_path, late, calls):  # noqa: F811
    ok, out, sent, _ = _run(monkeypatch, tmp_path, ["no code"] * 9, ends=time.monotonic() if late else float("inf"))
    assert not ok and len(sent) == calls and "no code" in out


def test_a_sliced_file_shows_the_lines_of_its_error(limits, monkeypatch, tmp_path):  # noqa: F811
    pick = '{"ranges": [{"file": "src/Page.tsx", "start": 1, "end": 5}]}'
    results = iter([f"{PAGE}(300,3): error TS2304: Cannot find name 'x'.", ""])
    ok, _, sent, _ = _run(monkeypatch, tmp_path, [pick, USE, _block(NEW, "", TAB)], check=lambda: next(results),
                          page_rows=600, limit="4k")
    assert ok and len(sent) == 3                                # the error names the lines: no second pick
    assert "lines 297-" in sent[2] or "lines 29" in sent[2]
    assert all(len(s) // 4 + 1000 <= 4000 for s in sent)


def test_a_finished_new_file_leaves_its_room_to_the_file_still_to_edit(limits, monkeypatch, tmp_path):  # noqa: F811
    # smoke 309a-p10 3, 25 Dec: the new file pushed the page out of the second request, and the edit never came
    long_tab = TAB.replace("  return", "  // a line of the tab\n" * 60 + "  return")
    cut = _block(NEW, "", long_tab) + f"{PAGE}\n<<<<<<< SEARCH\n  return"
    ok, _, sent, _ = _run(monkeypatch, tmp_path, [cut, USE], page_rows=230, limit="4k")
    assert ok and "<Tab id={7} />" in (tmp_path / PAGE).read_text()
    assert len(sent) == 2 and sent[1].count("filler row") == 230                # whole again: no pick call
    assert "a line of the tab" not in sent[1] and "Tab({ id }: { id: string })" in sent[1]


def test_an_error_in_a_file_shown_whole_needs_no_pick(limits, monkeypatch, tmp_path):  # noqa: F811
    # smoke 309a-p10 2, 25 Dec: the pick named no lines of the large file and the errors were never sent
    pick = '{"ranges": [{"file": "src/Page.tsx", "start": 1, "end": 5}]}'
    results = iter([f"{NEW}(2,3): error TS2304: Cannot find name 'x'.", ""])
    ok, _, sent, _ = _run(monkeypatch, tmp_path, [pick, _block(NEW, "", TAB) + USE, _block(NEW, "", TAB + "\n// fixed")],
                          check=lambda: next(results), page_rows=600, limit="4k")
    assert ok and len(sent) == 3 and "Cannot find name" in sent[2] and "function Tab" in sent[2]
    assert "// fixed" in (tmp_path / NEW).read_text()


def test_lines_asked_for_are_added_to_those_shown(limits, monkeypatch, tmp_path):  # noqa: F811
    pick = '{"ranges": [{"file": "src/Page.tsx", "start": 1, "end": 5}]}'
    ok, _, sent, _ = _run(monkeypatch, tmp_path, [pick, f"NEED {PAGE} 300-310", _block(NEW, "", TAB) + USE],
                          page_rows=600, limit="4k")
    assert ok and len(sent) == 3 and "return <p>page</p>;" in sent[2] and "lines 297-313" in sent[2]
    assert "changed nothing" not in sent[2]
    assert "NEED <file>" in sent[1] and "NEED <file>" not in sent[2]            # none can follow the last chance


def test_errors_come_with_the_data_types_they_name(limits, monkeypatch, tmp_path):  # noqa: F811
    # smoke 309a-p10 2, 25 Dec: told only what was wrong, the model deleted the revenue and the safety check
    (tmp_path / "types.ts").write_text("export interface CargoOrder {\n  id: number;\n  freightRate: number;\n}\n")
    results = iter([f"{PAGE}(2,3): error TS2339: Property 'freight' does not exist on type 'CargoOrder'.", ""])
    ok, _, sent, _ = _run(monkeypatch, tmp_path, [_block(NEW, "", TAB) + USE, _block(PAGE, "id={7}", "id={8}")],
                          check=lambda: next(results))
    assert "freightRate number" not in sent[0] and "freightRate number" in sent[1]
    assert "Never remove" in sent[1]


def test_a_reply_cut_in_its_first_block_gets_more_room(limits, monkeypatch, tmp_path):  # noqa: F811
    from core import guards
    monkeypatch.setattr(guards, "_reply", {})
    cut = f"{NEW}\n<<<<<<< SEARCH\n=======\nexport function"
    ok, _, sent, _ = _run(monkeypatch, tmp_path, [cut, cut, _block(NEW, "", TAB) + USE], limit="8k")
    assert ok and len(sent) == 3                                # cut twice, each time with more room to answer
    assert guards.reply_tokens("x:8k", 1000) == 2250
    assert "nothing is applied" in sent[1] and "complete blocks are applied" not in sent[1]


def test_the_note_is_cut_to_its_share_and_counted(limits, tmp_path):  # noqa: F811
    (tmp_path / "a.ts").write_text("export const a = 1;\n")
    plans = [region_edit._plan(tmp_path, {"title": "t"}, [], [], None, ["a.ts"], ["x:8k"], note=n) for n in ("", "n" * 90_000)]
    grown = plans[1]["fixed"] - plans[0]["fixed"]
    assert grown == pytest.approx(plans[0]["room"] * region_edit.NOTE_SHARE, abs=20)


def test_off_nothing_is_checked(limits, monkeypatch, tmp_path):  # noqa: F811
    pick = '{"ranges": [{"file": "src/Page.tsx", "start": 1, "end": 3}]}'
    ok, _, sent, _ = _run(monkeypatch, tmp_path, [pick, USE], check=lambda: pytest.fail("checked"), on=False)
    assert ok and len(sent) == 2


@pytest.mark.parametrize("on", [True, False])
def test_a_failed_model_call_or_pick_is_no_edit(limits, monkeypatch, tmp_path, on):  # noqa: F811
    from llm.gateway import AllModelsFailed

    def fail():
        yield "not json"
        raise AllModelsFailed("all down")
    ok, out, _, _ = _run(monkeypatch, tmp_path, fail(), on=on)
    assert not ok and ("all down" if on else "no usable line ranges") in out


@pytest.mark.parametrize("line,at", [
    ("src/a.py:12:5: F821 undefined name", 12), ("src/a.py(12,5): error TS1: x", 12),
    ("[ERROR] /work/app/src/a.py:[12,5] cannot find symbol", 12), ("src/a.py:12: error: ';' expected", 12),
    ('  File "src/a.py", line 12\n    def f(\nSyntaxError: \'(\' was never closed', 12), ("src/b.py:12:5: other file", None)])
def test_errors_are_read_from_each_stacks_output(tmp_path, line, at):
    (tmp_path / "src").mkdir()
    (tmp_path / "src/a.py").write_text("x = 1\n" * 11 + "def f(\n")
    found = region_edit.own_errors("Checking...\n" + line + "\n ELIFECYCLE  Command failed\n", tmp_path, ["src/a.py"])
    assert [n for _, n, _ in found] == ([at] if at else [])
    assert not at or "def f(" in found[0][2]
    assert not at or "ELIFECYCLE" not in found[0][2]
    assert "Syntax" not in line or "never closed" in found[0][2]

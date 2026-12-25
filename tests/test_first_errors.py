"""A compiler's first errors reach the retry with their file and line. 17 of 29 saved build failures had lost them: the
gate kept the last 1,200 characters, which one long type message can fill."""
import sys
from types import SimpleNamespace

import pytest

from core import build_loop
from tools.runner import StepResult, first_errors, run_step

HEAD = "\n> api@1.0.0 typecheck C:\\x\n> tsc --noEmit\n\n"
FIRST = "src/a.ts(12,3): error TS2769: No overload matches this call."
LONG = "\n    Argument of type 'PgColumn<{ " + 'name: "id"; ' * 60 + "}>' is not assignable to parameter of type 'never'."
OUT = HEAD + FIRST + LONG * 3 + "\nsrc/b.ts(9,1): error TS2304: Cannot find name 'x'." + LONG * 4 + "\n ELIFECYCLE  Command failed"


def test_the_first_errors_stay_with_their_place():
    kept = first_errors(OUT, 1200)
    assert kept.startswith(FIRST) and len(kept) <= 1250
    assert "parameter of type 'never'" in kept              # a long line keeps its start and its end
    assert "src/b.ts(9,1)" in kept                          # so there is room for the next error


def test_one_errors_long_story_does_not_hide_the_other_errors():
    story = "".join(f"\n  Overload {i} of 9 gave the following error.{' x' * 40}" for i in range(9))
    kept = first_errors(HEAD + "".join(f"src/a.ts({n},1): error TS2769: No overload.{story}\n" for n in (3, 4, 6)), 1200)
    assert all(f"src/a.ts({n},1)" in kept for n in (3, 4, 6)) and "Overload 1" in kept and "cut" not in kept


@pytest.mark.parametrize("before,error", [
    ("Checking 40 files\n", "app/a.py:3:1: F401 `os` imported but unused"),               # ruff: no word "error"
    ("", "./main.go:12:3: undefined: x"),
    ("[INFO] Compiling 3 files\n", "[ERROR] /p/A.java:[12,5] cannot find symbol"),
    ("x.java:3: warning: deprecated\n", "x.java:9: error: ';' expected"),
    ("   Compiling x\n", "error[E0425]: cannot find value `x`\n --> src/main.rs:2:5"),
    ("", "C:\\p\\a.tsx\n   4:2  warning  old\n  12:5  error  'x' is not defined  no-undef"),  # eslint: the file is above
    ("collecting\n", 'Traceback (most recent call last):\n  File "a.py", line 3\nSyntaxError: invalid syntax')])
def test_the_start_is_found_for_other_tools(before, error):
    assert first_errors(before + error + "\nmore " * 400, 300).startswith(error)


def test_short_output_and_output_without_an_error_line():
    assert first_errors("a\n" + FIRST, 1200) == "a\n" + FIRST
    assert first_errors("line\n" * 500 + "the last words", 100).endswith("the last words")
    assert first_errors("", 100) == "" and first_errors(None, 100) == ""


def _step(tmp_path, step):
    script = tmp_path / "out.py"
    script.write_text(f"print({FIRST!r}); print('  detail of it ' * 20 + chr(10), end='')\n"
                      "for i in range(300): print(f'src/z.ts({i},1): error TS1: later')\nraise SystemExit(1)", encoding="utf-8")
    return run_step(tmp_path, {step: f'"{sys.executable}" "{script}"'}, step)


def test_a_steps_output_is_not_cut_at_its_start(tmp_path):
    assert _step(tmp_path, "build").output.startswith(FIRST)         # 4,000 characters from the end lost it


def test_the_retry_starts_with_the_first_error(monkeypatch, tmp_path):
    res = {"build": StepResult(ok=False, output=OUT), "test": StepResult(ok=True, output="")}
    monkeypatch.setattr(build_loop, "run_step", lambda pdir, prof, step, *a: res.get(step) or StepResult(ok=True))
    sup = SimpleNamespace(existing_repo=False, read_json=lambda n: {}, state=SimpleNamespace(baseline_tests=[], extra={}))
    ok, _, out = build_loop._gate(sup, "backend", tmp_path, {})
    assert not ok and out.output.startswith("Build errors:\n" + FIRST)

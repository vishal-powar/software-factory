"""Parses JUnit XML (pytest --junitxml, jest-junit, Maven Surefire) into {test_id: passed}.

Test ids look like "tests/test_todos.py::test_ac_1_create" (classname + name), so the gate can
compare individual tests before and after a change (that is how regressions are found).
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET  # noqa: S405 - local report files written by our own test runs
from pathlib import Path


def parse_junit(path: Path) -> dict[str, bool]:
    path = Path(path)
    if not path.exists():
        return {}
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError:
        return {}
    out: dict[str, bool] = {}
    for case in root.iter("testcase"):
        # jest-junit on Windows writes "tests\\products.test.js": always forward slashes, so ids match the factory's
        # own test paths (rehearsal 12 Dec: it became "tests\\products/test/js.py", so tests a change request allowed
        # to update were never recognised and the test source never reached the builder)
        cls = case.get("classname", "").replace("\\", "/")
        name = case.get("name", "")
        tid = f"{cls}::{name}"
        last = cls.rsplit(".", 1)[-1]
        if (cls and "/" not in cls and not cls.endswith(".py")
                and (last.startswith("test") or last.endswith("_test"))):
            tid = f"{cls.replace('.', '/')}.py::{name}"        # pytest style "tests.test_x" -> tests/test_x.py
        failed = any(child.tag in ("failure", "error") for child in case)
        skipped = any(child.tag == "skipped" for child in case)
        if not skipped:
            out[tid] = not failed
    return out


def map_class_ids(tests: dict[str, bool], part_dir: Path) -> dict[str, bool]:
    """JUnit (Maven/Gradle) names a test by its class, "com.shop.Task1Test::testAc1...". The factory knows its
    tests by FILE ("src/test/java/com/shop/Task1Test.java"), so without this the failing test's source never reached
    the builder, the test doctor never ran, and tests a change request may update were never recognised.
    Ids whose class has a matching .java/.kt test file are renamed to that file; others stay as they are."""
    part_dir = Path(part_dir)
    index: dict[str, str] = {}
    for f in list(part_dir.glob("src/test/**/*.java")) + list(part_dir.glob("src/test/**/*.kt")):
        rel = f.relative_to(part_dir).as_posix()
        for root in ("src/test/java/", "src/test/kotlin/"):
            if rel.startswith(root):
                index[rel[len(root):].rsplit(".", 1)[0].replace("/", ".")] = rel
    if not index:
        return tests
    out: dict[str, bool] = {}
    for tid, ok in tests.items():
        cls, sep, name = tid.partition("::")
        base = cls.split("$", 1)[0]                          # nested test classes: Outer$Inner
        out[f"{index[base]}::{name}" if sep and base in index else tid] = ok
    return out


def failing_summary(tests: dict[str, bool], output: str, limit: int = 1500) -> str:
    """Short failure text for a retry: failing test names + the key error lines (not the whole log)."""
    failing = [t for t, ok in tests.items() if not ok]
    keep = [l for l in (output or "").splitlines()
            if any(k in l for k in ("Error", "error", "assert", "FAILED", "Traceback", "E   "))]
    text = ("Failing tests:\n" + "\n".join(f"- {t}" for t in failing[:20]) + "\n\n" if failing else "")
    text += "Key output lines:\n" + "\n".join(keep[-40:])
    return text[-limit:]


_NOT_AN_ERROR = re.compile(r"\s*(?:$|>|(?:- )?\S+::|A PERSON looked|THE EXISTING TESTS WIN)|.*(?:ELIFECYCLE|gave the following error|:\s*$)")
_ERRORS = [re.compile(p) for p in (
    r"(?i)(?:\(\d+,\d+\)|:\d+).*\berror\b",                       # a compiler or linter, with the place
    r"AssertionError|^E\s+assert|\bexpected\b.+\b(?:to|but)\b",
    r"\w*(?:Error|Exception)\b|\berror\b|is not assignable|does not exist")]


def key_error(feedback: str | None) -> str:
    """The one line of a retry's failure text that tells a person what is wrong: the first compile error with its place,
    else the first assertion, else any error, else what the text starts with ("-" when there is nothing)."""
    text = (feedback or "").split("What the failing tests do", 1)[0]      # test source follows: not output
    lines = [ln for ln in text.splitlines() if not _NOT_AN_ERROR.match(ln)]
    line = next((ln for rx in _ERRORS for ln in lines if rx.search(ln)), lines[0] if lines else "-")
    return re.sub(r"^E\s+", "", line.strip()).rstrip(".")[:200]

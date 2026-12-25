"""Scaffold, Build and Integration phases (milestone M1). Called by core/supervisor.py.

Build loop for ONE task (dashboard stations in brackets):
    [write-tests] Test writer writes visible tests (into the app) + held-back tests (into the run folder).
                  Visible tests are committed ("test: ...") and must FAIL before the build (otherwise they test nothing).
    attempt 1..N:
      [build]  Builder (Aider) edits the code. Any change it makes to tests/ is thrown away.
      [test]   Gate: lint + build + full test suite. Pass = no regressions (every test that passed before still
               passes) and every test passes, including the task's new ones.
      fail ->  revert to the task's start, send a short failure summary to the next attempt; the same error
               twice = a loop -> stop retrying early.
      [review] (M2: Reviewer agent) - approved automatically in M1.
      [commit] "feat: <title> (task N)"; the task is done.
    after N failed attempts:
      only the task's own new tests fail (old tests, lint, build fine) -> keep it, mark "unverified" (partial);
      otherwise -> revert, mark "stuck" and move on to the next task.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

from agents import builder as builder_mod
from agents.test_writer import write_tests
from core import state as st
from core.guard import Guard
from core.settings import config, path_setting
from tools import docker
from tools import localrun
from tools import git
from tools.junit import failing_summary
from tools.runner import StepResult, load_profile, run_step

TEXT_SUFFIXES = {".py", ".md", ".txt", ".toml", ".yaml", ".yml", ".json", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".vue",
                 ".html", ".css", ".scss", ".example"}


def part_info(sup, role: str, stack: str) -> tuple[Path, dict]:
    """(folder, profile) of one part: a detected profile in existing-repo mode, else the stack's profile.yaml."""
    ws = Path(sup.state.extra.get("workspace", path_setting("workspaces") / sup.run_id))
    profiles = sup.state.extra.get("profiles") or {}
    if role in profiles:
        return ws / sup.state.extra["part_dirs"][role], profiles[role]
    return ws / role, load_profile(stack)


# ---------------------------------------------------------------- toolchain
STEPS_CHECKED = ("install", "build", "test", "lint")
SHELL_WORDS = {"cd", "set", "export", "env", "call", "echo", "if", "exit", "true", "false", "rm", "mkdir", "cp", "mv"}


def _tool_of(cmd) -> str | None:
    """The program a profile command starts ("pnpm --filter api test" -> "pnpm"); None for shell built-ins."""
    if isinstance(cmd, list):
        cmd = " ".join(str(c) for c in cmd)
    if not cmd:
        return None
    for part in re.split(r"&&|\|\||;|\|", str(cmd)):
        part = part.strip().strip("()").strip()          # "(pnpm run typecheck) && (pnpm run build)": a subshell
        words = [w for w in part.split() if "=" not in w.split("/")[0] or w.startswith("-")]
        if words and words[0].strip('"') not in SHELL_WORDS:
            return words[0].strip('"').strip("'")
    return None


def toolchain_missing(sup, ws: Path) -> list[str]:
    """Programs the parts' install/build/test/lint commands start that are not on PATH (and Docker when the repo
    runs its database in Docker Compose). One line each, naming who needs it. Checked before any install, so a
    missing pnpm or JDK shows as itself instead of as a failed install or a broken baseline."""
    import shutil
    need: dict[str, list[str]] = {}
    for role in list(sup.state.extra.get("parts") or {}):
        _, prof = part_info(sup, role, "existing")
        for step in STEPS_CHECKED:
            tool = _tool_of(prof.get(step))
            if tool and not Path(tool).is_absolute() and not tool.startswith((".", "$", "%")):
                need.setdefault(tool, []).append(f"{role} {step}")
    from core import database
    if database.compose_file(ws):
        need.setdefault("docker", []).append("the database (Docker Compose)")
    return [f"{tool} (needed by {', '.join(dict.fromkeys(who))})" for tool, who in need.items()
            if not shutil.which(tool)]


# ---------------------------------------------------------------- scaffold
def scaffold_existing(sup) -> None:
    """Existing repo: install each part and record the baseline. Our gate must be fair on code we did not write:
    a check that already fails is switched off for this run, and tests that already fail never block us."""
    ws = Path(sup.state.extra["workspace"])
    profiles = sup.state.extra["profiles"]
    # install every part first, then the database (its migrate/seed scripts need the installed packages), then
    # the baseline: API tests need the database (contest stack: PostgreSQL in Docker Compose)
    missing = toolchain_missing(sup, ws)
    if missing:
        sup.log.emit("error", phase="scaffold", error="tools this repo needs are not installed: " + "; ".join(missing))
    installed = {}
    for role in list(sup.state.extra["parts"]):
        pdir, prof = part_info(sup, role, "existing")
        installed[role] = run_step(pdir, prof, "install")
    from core import database
    if database.compose_file(ws):
        facts = database.prepare(ws, list((sup.state.extra.get("part_dirs") or {}).values()), sup.log.emit)
        sup.state.extra["database"] = facts
        sup.log.emit("notice", phase="scaffold", what=f"database setup: {facts}")
    for role in list(sup.state.extra["parts"]):
        pdir, prof = part_info(sup, role, "existing")
        inst = installed[role]
        if not inst.ok:
            sup.log.emit("stuck", phase="scaffold", reason=f"installing the {role} ({prof.get('dir')}) failed; "
                                                         f"its tasks will be skipped:\n{inst.output[-800:]}")
            sup.state.extra["parts"].pop(role)
            continue
        build, tests = run_step(pdir, prof, "build"), run_step(pdir, prof, "test")
        off = []
        if prof.get("build") and not build.ok:
            prof["build"] = None
            off.append("build (already failing before any change)")
        if prof.get("test") and not tests.tests and tests.ok and prof.get("results") != "exit":
            # the suite passed but left no per-test report (e.g. a reporter plugin missing): judge it by its exit
            # code instead of switching tests off (rehearsal 11 Dec)
            prof["results"] = "exit"
            tests = run_step(pdir, prof, "test")
            sup.log.emit("assumption", phase="scaffold", part=role,
                         text="Tests run but give no per-test report: the whole suite counts as one test")
        empty = re.search(r"no tests ran|no tests found|no test files found|0 passing|ran 0 tests|"
                          r"no test suites? found|testsuites[^>]*tests=\"0\"", tests.output, re.I)
        if prof.get("test") and not tests.tests and empty:
            # the runner works, the project just has no tests yet: keep it, the factory writes the first ones
            prof["empty_suite_ok"] = True
            sup.log.emit("assumption", phase="scaffold", part=role,
                         text="The project has no tests yet; the factory's tests will be the first ones")
        elif prof.get("test") and not tests.tests:
            for k in ("test", "test_one", "new_test", "check_tests_collect", "check_tests_lint"):
                prof[k] = None
            off.append("tests (the suite does not run on this machine)")
        failing = [t for t, ok in tests.tests.items() if not ok]
        sup.state.extra.setdefault("baseline_failing", {})[role] = failing
        sup.state.baseline_tests += [f"{role}:{t}" for t, ok in tests.tests.items() if ok]
        if role == "frontend":
            _base_styles(sup, ws, pdir, prof, tests)
        profiles[role] = prof
        sup.log.emit("baseline", phase="scaffold", part=role, passed=tests.passed, total=tests.total,
                     build_ok=build.ok, lint_ok=True, already_failing=len(failing), switched_off=off)
        for o in off:
            sup.log.emit("assumption", phase="scaffold", part=role, text=f"Gate check switched off: {o}")
    sup.state.green_sha = git.head(ws)
    sup.save()


def _base_styles(sup, ws: Path, pdir: Path, prof: dict, before: StepResult) -> None:
    """Zero-token UI polish for a bare frontend (core/ui_polish.py). Reverted if any test that passed now fails."""
    import json as _json

    from core import ui_polish
    mode = str(((config("factory").get("quality") or {}).get("ui_base_styles")) or "auto")
    opts = _json.loads((sup.rd / "options.json").read_text(encoding="utf-8")) if (sup.rd / "options.json").exists() else {}
    mode = str(opts.get("ui_base_styles") or mode).lower()
    if mode in ("off", "false", "no"):
        return
    try:
        pkg = _json.loads((pdir / "package.json").read_text(encoding="utf-8")) if (pdir / "package.json").exists() else {}
    except ValueError:
        pkg = {}
    deps = set(pkg.get("dependencies") or {}) | set(pkg.get("devDependencies") or {})
    need, why = ui_polish.needs_base_styles(pdir, deps)
    if not need:
        sup.log.emit("notice", phase="scaffold", what=f"UI base styles not added: {why}")
        return
    applied, what = ui_polish.apply(pdir, prof)
    if not applied:
        sup.log.emit("notice", phase="scaffold", what=f"UI base styles not added: {what}")
        return
    after = run_step(pdir, prof, "test") if prof.get("test") else None
    broke = [t for t, ok in (before.tests or {}).items() if ok and after is not None and not after.tests.get(t, False)]
    built = run_step(pdir, prof, "build")
    if broke or not built.ok:
        git.revert_to(ws, git.head(ws))
        sup.log.emit("notice", phase="scaffold",
                     what="UI base styles removed again: " + (f"{len(broke)} test(s) failed" if broke else "build failed"))
        return
    git.commit(ws, "style: base stylesheet for an unstyled frontend (factory)")
    prof["base_styles"] = True
    sup.log.emit("guard", phase="scaffold", guard="UI base styles",
                 what=f"{why}: added a neutral base stylesheet ({what}), 0 tokens")


def _copy_template(tpl: Path, dest: Path, app_name: str) -> None:
    shutil.copytree(tpl, dest, dirs_exist_ok=True)
    for f in dest.rglob("*"):
        if f.is_file() and (f.suffix in TEXT_SUFFIXES or f.name in ("Dockerfile", ".gitignore")):
            text = f.read_text(encoding="utf-8")
            if "{{app_name}}" in text:
                f.write_text(text.replace("{{app_name}}", app_name), encoding="utf-8")


def _restore_template(dest: Path, tpl: Path, app_name: str) -> None:
    """Put a frontend back to its plain template (node_modules goes too: it may hold half an install)."""
    shutil.rmtree(dest, ignore_errors=True)
    _copy_template(tpl, dest, app_name)


def _setup_ui(sup, dest: Path, tpl: Path, stack: str, app_name: str) -> None:
    """The run's UI library, set up by code before any model sees the app (core/ui_setup.py). One choice per run."""
    import json as _json

    from core import ui_setup
    opts = _json.loads((sup.rd / "options.json").read_text(encoding="utf-8")) if (sup.rd / "options.json").exists() else {}
    wanted = ui_setup.choice(opts)
    used, note = ui_setup.setup(dest, stack, wanted, lambda: _restore_template(dest, tpl, app_name))
    sup.state.extra["ui_library"] = used
    sup.log.emit("notice", phase="scaffold", what=f"UI library: {note}")


def scaffold(sup) -> None:
    if sup.existing_repo:
        return scaffold_existing(sup)
    bp = sup.blueprint()
    ws = path_setting("workspaces") / sup.run_id
    ws.mkdir(parents=True, exist_ok=True)
    git.init(ws)
    (ws / ".gitignore").write_text(".venv/\n.factory/\n__pycache__/\n*.db\n.env\nnode_modules/\n.aider*\n",
                                   encoding="utf-8")
    parts = {}
    for part in bp.parts:
        tpl = path_setting("stacks") / part.stack / "template"
        if not tpl.exists():
            sup.log.emit("stuck", phase="scaffold", reason=f"no template for stack '{part.stack}' yet; "
                                                            f"tasks for the {part.role} will be skipped")
            continue
        dest = ws / part.role
        _copy_template(tpl, dest, bp.app_name)
        if part.role == "frontend":
            _setup_ui(sup, dest, tpl, part.stack, bp.app_name)
        parts[part.role] = part.stack
        sup.log.emit("doc_written", phase="scaffold", name=f"{part.role}/ from template {part.stack}")
    sup.state.extra["workspace"] = str(ws)
    sup.state.extra["parts"] = parts
    sup.save()

    # install + baseline: the template itself must be green before any AI touches it
    for role, stack in parts.items():
        prof, pdir = load_profile(stack), ws / role
        inst = run_step(pdir, prof, "install")
        if not inst.ok and role == "frontend" and sup.state.extra.get("ui_library", "factory") != "factory":
            # the chosen UI library's packages did not install: plain template + Factory UI, then try again
            tpl = path_setting("stacks") / stack / "template"
            _restore_template(pdir, tpl, bp.app_name)
            from core import ui_libs
            ui_libs.install_design_system(pdir, stack)
            sup.log.emit("notice", phase="scaffold", what=f"{sup.state.extra['ui_library']} did not install; "
                                                          "the frontend uses Factory UI")
            sup.state.extra["ui_library"] = "factory"
            inst = run_step(pdir, prof, "install")
        if not inst.ok:
            raise RuntimeError(f"installing the {role} template failed:\n{inst.output[-1500:]}")
        lint, build, tests = run_step(pdir, prof, "lint"), run_step(pdir, prof, "build"), run_step(pdir, prof, "test")
        sup.log.emit("baseline", phase="scaffold", part=role, passed=tests.passed, total=tests.total,
                     lint_ok=lint.ok, build_ok=build.ok)
        sup.state.baseline_tests += [f"{role}:{t}" for t, ok in tests.tests.items() if ok]
    sha = git.commit(ws, f"chore: scaffold {bp.app_name} from templates ({', '.join(parts.values())})")
    sup.state.green_sha = sha or git.head(ws)
    sup.log.emit("commit", phase="scaffold", sha=sup.state.green_sha, message="chore: scaffold")
    sup.save()


# ---------------------------------------------------------------- build
def _test_path(prof: dict, task_id: int, n: int, content: str, prefix: str = "") -> str:
    """Where a new test file goes (profile `new_test`, e.g. "tests/test_task_{id}{n}.py").
    Java: the file must be named after its public class, so the class name decides."""
    pattern = prof.get("new_test") or f"{prof.get('test_dir', 'tests')}/test_task_{{id}}{{n}}.py"
    rel = pattern.replace("{id}", str(task_id)).replace("{n}", "" if n == 1 else f"_{n}")
    folder, name = rel.rsplit("/", 1) if "/" in rel else ("", rel)
    if name.endswith(".java"):
        m = re.search(r"public\s+(?:final\s+)?class\s+(\w+)", content or "")
        name = (m.group(1) if m else name[:-5]) + ".java"
        if prefix and not m:
            name = "Heldback" + name
    elif prefix:
        name = prefix + name
    return f"{folder}/{name}" if folder else name


class _NoCriteria(Exception):
    pass


def _expected_missing(output: str, task_files: list[str] | None) -> bool:
    """Test-first: a new test imports the component or module this task is about to create, so before the build it
    cannot be resolved. That is expected, not a broken test (final run fc61: tasks 3-5 lost every test this way and
    were marked done with no code). True when every unresolved import names one of the task's own files."""
    if not task_files:
        return False
    missing = re.findall(r"(?:Failed to resolve import|Cannot find module|Module not found[^\n]*?resolve)\s*['\"]([^'\"]+)['\"]",
                         output)
    if not missing:
        return False
    stems = {Path(f).stem.lower() for f in task_files}
    return all(Path(m).stem.lower() in stems for m in missing) and not re.search(
        r"SyntaxError|Unexpected token|error TS\d+|ReferenceError", output)


def _check_tests(pdir: Path, prof: dict, files: list[str], task_files: list[str] | None = None) -> StepResult | None:
    """New tests must at least lint and import, otherwise they would block the Builder for nothing."""
    if not files:
        return None
    lint = run_step(pdir, prof, "check_tests_lint", files)
    if not lint.ok:
        return lint
    if prof.get("check_tests_collect"):
        return run_step(pdir, prof, "check_tests_collect", files)
    if not prof.get("test_one"):
        return None
    # no collect-only command (Node, Java, ...): run the new tests once. Failing is expected (nothing is built
    # yet); a file that cannot even LOAD (missing import, syntax error) goes back to the test writer.
    r = run_step(pdir, prof, "test_one", files)
    broken = re.search(r"Failed to resolve import|Cannot find module|Module not found|SyntaxError|"
                       r"ReferenceError: \w+ is not defined|Unexpected token|error TS\d+|Transform failed",
                       r.output)
    if broken and _expected_missing(r.output, task_files):
        return None                                  # imports what this task will create: fine before the build
    return StepResult(ok=False, output=r.output, ran=True) if broken else None


def _test_in_file(test_id: str, rel: str) -> bool:
    return test_id.split("::", 1)[0].replace("\\", "/") == rel.replace("\\", "/")


def _pre_build_results(pdir: Path, prof: dict, files: list[str]) -> dict[str, bool]:
    """Per-test results of the new tests on the code as it is (before the build). {} when they cannot tell."""
    if not files or not prof.get("test_one") or prof.get("results") == "exit":
        return {}                                    # whole-suite pass/fail only: no per-test answer
    r = run_step(pdir, prof, "test_one", files)
    return {t: ok for t, ok in (r.tests or {}).items() if any(_test_in_file(t, f) for f in files)}


def _passing_too_early(sup, task: st.Task, results: dict[str, bool]) -> list[str]:
    """New tests that already pass before the build: they check nothing this task adds. Tests of criteria that only
    say "what exists keeps working" are meant to pass already and are left alone."""
    keep: set[str] = set()
    try:
        keep = keep_working_criteria(sup.read_json("requirements.json"), task.criteria)
    except (OSError, ValueError):
        pass
    return [t for t, ok in results.items() if ok and not any(names_criterion(t, c) for c in keep)]


def _bad_calls(pdir: Path, task: st.Task, files: list[str], rd: Path | None = None) -> list[str]:
    """Calls in the new tests that cannot work on the existing app (raw URL without the /api prefix the helpers add,
    a route that does not exist with that method). Read from the files: no model call, no test run."""
    from core import test_context as tc
    try:
        helpers = _test_helpers(pdir)
        planned = []
        if rd is not None:
            from core import contract
            planned = contract.routes(rd)
        out: list[str] = []
        for rel in files:
            if (pdir / rel).is_file():
                out += tc.call_problems((pdir / rel).read_text(encoding="utf-8", errors="replace"), pdir,
                                        list(getattr(task, "files", []) or []), str(getattr(task, "title", "")), helpers,
                                        planned)
        return list(dict.fromkeys(out))
    except Exception:  # noqa: BLE001 - a check, never a reason to stop
        return []


def _held_back_broken(pdir: Path, prof: dict, rel: str, content: str, task_files: list[str]) -> str:
    """Put a held-back test next to the project's tests for a moment and give it the same check as a visible one
    (lints, imports / loads). Returns the error text, or "" when it loads. Always removed again afterwards."""
    p = pdir / rel
    if p.exists():
        return ""                                    # never overwrite a real file: skip the check
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")
        check = _check_tests(pdir, prof, [rel], task_files)
        return "" if check is None or check.ok else (check.output or "does not load")
    except Exception:  # noqa: BLE001 - the check must never stop the task
        return ""
    finally:
        p.unlink(missing_ok=True)


def _criteria(sup, ids: list[str]) -> list[dict]:
    reqs = sup.read_json("requirements.json")
    return [c for c in reqs.get("criteria", []) if c["id"] in ids]


def _conventions(stack: str) -> str:
    p = path_setting("stacks") / stack / "conventions.md"
    return p.read_text(encoding="utf-8") if p.exists() else ""


def _gate(sup, role: str, pdir: Path, prof: dict, updatable: tuple[str, ...] = (),
          new_tests: tuple[str, ...] = ()) -> tuple[bool, dict, StepResult]:
    """new_tests: the task's own new test files. Each must report results: a file that ran no test at all (switched
    off by a config or script change, or never collected) fails the gate instead of passing it by silence."""
    run_step(pdir, prof, "fix")                      # deterministic auto-fixes cost no tokens
    lint, build, tests = run_step(pdir, prof, "lint"), run_step(pdir, prof, "build"), run_step(pdir, prof, "test")
    if not lint.ok and sup.existing_repo:
        lint = _lint_new_errors_only(sup, pdir, lint)
    from core.changes import is_retired, retired_numbers
    retired = retired_numbers(sup.read_json("requirements.json"))   # criteria replaced by a change request
    base = {t.split(":", 1)[1] for t in sup.state.baseline_tests if t.startswith(role + ":")}
    # a test in a file this task may update (task.update_tests) may be rewritten or renamed: gone is fine,
    # failing is not
    regressions = [t for t in base if not tests.tests.get(t, False) and not is_retired(t, retired)
                   and not (t not in tests.tests and t.split("::", 1)[0] in updatable)]
    # tests failing before the run, and new tests a partial task left failing (item 6): neither blocks this task
    already = set((sup.state.extra.get("baseline_failing") or {}).get(role, [])) | \
        set((sup.state.extra.get("known_failing") or {}).get(role, []))
    failing = [t for t, ok in tests.tests.items() if not ok and t not in already and not is_retired(t, retired)]
    suite_ran = bool(tests.tests) or not prof.get("test") or bool(prof.get("empty_suite_ok"))
    silent = [] if prof.get("results") == "exit" or not prof.get("test") else \
        [f for f in new_tests if (pdir / f).is_file() and not any(_test_in_file(t, f) for t in tests.tests)]
    ok = lint.ok and build.ok and suite_ran and not regressions and not failing and not silent
    info = {"ok": ok, "passed": tests.passed, "total": tests.total, "failing": len(failing),
            "regressions": len(regressions), "lint_ok": lint.ok, "build_ok": build.ok, "suite_ran": suite_ran,
            "failing_tests": failing[:20], "regressed_tests": regressions[:20], "silent_tests": silent,
            "failing_all": failing[:200]}
    feedback = ""
    if not lint.ok:
        feedback += "Lint errors:\n" + lint.output[-1200:] + "\n\n"
    if not build.ok:
        feedback += "Build errors:\n" + build.output[-1200:] + "\n\n"
    if regressions:
        feedback += "These tests passed before and fail now (regressions):\n" + "\n".join(
            t + ("   <- in a file you may update: if it checks the OLD behaviour the change replaced, update this "
                 "test to the new behaviour" if t.split("::", 1)[0].replace("\\", "/") in updatable else "")
            for t in regressions[:10]) + "\n\n"
    if silent:
        feedback += ("These new test files of the task ran NO test at all: " + ", ".join(silent) + ". They must run "
                     "and pass. Never change the test configuration, the test scripts or which files are tested.\n\n")
    if failing or not suite_ran:
        feedback += failing_summary(tests.tests, tests.output)
    src = _failing_test_source(pdir, failing + regressions)
    if src:
        feedback += "\n\nWhat the failing tests do (make the code satisfy exactly this):\n" + src
    tests.output = feedback.strip()
    return ok, info, tests


def _compile_errors(pdir: Path, prof: dict) -> str:
    """The output of the project's own compile check when it fails: its type check, else its build."""
    res = run_step(pdir, prof, "typecheck" if prof.get("typecheck") else "build")
    return "" if res.ok else res.output


LINT_LOC = [re.compile(r"^(?P<file>[^\s:][^:\n]*?):(?P<line>\d+):\d+", re.M),         # ruff, eslint unix, tsc
            re.compile(r"^(?P<file>[^\s(][^(\n]*?)\((?P<line>\d+),\d+\)", re.M)]         # tsc / msbuild style
ESLINT_FILE = re.compile(r"^(?P<file>\S.*\.(?:[cm]?[jt]sx?|vue))\s*$", re.M)
ESLINT_LINE = re.compile(r"^\s+(?P<line>\d+):\d+\s+(error|warning)", re.M)


def _lint_new_errors_only(sup, pdir: Path, lint: StepResult) -> StepResult:
    """Existing repo: lint errors count only on lines this task added. Errors on old lines are not ours; a lint
    output without any file:line (broken lint setup, e.g. eslint 9 with an old config) is reported, not blocking.
    (Independent review 11 Dec: a strict or broken lint would otherwise fail every attempt.)"""
    from core.review import added_lines
    ws = Path(sup.state.extra.get("workspace", pdir))
    git._git(ws, "add", "--intent-to-add", ".", check=False)
    added = {(p, n) for p, n, _ in added_lines(git._git(ws, "diff", "HEAD", "--unified=0", check=False))}
    locs: list[tuple[str, int]] = []
    for rx in LINT_LOC:
        locs += [(m.group("file").strip(), int(m.group("line"))) for m in rx.finditer(lint.output)]
    current = None                                     # eslint "stylish": file line, then indented "12:5 error"
    for raw in lint.output.splitlines():
        if ESLINT_FILE.match(raw):
            current = raw.strip()
        elif current and (m := ESLINT_LINE.match(raw)):
            locs.append((current, int(m.group("line"))))
    if not locs:
        sup.log.emit("notice", phase="build", what="lint failed without file:line output (lint setup looks broken): "
                                                   "reported, not blocking")
        return StepResult(ok=True, output="(lint setup broken: " + lint.output[-300:] + ")", ran=lint.ran)

    def ours(f: str, n: int) -> bool:
        f = f.replace("\\", "/")
        return any((n == ln) and (f.endswith(p) or p.endswith(f.lstrip("./"))) for p, ln in added)
    mine = [(f, n) for f, n in locs if ours(f, n)]
    if not mine:
        return StepResult(ok=True, output="(lint errors only on lines this task did not add)", ran=lint.ran)
    return lint


def _failing_test_source(pdir: Path, test_ids: list[str], limit: int = 2200) -> str:
    """The source of each failing test (found by its name in its file), so the builder sees what is expected:
    "expected <td> to be null" alone made it guess for 3 attempts (rehearsal 11 Dec)."""
    out, used, seen = [], 0, set()
    for tid in test_ids[:4]:
        file, _, name = tid.partition("::")
        if not name or not (pdir / file).is_file():
            continue
        title = name.split(" > ")[-1].strip()
        if not title or (file, title) in seen:
            continue
        seen.add((file, title))
        lines = (pdir / file).read_text(encoding="utf-8", errors="replace").splitlines()
        i = next((k for k, ln in enumerate(lines) if title[:40] in ln), None)
        if i is None and "::" not in title:                    # pytest: def test_x(...)
            i = next((k for k, ln in enumerate(lines) if f"def {title.split('[')[0]}(" in ln), None)
        if i is None:
            continue
        block = [lines[i]]
        for ln in lines[i + 1:i + 30]:
            if ln.strip() and not ln.startswith((" ", "\t", "}", ")")) and len(block) > 2:
                break                                         # next top-level statement
            block.append(ln)
            if re.match(r"^\s{0,4}\}\);?\s*$", ln):              # end of it(...) / test(...)
                break
        chunk = f"--- {file} ---\n" + "\n".join(block)
        if used + len(chunk) > limit:
            break
        out.append(chunk)
        used += len(chunk)
    return "\n".join(out)


def tokens_used(sup, task_id: int | None = None) -> int:
    """Tokens spent so far in this run (or on one task), from the event log."""
    from core.events import read_events
    return sum((e["data"].get("prompt_tokens") or 0) + (e["data"].get("completion_tokens") or 0)
               for e in read_events(sup.rd)
               if e["type"] == "llm_call" and (task_id is None or e.get("task") == task_id))


def build_all(sup) -> None:
    ws = Path(sup.state.extra.get("workspace", path_setting("workspaces") / sup.run_id))
    parts: dict = sup.state.extra.get("parts", {})
    b = sup.budgets()
    guard = Guard(b.minutes, sup.guard.run_tokens, b.max_attempts, sup.guard.same_error_limit)
    guard.deadline = sup.guard.deadline
    from core import changes
    for task in sup.state.tasks:              # change requests may append tasks while this loop runs
        changes.apply_pending(sup)
        if task.status in ("done", "stuck", "unverified", "dropped"):
            continue
        sup.check_control()
        if guard.time_left() < _reserve_s():
            sup.log.emit("budget", phase="build", task=task.id, what="run time budget used up; remaining tasks skipped")
            task.status, task.stuck_reason = "stuck", "time budget used up"
            sup.save()
            continue
        if guard.out_of_tokens(tokens_used(sup)):
            sup.log.emit("budget", phase="build", task=task.id,
                         what=f"run token budget ({guard.run_tokens}) used up; remaining tasks skipped")
            task.status, task.stuck_reason = "stuck", "token budget used up"
            sup.save()
            continue
        from core import sizing
        blocked = sizing.blocked_by(sup.state.tasks, task)
        if blocked:                          # what it builds on failed: building it would fail too, or fake it
            task.status = "stuck"
            task.stuck_reason = f"depends on task(s) {', '.join(map(str, blocked))}, which did not finish"
            sup.log.emit("stuck", phase="build", task=task.id, reason=task.stuck_reason)
            sup.save()
            continue
        by_id = {t.id: t for t in sup.state.tasks}
        soft_failed = [d for d in task.soft_depends_on if d in by_id and by_id[d].status in ("stuck", "dropped")]
        if soft_failed:                      # a screen on an endpoint that failed: built against the API contract
            sup.log.emit("notice", phase="build", task=task.id,
                         what=f"task(s) {', '.join(map(str, soft_failed))} of the other part did not finish; this task "
                              "is built and tested against the API contract (its tests mock the API)")
        if task.part not in parts:
            task.status, task.stuck_reason = "stuck", f"no template for the {task.part} yet"
            sup.log.emit("stuck", phase="build", task=task.id, reason=task.stuck_reason)
            sup.save()
            continue
        try:
            build_one(sup, ws, task, parts[task.part], guard)
        except Exception as e:  # noqa: BLE001 - one broken task must not end a hands-off run
            if type(e).__name__ == "StopRun":          # a Stop from the control screen still stops the run
                raise
            git.revert_to(ws, sup.state.green_sha or git.head(ws))
            task.status, task.stuck_reason = "stuck", f"crashed: {e}"[:200]
            sup.log.emit("stuck", phase="build", task=task.id, reason=task.stuck_reason)
            sup.save()
    if changes.apply_pending(sup):            # a change arrived during the last task: build its tasks too
        return build_all(sup)
    try:
        end_pass(sup, ws, parts, guard)
    except Exception as e:  # noqa: BLE001 - the end pass is a bonus: the run's result must stand without it
        if type(e).__name__ == "StopRun":
            raise
        sup.log.emit("error", phase="build", error=f"end-of-run pass failed: {e}"[:300])
    sup.state.current_task = None
    sup.save()


TEST_LIKE = re.compile(r"(^|/)(tests?|__tests__|spec|specs)/|(^|/)test_[^/]*$|_test\.[a-z]+$|\.(test|spec)\.[jt]sx?$"
                       r"|Tests?\.(java|cs|kt)$", re.I)


def _source_edits(ws: Path, since: str) -> list[str]:
    """Non-test files changed or added since `since`: what the builder actually did to the code."""
    changed = git._git(ws, "diff", "--name-only", since, check=False).splitlines()
    new = git._git(ws, "ls-files", "--others", "--exclude-standard", check=False).splitlines()
    return [f for f in dict.fromkeys(changed + new) if f and not TEST_LIKE.search(f)]


def _no_edit_feedback(out: str, previous: str | None) -> str:
    """Feedback after an attempt that changed no code: say why, ask for small edits, keep the last real failure."""
    why = ("it timed out" if "timed out" in out else
           "thinking used the whole reply; think briefly, then answer" if builder_mod.only_thinking(out) else
           "the reply was cut off at the output token limit" if "token limit" in out else "it made no edit")
    note = (f"Your previous attempt changed no code ({why}). Reply with SHORT search/replace blocks: only the lines "
            "that change plus a line of context, one small block per change, never whole functions or files.")
    return note + ("\n\nThe failure to fix is still:\n" + previous if previous else "")


def _write_task_tests(sup, ws: Path, pdir: Path, prof: dict, task: st.Task, criteria: list[dict],
                      conventions: str) -> list[str]:
    """Tests first: visible tests in the project, held-back tests in runs/<id>/held_back/. Returns test files."""
    log, role = sup.log, task.part
    log.emit("station", phase="build", task=task.id, station="write-tests")
    test_files: list[str] = []
    try:
        if not criteria or not prof.get("test_one"):
            raise _NoCriteria()
        example = (pdir / prof["example_test"]).read_text(encoding="utf-8") if prof.get("example_test") else ""
        existing = _related_tests(pdir, task, sup=sup)
        feedback_t = ""
        for t_try in (1, 2):
            tests = write_tests(pdir, task.model_dump(), criteria, example, conventions, log=log, feedback=feedback_t,
                                existing_tests=existing)
            test_files = []
            from core import guards as _g
            fixed_m = 0
            for n, f in enumerate(tests["visible"], start=1):
                rel = _test_path(prof, task.id, n, f["content"])
                (pdir / rel).parent.mkdir(parents=True, exist_ok=True)
                content, k = _g.plain_matchers(f["content"], prof.get("test_libs")) \
                    if prof.get("lang") in ("JavaScript", "TypeScript", "Node") or rel.endswith((".js", ".jsx", ".ts", ".tsx")) \
                    else (f["content"], 0)
                fixed_m += k
                (pdir / rel).write_text(content, encoding="utf-8")
                test_files.append(rel)
            for f in tests["held_back"]:
                f["content"] = _g.plain_matchers(f["content"], prof.get("test_libs"))[0] \
                    if re.search(r"\b(expect|describe|it)\(", f["content"]) else f["content"]
            if fixed_m:
                log.emit("guard", phase="build", task=task.id, guard="plain matchers",
                         what=f"{fixed_m} jest-dom matcher(s) (e.g. toBeChecked) rewritten as plain assertions: "
                              "@testing-library/jest-dom is not set up in this project")
            check = _check_tests(pdir, prof, test_files, task.files)
            if check is None or check.ok:
                bad_calls = _bad_calls(pdir, task, test_files, getattr(sup, "rd", None))
                if bad_calls:
                    log.emit("guard", phase="build", task=task.id, guard="test calls checked",
                             what=f"{len(bad_calls)} call(s) in the new tests cannot work on the app as it is"
                                  + ("; sent back to the test writer" if t_try == 1 else "; kept (second try)")
                                  + ": " + "; ".join(bad_calls[:3])[:400])
                    if t_try == 1:
                        feedback_t = ("These calls in your tests cannot work on the app as it is (checked against "
                                      "the routes the code defines and the project's test helpers). Fix them:\n- "
                                      + "\n- ".join(bad_calls[:10]))
                        continue
                from core import test_review
                verdicts = test_review.review(sup, task, criteria, pdir, test_files)
                _record_verdicts(sup, role, verdicts, t_try)
                if verdicts and t_try == 1:
                    log.emit("guard", phase="build", task=task.id, guard="test judge",
                             what=f"{len(verdicts)} test(s) judged not fair: sent back to the test writer once: "
                                  + "; ".join(test_review.line(v) for v in verdicts[:3])[:400])
                    feedback_t = test_review.feedback(verdicts)
                    continue
                if verdicts:                      # after the one rewrite: no third round
                    dropped = _drop_wrong_files(sup, role, pdir, task, test_files, verdicts)
                    log.emit("guard", phase="build", task=task.id, guard="test judge",
                             what=f"{len(verdicts)} test(s) still judged not fair after one rewrite; "
                                  + (f"dropped and parked (every test in them is wrong): {', '.join(dropped)}; "
                                     if dropped else "")
                                  + "the rest kept with a note: "
                                  + "; ".join(test_review.line(v) for v in verdicts[:3])[:400])
                    if not test_files:
                        break
                results = _pre_build_results(pdir, prof, test_files)
                passing = _passing_too_early(sup, task, results)
                if not passing:
                    break
                if t_try == 1:                   # a test that passes on the old code does not test this task
                    feedback_t = ("These tests ALREADY PASS on the current code, before anything is built, so they do "
                                  "not test this task. Rewrite them so they check what the task adds:\n- "
                                  + "\n- ".join(passing[:8]))
                    log.emit("guard", phase="build", task=task.id, guard="tests must fail first",
                             what=f"{len(passing)} new test(s) pass before the build; sent back to the test writer")
                    continue
                # still passing after one rewrite: drop the files that test nothing new (every test in them passes)
                dropped = [rel for rel in test_files
                           if (mine := [ok for t, ok in results.items() if _test_in_file(t, rel)]) and all(mine)]
                for rel in dropped:
                    (pdir / rel).unlink(missing_ok=True)
                    test_files.remove(rel)
                log.emit("guard", phase="build", task=task.id, guard="tests must fail first",
                         what=f"{len(passing)} test(s) still pass before the build; dropped file(s) that test "
                              f"nothing new: {', '.join(dropped) or '-'}")
                break
            feedback_t = check.output[-1500:]
            log.emit("edit_errors", phase="build", task=task.id,
                     errors=[f"tests written by the test writer do not run (try {t_try}): {feedback_t[-300:]}"])
            if t_try == 2:                       # still broken: drop them, never block the builder with bad tests
                for rel in test_files:
                    (pdir / rel).unlink(missing_ok=True)
                test_files = []
        held_dir = sup.rd / "held_back" / role
        held_dir.mkdir(parents=True, exist_ok=True)
        for old in held_dir.glob(f"*task_{task.id}[._]*"):           # an edited task gets fresh held-back tests
            old.unlink()
        kept_held = 0
        if prof.get("held_back", True):
            for n, f in enumerate(tests["held_back"], start=1):
                rel = _test_path(prof, task.id, n, f["content"], prefix="heldback_")
                broken = _held_back_broken(pdir, prof, rel, f["content"], task.files)
                if broken:
                    # a held-back test that cannot even load would only ever fail (final run fc61: 0/1 and 0/3)
                    log.emit("guard", phase="build", task=task.id, guard="held-back tests load",
                             what=f"held-back test {Path(rel).name} does not load; not kept: {broken[-200:]}")
                    continue
                (held_dir / Path(rel).name).write_text(f["content"], encoding="utf-8")
                kept_held += 1
        before = run_step(pdir, prof, "test_one", test_files) if test_files else None
        log.emit("tests_written", phase="build", task=task.id, files=test_files,
                 held_back=kept_held,
                 failing_before_build=(before.total - before.passed) if before else 0)
        git.commit(ws, f"test: {task.title} ({', '.join(task.criteria) or 'task ' + str(task.id)})")
    except _NoCriteria:
        log.emit("tests_written", phase="build", task=task.id, files=[], held_back=0, failing_before_build=0,
                 note="no acceptance criteria: the regression gate guards this task")
    except Exception as e:  # noqa: BLE001 - no tests is not fatal; the gate still guards regressions
        log.emit("edit_errors", phase="build", task=task.id, errors=[f"test writer failed: {e}"[:300]])
    sup.state.extra.setdefault("test_files", {})[str(task.id)] = test_files
    # which criteria each new test file checks, known now rather than guessed from test names at the end
    recorded = sup.state.extra.setdefault("test_criteria", {}).setdefault(role, {})
    for rel in test_files:
        recorded[rel] = list(task.criteria)
    return test_files


def _related_tests(pdir: Path, task: st.Task, limit: int = 3000, sup=None, code_limit: int = 5000) -> str:
    """What the test writer must agree with: the project's tests for this task's files, the factory's own tests of
    earlier tasks that touched the same files (or that a change request lets this task update), and the CURRENT code
    of the task's files. Rehearsal 12 Dec (library, change request): the change task's tests invented
    {"member_id": 1} and three loans of a book with 2 copies, because the test writer had never seen the loans API
    that task 1 had just built; 3 tries and the test doctor were spent on a test that could not pass."""
    from core import test_context as tc
    by_name = _project_tests(pdir, task, limit)
    shown = set(re.findall(r"^--- (\S+) ---", by_name, re.M))
    # helpers, then every route that exists, then the project's tests of this area (by file name, then by content:
    # final run fc61 never showed operations.test.ts, the one test that created voyages the right way)
    parts = [_test_helpers(pdir), tc.route_index(pdir, task.files), by_name,
             tc.tests_by_content(pdir, task.files, task.title, skip=shown, limit=limit)]
    if sup is not None:
        shared = set(task.files)
        # only tests that passed: a partial task's failing test is no example (fc61: task 2 copied a wrong route)
        earlier = {t.id for t in sup.state.tasks if t.id != task.id and t.status == "done" and shared & set(t.files)}
        mine, used = [], 0
        for rel in list(task.update_tests) + [r for r in _factory_test_files(pdir)
                                              if any(re.search(rf"task_{i}\b|task_{i}[._]", Path(r).name)
                                                     for i in earlier)]:
            if rel in mine or not (pdir / rel).is_file() or "heldback" in rel:
                continue
            text = (pdir / rel).read_text(encoding="utf-8", errors="replace")[: max(0, limit - used)]
            if not text:
                break
            parts.append(f"--- {rel} (the factory's tests of earlier work: same API, same field names) ---\n{text}")
            mine.append(rel)
            used += len(text)
    used = 0
    from core.repo import reference_files
    # the task's own files first, then (room left) the files that show the project's patterns: its error helper,
    # a sibling route, the seed data, so tests use the real error format and data
    for rel in list(task.files) + [f for f in reference_files(pdir, task.files) if f not in task.files]:
        p = pdir / rel
        if TEST_LIKE.search(rel) or not p.is_file() or used >= code_limit:
            continue
        # a long file: its head plus an outline of the rest, never a blind cut (fc61 lost the POST route this way)
        text = tc.fit_code(p.read_text(encoding="utf-8", errors="replace"), code_limit - used)
        parts.append(f"--- CURRENT CODE {rel} (use exactly its routes, request/response fields, types and "
                     f"seed data) ---\n{text}")
        used += len(text)
    parts.append(tc.seed_summary(pdir))
    return "\n\n".join(x for x in parts if x)


def _factory_test_files(pdir: Path) -> list[str]:
    from core.repo import walk
    return [r for r in walk(pdir, max_depth=6) if TEST_LIKE.search(r) and "task_" in Path(r).name]


HELPER_RX = re.compile(r"(^|/)(tests?|__tests__|spec)/[^/]*(helper|util|setup|fixture|factor|support|context)[^/]*\.\w+$"
                       r"|(^|/)(test-utils|testUtils|conftest)\.\w+$", re.I)


def _test_helpers(pdir: Path, limit: int = 3000) -> str:
    """The project's own test helpers (test/helpers.ts, conftest.py, test-utils.tsx ...). Final run fc61: the API is
    mounted under /api and the helper adds that prefix and the login token; the test writer called the app with raw
    URLs instead, every call got 404, and tasks 1-2 could never pass. The helpers are shown first, with a rule."""
    from core.repo import walk
    out, used = [], 0
    for rel in walk(pdir, max_depth=6):
        if not HELPER_RX.search(rel) or "node_modules" in rel or "task_" in Path(rel).name:
            continue
        text = (pdir / rel).read_text(encoding="utf-8", errors="replace")
        chunk = f"--- {rel} ---\n{text}"
        if used + len(chunk) > limit:
            chunk = chunk[: max(0, limit - used)] + "\n... (trimmed)"
        out.append(chunk)
        used += len(chunk)
        if used >= limit:
            break
    if not out:
        return ""
    return ("THE PROJECT'S TEST HELPERS: use them for every request, login and setup step exactly as the "
            "project's own tests do (they add the base path such as /api and the auth token). Never call the app or "
            "fetch with a raw URL that bypasses them.\n\n" + "\n\n".join(out))


def _project_tests(pdir: Path, task: st.Task, limit: int = 3000) -> str:
    """The project's existing tests for the files this task changes (same name stem, e.g. ProductList.test.jsx for
    ProductList.jsx, or test_products.py for products.py). The test writer must not contradict them
    (rehearsal 11 Dec: an invented "No products found" test fought the existing "No products yet." test)."""
    from core.repo import walk
    stems = {Path(f).stem.lower() for f in task.files if not TEST_LIKE.search(f)}
    if not stems:
        return ""
    out, used = [], 0
    for rel in walk(pdir, max_depth=6):
        if not TEST_LIKE.search(rel) or "task_" in Path(rel).name or "heldback" in rel:
            continue
        name = Path(rel).name.lower()
        if any(s and (name.startswith(s + ".") or name.startswith("test_" + s) or name.startswith(s + "_test")
                      or name.startswith(s + "test")) for s in stems):
            text = (pdir / rel).read_text(encoding="utf-8", errors="replace")
            chunk = f"--- {rel} ---\n{text}"
            if used + len(chunk) > limit:
                chunk = chunk[: max(0, limit - used)] + "\n... (trimmed)"
            out.append(chunk)
            used += len(chunk)
            if used >= limit:
                break
    return "\n\n".join(out)


def _protect_tests(sup, ws: Path, pdir: Path, prof: dict, task: st.Task, task_base: str, own: list[str]) -> None:
    """Never let the builder weaken tests: every test file that existed at the task's start is restored,
    except the ones a change request allowed this task to update (task.update_tests)."""
    for tf in own:
        git._git(ws, "checkout", task_base, "--", str((pdir / tf).relative_to(ws)), check=False)
    allowed = {(Path(pdir) / f).resolve() for f in task.update_tests}
    changed = git._git(ws, "diff", "--name-only", task_base, check=False).splitlines()
    changed += [f for f in git._git(ws, "ls-files", "--others", "--exclude-standard", check=False).splitlines()
                if TEST_CONFIG.search(f) and f not in changed]          # a new config file can switch tests off too
    for rel in changed:
        if TEST_LIKE.search(rel) and (ws / rel).resolve() not in allowed:
            existed = git._git(ws, "ls-tree", "--name-only", task_base, "--", rel, check=False) != ""
            if existed:
                git._git(ws, "checkout", task_base, "--", rel, check=False)
                sup.log.emit("notice", phase="build", task=task.id, what=f"restored test file the builder changed: {rel}")
        elif TEST_CONFIG.search(rel):
            # the test setup decides which tests run: changing it can switch the task's new tests off unseen
            existed = git._git(ws, "ls-tree", "--name-only", task_base, "--", rel, check=False) != ""
            if existed:
                git._git(ws, "checkout", task_base, "--", rel, check=False)
            else:
                (ws / rel).unlink(missing_ok=True)
            sup.log.emit("notice", phase="build", task=task.id, what=f"restored test configuration the builder changed: {rel}")
        elif Path(rel).name == "package.json" and _restore_test_fields(ws, rel, task_base):
            sup.log.emit("notice", phase="build", task=task.id,
                         what=f"restored the test scripts/settings in {rel} (other changes kept)")


TEST_CONFIG = re.compile(r"(^|/)(vitest|jest|karma|playwright|cypress)\.config\.[cm]?[jt]s$|(^|/)jest\.setup\.[cm]?[jt]s$"
                         r"|(^|/)(pytest\.ini|tox\.ini|phpunit\.xml(\.dist)?|\.mocharc\.\w+)$", re.I)
PKG_TEST_FIELDS = ("jest", "vitest", "mocha")


def _restore_test_fields(ws: Path, rel: str, base: str) -> bool:
    """package.json: put back the "test*" scripts and the jest/vitest/mocha settings as they were at the task's start;
    every other change (a dependency, another script) stays. Returns True when something was put back."""
    import json as _json
    old_text = git._git(ws, "show", f"{base}:{rel}", check=False)
    try:
        old, cur = _json.loads(old_text), _json.loads((ws / rel).read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return False
    if not isinstance(old, dict) or not isinstance(cur, dict):
        return False
    changed = False
    o_scripts, c_scripts = old.get("scripts") or {}, cur.get("scripts")
    if isinstance(c_scripts, dict):
        for k in set(o_scripts) | set(c_scripts):
            if k.startswith(("test", "pretest", "posttest")) and o_scripts.get(k) != c_scripts.get(k):
                if k in o_scripts:
                    c_scripts[k] = o_scripts[k]
                else:
                    c_scripts.pop(k)
                changed = True
    for k in PKG_TEST_FIELDS:
        if old.get(k) != cur.get(k):
            if k in old:
                cur[k] = old[k]
            else:
                cur.pop(k)
            changed = True
    if changed:
        indent = 4 if '\n    "' in old_text[:200] else 2
        (ws / rel).write_text(_json.dumps(cur, indent=indent, ensure_ascii=False) + "\n", encoding="utf-8")
    return changed


ASK_SHARE = 0.25         # a file the model asked for goes in whole if it takes at most this share of the budget
_STOP = {"add", "adds", "backend", "frontend", "service", "services", "route", "routes", "api", "the", "and", "for",
         "endpoint", "endpoints", "implement", "create", "expose", "new", "a", "an", "to", "of", "in", "with", "on",
         "part", "rest", "logic", "support", "build", "make", "update", "page", "tab", "component", "ui", "client"}


def _name_from(title: str) -> str:
    """camelCase file stem from a task title: "Add backend auto-plan service and route" -> "autoPlan"."""
    words = [w for w in re.findall(r"[a-z0-9]+", title.lower().split("(")[0]) if w not in _STOP][:2] or ["feature"]
    return words[0] + "".join(w.capitalize() for w in words[1:])


def _builder_files(sup, pdir: Path, task: st.Task) -> list[str]:
    """The files the builder edits besides the tests: the task's own, the registry its new files need, and files the
    model asked for in an earlier attempt. The size check before the tests and the builder count the same files."""
    files = list(task.files)
    if sup.existing_repo:
        from core import repo
        files += [f for f in repo.registration_files(pdir, task.files) + _wanted(pdir, task)[0]
                  if f not in files and (pdir / f).is_file()]
    return files


def _wanted(pdir: Path, task: st.Task) -> tuple[list[str], list[str]]:
    """Files the model asked for: (small ones, added whole; big ones, given as an outline). Small: at most ASK_SHARE
    of the builder's budget (a 15 KB schema.ts added whole made the next attempt fit no model: rerun 48ae, 14 Dec)."""
    asked = [f for f in builder_mod.WANTED.get(task.id, []) if (pdir / f).is_file()]
    cap = builder_mod.budget() * ASK_SHARE
    return ([f for f in asked if (pdir / f).stat().st_size / 4 <= cap],
            [f for f in asked if (pdir / f).stat().st_size / 4 > cap])


def _joined(sections: list[tuple[str, str]]) -> str:
    return "\n\n".join(t for _, t in sections if t).strip()


def _task_conventions(sup, ws: Path, task: st.Task, stack: str, pdir: Path, prof: dict) -> list[tuple[str, str]]:
    """The project's conventions for one task (or the stack's, in a new app) and the API contract, as sections."""
    from core import contract
    if sup.existing_repo:
        from core import repo
        part = next((p for p in sup.state.extra.get("detected", []) if p["role"] == task.part),
                    {"dir": ".", "profile": prof})
        conventions = repo.conventions(ws, {**part, "profile": prof}, task_text=task.title + " " + " ".join(
            c["text"] for c in _criteria(sup, task.criteria)))
    else:
        conventions = _conventions(stack)
        if task.part == "frontend":              # the Factory UI system (or the chosen CSS library) of a new app
            from core import ui_libs
            style = ui_libs.style_card(pdir, stack)
            if style:
                conventions = (conventions + "\n\n" + style).strip()
    api = contract.text_for(sup.rd, task)           # every part follows the same API; the task gets its part of it
    # the API the task builds or calls first: a wrong path or field fails the tests, a style slip rarely does
    return [(n, t) for n, t in (("API contract", api), ("conventions", conventions)) if t and t.strip()]


def size_report(sup, ws: Path, task: st.Task, stack: str) -> dict:
    """The size check build_one() runs before the tests, without tokens or side effects on disk: the smallest
    builder prompt of the task, the models it fits, and where a big file would move the new code (task.files is
    changed, as the build would). For `factory.py sizecheck`."""
    from core import contract, guards
    pdir, prof = part_info(sup, task.part, stack)
    criteria = _criteria(sup, task.criteria)
    if task.part == "backend" and contract.text_for(sup.rd):
        criteria = contract.api_criteria(sup.rd, criteria)
    conv = _task_conventions(sup, ws, task, stack, pdir, prof)
    secs = lambda: _call_conventions(sup, pdir, task, task.part, conv)
    moved = None
    if sup.existing_repo and not builder_mod.smallest_fits(pdir, task.model_dump(), criteria, secs(),
                                                           _builder_files(sup, pdir, task), builder_mod.MARGIN):
        moved = _place_in_new_file(pdir, task)
        if moved:
            conv.insert(0, ("where", moved))
    spec = builder_mod.config("agents")["builder"]
    files = _builder_files(sup, pdir, task)
    tokens = builder_mod.smallest_prompt(pdir, task.model_dump(), criteria, secs(), files)[0]
    models = builder_mod.builder_models()
    fits = sorted({e.split(":", 1)[1] for e in models
                   if guards.fits(e, round(tokens * builder_mod.MARGIN) + builder_mod.reserved_output(e, spec),
                                  builder_mod.reserved_output(e, spec))})
    from agents import region_edit
    region = not fits and region_edit.possible(pdir, files) and \
        region_edit.fits(pdir, task.model_dump(), criteria, files, models, builder_mod.MARGIN, secs())
    return {"tokens": tokens, "fits": fits, "region": region, "files": files, "moved": moved}


def _context(sup, pdir: Path, task: st.Task, test_files: list[str]) -> list[tuple[str, str]]:
    """What a weak model otherwise invents, as sections the builder never leaves out (agents.builder.context_first):
    the task's tests, the data types and what the project's modules export (a backend task without it wrote no code and
    asked for the schema and the helpers instead: smoke 309a-p10 1, 25 Dec)."""
    from core import test_context as tc
    text = " ".join([task.title, *task.files] + [c["text"] for c in _criteria(sup, task.criteria)])
    parts = [("tests", "TESTS THIS TASK MUST PASS (already written, do not edit them; create the files and names they "
                       "import):", tc.task_tests(pdir, test_files)),
             ("data model", "THE PROJECT'S DATA TYPES (use these names and types exactly, ids too):",
              tc.data_model(pdir, text)),
             ("project files", "WHAT THE PROJECT'S OWN FILES EXPORT (import only names listed here or seen in the code "
                               "shown, never a guessed one):", tc.signatures(pdir, task.files, text))]
    return [(name, f"{head}\n{t}") for name, head, t in parts if t]


def _call_conventions(sup, pdir: Path, task: st.Task, role: str, sections: list[tuple[str, str]],
                      test_files: list[str] = ()) -> list[tuple[str, str]]:
    """Everything the builder's instruction carries besides the task, as sections in priority order: API contract,
    conventions, outlines of big files the model asked for, the UI library card, the design brief. The builder
    keeps what its model's request holds (agents/builder.py: plan_prompt); the size check before the tests counts
    the same sections (rerun ebdf, 14 Dec: the check left out the brief and the card, passed, and the builder then
    found no model)."""
    first = builder_mod.config("agents")["builder"].get("context_first")
    out = (_context(sup, pdir, task, test_files) if first else []) + list(sections)
    if sup.existing_repo:
        from core import repo
        out += [(f"outline of {f}", f"Outline of {f} (too large to show whole; use only the names listed; do not ask "
                                    f"for the file):\n{repo.outline(pdir, f)}") for f in _wanted(pdir, task)[1]]
    if role == "frontend":
        if sup.existing_repo:
            from core import ui_libs
            libs = ui_libs.find(pdir)
            if libs:
                out.append(("UI library card", ui_libs.card(libs)))
        from core import design                 # builder only: the design brief + polish bar (core/design.py)
        out.append(("design brief", design.text_for(sup.rd)))
    return [(n, t) for n, t in out if t and t.strip()]


def _place_in_new_file(pdir: Path, task: st.Task) -> str | None:
    """A big existing file that no model's request can hold (rerun e06b, 14 Dec: voyages.ts, 11 KB, in every backend
    task): put the new code in a NEW sibling file and register it in the file that registers its siblings (app.ts,
    3 KB), instead of editing the big file. Only where such a registry exists; changes task.files. Returns the note
    for the builder, or None."""
    from core import repo
    # largest first: the file that takes most of the request is the one to keep out of it
    for f in sorted(task.files, key=lambda g: -((pdir / g).stat().st_size if (pdir / g).is_file() else 0)):
        p = pdir / f
        if not p.is_file() or builder_mod.is_test_file(f):
            continue
        folder = Path(f).parent
        new = next((g for g in task.files if not (pdir / g).exists() and Path(g).parent == folder
                    and Path(g).suffix == p.suffix), None) or (folder / (_name_from(task.title) + p.suffix)).as_posix()
        if (pdir / new).exists():
            continue
        hubs = repo.registration_files(pdir, [new])
        if not hubs:
            continue                      # nothing registers this folder's files: the big file itself must change
        task.files = [g for g in task.files if g != f] + ([new] if new not in task.files else []) + \
            [h for h in hubs if h not in task.files]
        return (f"Where the code goes: put this task's new code in the NEW file {new} (follow the pattern of the other "
                f"files in {folder.as_posix()}/) and register it in {', '.join(hubs)}. Do not edit {f}: it is too "
                "large for the model's request limit; import from it if you need something it exports.")
    return None


def build_one(sup, ws: Path, task: st.Task, stack: str, guard: Guard, retry_tests: list[str] | None = None,
              attempts: int | None = None) -> None:
    """retry_tests: the end-of-run retry of a partial task: its tests are kept as they are (no test writing, no
    split), and the attempts start from the code already committed. attempts: a cap for this call."""
    from core import changes
    role = task.part
    pdir, prof = part_info(sup, role, stack)
    sup.state.current_task = task.id
    task.status = "building"
    sup.save()
    log = sup.log
    sections = _task_conventions(sup, ws, task, stack, pdir, prof)
    conventions = _joined(sections)                  # the test writer's text
    criteria = _criteria(sup, task.criteria)
    from core import contract
    if role == "backend" and contract.text_for(sup.rd):
        criteria = contract.api_criteria(sup.rd, criteria)
    from core import sizing

    def fits(crit, margin=builder_mod.MARGIN) -> bool:
        return builder_mod.smallest_fits(pdir, task.model_dump(), crit, _call_conventions(sup, pdir, task, role,
                                                                                          sections),
                                         _builder_files(sup, pdir, task), margin)
    if retry_tests is None and not fits(criteria) and sup.existing_repo:
        note = _place_in_new_file(pdir, task)              # a big file is the reason: new code goes in a new file
        if note:
            sections.insert(0, ("where", note))
            conventions = _joined(sections)
            log.emit("guard", phase="build", task=task.id, guard="task size",
                     what="too large with the big file in it; " + note.split(":", 1)[1].strip())
            sup.save()
    # split only when the criteria make it too big: pieces that each still hold the same big file never fit (rerun
    # e06b, 14 Dec: 5 tasks became 11, all stuck)
    while retry_tests is None and not fits(criteria) and len(criteria) > 1 and fits(criteria[:1]):
        new = sizing.split_task(sup.state.tasks, task)        # too big for one request: build it in two halves
        if new is None:
            break
        log.emit("guard", phase="build", task=task.id, guard="task size",
                 what=f"the task does not fit any model in one request: split, criteria {new.criteria} moved to "
                      f"new task {new.id}")
        sup.save()
        criteria = [c for c in criteria if c["id"] in task.criteria]
    if retry_tests is None and not fits(criteria, 1.0):
        # no tests are written for a task no model can build (rerun e06b: ~80K tokens of tests for such tasks)
        base, _ = builder_mod.smallest_prompt(pdir, task.model_dump(), criteria,
                                              _call_conventions(sup, pdir, task, role, sections),
                                              _builder_files(sup, pdir, task))
        big = sorted([f for f in _builder_files(sup, pdir, task) if (pdir / f).is_file()],
                     key=lambda f: -(pdir / f).stat().st_size)[:2]
        task.status = "stuck"
        task.stuck_reason = (f"no model's request limit takes this task's smallest prompt (~{base} tokens before the "
                             "reply); largest files: " + ", ".join(f"{f} ({(pdir / f).stat().st_size // 1024} KB)"
                                                                   for f in big)
                             + ". A builder model with a larger limit is needed (Settings > Models & chains).")
        log.emit("stuck", phase="build", task=task.id, reason=task.stuck_reason)
        sup.save()
        return
    before_tests = git.head(ws)
    test_files = list(retry_tests) if retry_tests is not None else \
        _write_task_tests(sup, ws, pdir, prof, task, criteria, conventions)
    task_base = git.head(ws)

    feedback = None
    max_attempts = attempts or guard.task_attempts   # per task: an extra attempt here must not change other tasks
    existing_won = False
    doctored = False
    no_edit = False
    task_cap = config("factory")["budgets"].get("task_tokens", 0)
    attempt, info = 0, {}
    best = None                             # (snapshot sha, task_base it was made on, gate info)
    repeats, last_hash, avoid = 0, None, None   # the same failure twice in a row -> another builder model
    prefer = None                               # a model a person asked for in a hint (core/hints.py)
    told_must: list[str] = []                   # existing files added for the builder, last reported
    no_fit = ""                                 # the builder's NO_MODEL_FITS message, if that ended the attempts
    told_outline: list[str] = []                # large asked-for files given as outlines, last reported
    while attempt < max_attempts:
        attempt += 1
        sup.check_control()
        if attempt > 1:
            # a change request may have edited THIS task: rewrite its tests, then try again (rule 5)
            shape = (list(task.criteria), task.title)
            changes.apply_pending(sup)
            if (list(task.criteria), task.title) != shape:
                git.revert_to(ws, before_tests)
                criteria = _criteria(sup, task.criteria)
                log.emit("notice", phase="build", task=task.id,
                         what=f"task edited by a change request; tests rewritten for {', '.join(task.criteria)}")
                test_files = _write_task_tests(sup, ws, pdir, prof, task, criteria, conventions)
                task_base, feedback = git.head(ws), None
                max_attempts += 1 if attempt == max_attempts else 0
        spare = guard.time_left() - _reserve_s()
        if spare < _min_attempt_s():
            # an attempt that cannot finish before the reserve only eats integration's time (and is thrown away)
            log.emit("budget", phase="build", task=task.id,
                     what=f"time reserve reached ({int(max(spare, 0))} s left before it); no more attempts")
            break
        task.attempts = attempt
        task.status = "building"
        sup.save()
        log.emit("station", phase="build", task=task.id, station="build", attempt=attempt)
        files = task.files + test_files + [f for f in task.update_tests if (pdir / f).exists()]
        if sup.existing_repo:                       # existing files the change must edit, counted by the size check
            must = [f for f in _builder_files(sup, pdir, task) if f not in files]
            if must:
                if must != told_must:
                    log.emit("notice", phase="build", task=task.id,
                             what="builder also edits (existing files this change needs): " + ", ".join(must))
                    told_must = must
                files = files + must
        read = []
        conv_call = _call_conventions(sup, pdir, task, role, sections, test_files)
        big_asked = _wanted(pdir, task)[1] if sup.existing_repo else []
        if big_asked and big_asked != told_outline:
            log.emit("notice", phase="build", task=task.id,
                     what="the model asked for large files; it gets their outline: " + ", ".join(big_asked))
            told_outline = big_asked
        if sup.existing_repo and role == "frontend":    # the project's UI library's own docs for agents, if shipped
            from core import ui_libs
            libs = ui_libs.find(pdir)
            if libs:
                read = ui_libs.docs(pdir, task.title + " " + " ".join(c["text"] for c in criteria))
                if attempt == 1:
                    log.emit("notice", phase="build", task=task.id,
                             what="UI library docs for the builder: " + (", ".join(read) or "card only"))
        if sup.existing_repo:                       # the project's own patterns, read-only (error helper, a sibling)
            from core import repo
            refs = repo.reference_files(pdir, files)
            if refs and attempt == 1:
                log.emit("notice", phase="build", task=task.id,
                         what="builder reads the project's patterns from: " + ", ".join(refs))
            read = read + [f for f in refs if f not in read]
        ran, out = builder_mod.build_task(pdir, task.model_dump(), criteria, conv_call, feedback, files,
                                          log=log, attempt=attempt, existing_repo=sup.existing_repo,
                                          read_files=read, timeout=min(600.0, spare - _GATE_S),
                                          avoid_model=avoid, prefer_model=prefer,
                                          check=lambda: _compile_errors(pdir, prof))
        for f in task.files:                # a new file Aider created but the model left empty is no edit
            if (pdir / f).is_file() and (pdir / f).stat().st_size == 0 and f not in test_files:
                (pdir / f).unlink()
        if not ran:
            log.emit("edit_errors", phase="build", task=task.id, attempt=attempt, errors=[out[-400:]])
        if not ran and out.startswith("NO_MODEL_FITS"):
            no_fit, no_edit = out, True             # another attempt sends the same prompt: it cannot fit either
            break
        _protect_tests(sup, ws, pdir, prof, task, task_base, test_files)
        edits = _source_edits(ws, task_base)
        reinstall = _reinstall_if_needed(sup, role, ws, pdir, prof, edits, task.id)
        if reinstall:                       # the new dependency did not install: the gate would only show its effect
            feedback = reinstall
        no_edit = not ran and not edits
        if no_edit:
            # Aider failed (timeout, reply cut off) and wrote nothing: testing the untouched code would only feed the
            # same failure back and could send the test doctor after a correct test (run 1a6e, 12 Dec)
            feedback = _no_edit_feedback(out, feedback)
            log.emit("retry", phase="build", task=task.id, attempt=attempt, error_hash=f"no-edit-{attempt}",
                     why=feedback[:1500])
            continue
        task.status = "testing"
        sup.save()
        log.emit("station", phase="build", task=task.id, station="test", attempt=attempt)
        ok, info, res = _gate(sup, role, pdir, prof, tuple(task.update_tests), tuple(test_files))
        log.emit("test_result", phase="build", task=task.id, attempt=attempt, **info)
        if ok and not edits and not test_files:
            # final run fc61: no tests (dropped) and a builder that changed nothing passed on the old tests alone
            ok = False
            feedback = ("Nothing was changed and this task has no new tests, so the old tests passing proves nothing. "
                        "Make the change the task asks for in: " + ", ".join(task.files))
            info = {**info, "no_change": True}
        if ok:
            log.emit("station", phase="build", task=task.id, station="review", attempt=attempt)
            blocked, review_fb = _review(sup, ws, task, task_base, criteria, attempt,
                                         last=attempt >= max_attempts)
            if blocked:
                feedback = review_fb
                log.emit("retry", phase="build", task=task.id, attempt=attempt, why=review_fb[:1500],
                         error_hash=f"review-{attempt}")
                continue                             # fix in place: the tests already pass, no revert
            log.emit("station", phase="build", task=task.id, station="commit", attempt=attempt)
            sha = git.commit(ws, f"feat: {task.title} (task {task.id})")
            task.sha, task.status = sha, "done"
            sup.state.green_sha = sha or git.head(ws)
            sup.state.baseline_tests = [t for t in sup.state.baseline_tests if not t.startswith(role + ":")] + \
                [f"{role}:{t}" for t, passed in res.tests.items() if passed]
            log.emit("commit", phase="build", task=task.id, sha=sha, message=f"feat: {task.title}")
            log.emit("task_done", phase="build", task=task.id, sha=sha, changes=task.changes)
            sup.save()
            sup.push_progress(f"task {task.id} done")
            return
        if not info.get("no_change"):
            feedback = res.output
        h, is_loop = guard.record_error(task.id, feedback)
        repeats = repeats + 1 if h == last_hash else 1
        last_hash = h
        if repeats >= 2 and builder_mod.LAST_MODEL.get(task.id) and avoid != builder_mod.LAST_MODEL.get(task.id):
            avoid = builder_mod.LAST_MODEL.get(task.id)
            log.emit("guard", phase="build", task=task.id, guard="switch model",
                     what=f"the same failure twice with {avoid}: the next attempt starts with another model")
        if not (info.get("lint_ok") and info.get("build_ok")) and not info.get("failing_tests") \
                and not info.get("regressions") and edits:
            feedback = _fixer_feedback(sup, task, ws, feedback, edits) or feedback
        if (not doctored and edits and info["regressions"] == 0 and info["lint_ok"] and info["build_ok"]
                and info.get("failing_tests") and (is_loop or attempt >= max_attempts or _all_unreachable(res.output, info))
                and all(t.split("::")[0] in test_files for t in info["failing_tests"])):
            # guard "test doctor": only our NEW tests fail, again and again, and nothing else is wrong -> maybe
            # the test is wrong (rehearsal 12 Dec: search "pen" expected "Pencil" hidden; it contains "pen")
            doctored = True
            fixed = _test_doctor(sup, ws, pdir, prof, task, criteria, test_files, info, res.output, task_base)
            if fixed:
                ok2, info2, res2 = _gate(sup, role, pdir, prof, tuple(task.update_tests), tuple(test_files))
                log.emit("test_result", phase="build", task=task.id, attempt=attempt, after="test doctor", **info2)
                if ok2:
                    sha = git.commit(ws, f"feat: {task.title} (task {task.id})")
                    task.sha, task.status = sha, "done"
                    sup.state.green_sha = sha or git.head(ws)
                    sup.state.baseline_tests = [t for t in sup.state.baseline_tests if not t.startswith(role + ":")] \
                        + [f"{role}:{t}" for t, passed in res2.tests.items() if passed]
                    log.emit("commit", phase="build", task=task.id, sha=sha, message=f"feat: {task.title}")
                    log.emit("task_done", phase="build", task=task.id, sha=sha, changes=task.changes)
                    sup.save()
                    sup.push_progress(f"task {task.id} done")
                    return
                info, res, feedback = info2, res2, res2.output
                task_base = git.head(ws)                   # the corrected test is committed: attempts keep it
                is_loop, max_attempts = False, max(max_attempts, attempt + 1)
        if is_loop or attempt >= max_attempts:
            hint = _ask_human(sup, task, info, feedback)
            if hint:
                # one more attempt with the person's hint (counted as a human intervention by the answer event)
                from core import hints
                said = hints.read(hint)
                if said["model"]:
                    prefer, avoid = said["model"], None
                    log.emit("guard", phase="build", task=task.id, guard="person's hint",
                             what=f"the next attempts start with {prefer}, as asked")
                elif said["model_word"]:
                    log.emit("notice", phase="build", task=task.id,
                             what=f"the hint asks for model '{said['model_word']}', which is not in the builder's "
                                  f"chain; add it under Settings > Models & chains. Carrying on with the chain.")
                if said["test"] and info.get("failing_tests") and \
                        all(t.split("::")[0] in test_files for t in info["failing_tests"]):
                    # the person says a test is wrong: the builder may not change tests, the test doctor may
                    log.emit("guard", phase="build", task=task.id, guard="person's hint",
                             what="the hint says a test is wrong: the test doctor gets it first")
                    if _test_doctor(sup, ws, pdir, prof, task, criteria, test_files, info, res.output, task_base,
                                    hint=hint):
                        task_base = git.head(ws)           # the corrected test is committed: attempts keep it
                feedback = f"A PERSON looked at this failure and says: {hint}\n\n" + (feedback or "")
                is_loop, max_attempts = False, max(max_attempts, attempt + 1)
        own = [t for t in info.get("regressed_tests", [])
               if not any(t.startswith(f) for f in test_files) and "task_" not in t.split("::")[0]]
        if own and not existing_won and (is_loop or attempt >= max_attempts):
            # guard "existing wins" (core/guards.py): the project's own tests keep breaking. Most likely a new
            # test asks for something that contradicts them. One more try, told plainly which side wins.
            existing_won, is_loop = True, False
            max_attempts = max(max_attempts, attempt + 1)
            feedback = ("THE EXISTING TESTS WIN. These are the app's own tests and must pass again: "
                        + "; ".join(own[:5]) + ". Keep the behaviour and texts they check exactly as they were. "
                        "If one of the new tests asks for something that contradicts them, let that new test fail: "
                        "a failing new test is acceptable, a broken existing test is not.\n\n" + (feedback or ""))
            log.emit("guard", phase="build", task=task.id, guard="existing wins",
                     what=f"the app's own tests regressed twice ({', '.join(own[:3])}); one more attempt, "
                          f"existing tests take priority")
        log.emit("retry", phase="build", task=task.id, attempt=attempt, error_hash=h,
                 why=(feedback or "gate failed")[:1500])
        spent = tokens_used(sup, task.id)
        over = bool(task_cap) and spent >= task_cap and attempt < max_attempts
        if over:      # keep this attempt's code: it may still be committed as partial below
            log.emit("budget", phase="build", task=task.id,
                     what=f"task token cap reached ({spent} of {task_cap}); no more attempts")
        if edits and _partial_ok(info) and (best is None or best[1] != task_base
                                            or info.get("failing", 0) < best[2].get("failing", 0)):
            best = (_snapshot(ws, task_base), task_base, dict(info))     # the best attempt so far (run fc61: 32/34)
        if attempt < max_attempts and not (is_loop or over):
            git.revert_to(ws, task_base)
            log.emit("revert", phase="build", task=task.id, sha=task_base)
        if is_loop or over:
            break

    # ---- out of attempts: keep the best attempt when the last one is worse (or broke something)
    if best and best[0] and best[1] == task_base and (no_edit or not _partial_ok(info)
                                                      or info.get("failing", 0) > best[2].get("failing", 0)):
        git.revert_to(ws, task_base)
        git._git(ws, "read-tree", "-m", "-u", task_base, best[0])
        log.emit("guard", phase="build", task=task.id, guard="best attempt",
                 what=f"kept the best attempt ({best[2].get('failing')} new test(s) failing) instead of the last one "
                      f"({'no edit' if no_edit else str(info.get('failing')) + ' failing'})")
        info, no_edit = best[2], False
    if no_edit:                                     # the last attempt wrote nothing: there is no code to keep
        git.revert_to(ws, sup.state.green_sha or task_base)
        task.status = "stuck"
        wanted = builder_mod.WANTED.get(task.id) or []
        task.stuck_reason = (no_fit.replace("NO_MODEL_FITS: ", "", 1) + ". A builder model with a larger limit is "
                             "needed (Settings > Models & chains)") if no_fit else \
                            ("the builder changed no code on its last attempt: the model kept asking for files ("
                             + ", ".join(wanted) + "); the prompt with them may be too large for the models in the "
                             "chain" if wanted else
                             "the builder changed no code on its last attempt (timed out or reply cut off)")
        log.emit("revert", phase="build", task=task.id, sha=sup.state.green_sha)
        log.emit("stuck", phase="build", task=task.id, reason=task.stuck_reason)
    elif not info:
        task.status, task.stuck_reason = "stuck", "no time left to build it"
        log.emit("stuck", phase="build", task=task.id, reason=task.stuck_reason)
    elif info.get("no_change"):
        git.revert_to(ws, sup.state.green_sha or task_base)
        task.status, task.stuck_reason = "stuck", "the builder made no change and there are no new tests"
        log.emit("stuck", phase="build", task=task.id, reason=task.stuck_reason)
    elif info["regressions"] == 0 and info["lint_ok"] and info["build_ok"] and info["suite_ran"]:
        sha = git.commit(ws, f"feat(partial): {task.title} (task {task.id}; {info['failing']} new test(s) failing)")
        task.sha, task.status = sha, "unverified"
        sup.state.green_sha = sha or git.head(ws)       # later reverts must not undo pushed work (run fc61)
        mark_known_failing(sup, role, task.id, info.get("failing_all") or info.get("failing_tests") or [])
        log.emit("task_partial", phase="build", task=task.id, failing=info["failing"], sha=sha)
        sup.save()
        sup.push_progress(f"task {task.id} partial (existing tests pass)")
    else:
        git.revert_to(ws, sup.state.green_sha or task_base)
        task.status = "stuck"
        task.stuck_reason = (f"{info['regressions']} regression(s)" if info["regressions"] else
                             "lint/build failed" if not (info["lint_ok"] and info["build_ok"]) else
                             "tests could not run")
        log.emit("revert", phase="build", task=task.id, sha=sup.state.green_sha)
        log.emit("stuck", phase="build", task=task.id, reason=task.stuck_reason)
    sup.save()


def _review(sup, ws: Path, task: st.Task, base: str, criteria: list[dict], attempt: int,
            last: bool) -> tuple[bool, str]:
    """Rule checks on every passing attempt (free); AI review once, when the task is about to be committed.
    Returns (blocked, feedback). On the last attempt nothing blocks any more: findings are reported."""
    from core import review
    cfg = (config("factory").get("quality") or {}).get("review") or {}
    findings = review.rule_checks(ws, base) if cfg.get("rules", True) else []
    blockers = [f for f in findings if f["severity"] == "blocker"]
    ai_ran = False
    if not blockers and _ai_mode(cfg) != "off":
        try:
            findings += review.ai_review(sup, ws, base, task, criteria)
            ai_ran = True
        except Exception as e:  # noqa: BLE001 - a failed review never blocks a passing task
            sup.log.emit("notice", phase="build", task=task.id, what=f"AI review skipped: {e}"[:200])
        if _ai_mode(cfg) == "blocking":
            blockers = [f for f in findings if f["severity"] == "blocker"]
    blocked = bool(blockers) and not last
    sup.log.emit("review", phase="build", task=task.id, attempt=attempt, approve=not blockers,
                 problems=[f"{f['rule_id']} {f['severity']} {f['file']}:{f['line']} {f['issue']}" for f in findings][:12],
                 blockers=len(blockers), majors=sum(f["severity"] == "major" for f in findings),
                 minors=sum(f["severity"] == "minor" for f in findings), ai=ai_ran, final=not blocked,
                 findings=findings[:20])
    if not blocked:
        review.write_doc(sup, task, findings, ai_ran)
    return blocked, review.feedback_text(blockers) if blocked else ""


def _recorded_coverage(sup, role: str, pdir: Path, prof: dict, res: StepResult, all_ids: list[str]) -> set[str]:
    """Criteria covered by the factory's own test files, as recorded when they were written: a file whose tests all
    ran and passed covers the criteria of its task. Name matching stays as well, so no count can go down
    (final run fc61: both suites green, coverage shown as 1/12 because the test names had no "ac_<n>")."""
    out: set[str] = set()
    whole_suite_ok = prof.get("results") == "exit" and res.total and res.passed == res.total
    for rel, crits in ((sup.state.extra.get("test_criteria") or {}).get(role) or {}).items():
        if not (pdir / rel).is_file():
            continue
        mine = [ok for t, ok in res.tests.items() if _test_in_file(t, rel)]
        if (mine and all(mine)) or whole_suite_ok:
            out |= {c for c in crits if c in all_ids}
    return out


def _criteria_in_test_files(pdir: Path, ids: list[str]) -> set[str]:
    from core.repo import walk
    found: set[str] = set()
    for rel in walk(pdir, max_depth=6):
        if TEST_LIKE.search(rel):
            try:
                text = (pdir / rel).read_text(encoding="utf-8", errors="replace").lower()
            except OSError:
                continue
            found |= {c for c in ids if names_criterion(text, c)}
    return found


def names_criterion(name: str, cid: str) -> bool:
    """Does a test name (or test file text) name criterion cid? test_ac_7_..., "AC-7 badges > ...", "ac7", "AC 7";
    never AC-70 for AC-7 (rehearsal 2aa1: Vitest names "ProductList AC-7 badge display > ..." were not counted,
    so a run with every test green showed 6/10 criteria covered)."""
    n = cid.split("-")[-1]
    # also camelCase names (JUnit "testAc7ShowsBadge", Go "TestAC7..."): "test" may sit right before "ac"
    return bool(re.search(rf"(?<![a-z0-9])(?:test_?)?ac[-_ ]?0*{re.escape(n)}(?![0-9])", name.lower()))


KEEP_WORKING = re.compile(r"\b(existing|current|today)\b.*\b(continu\w*|keep\w*|still|remain\w*|unchanged|"
                          r"pass\w*|as before|work\w*)\b", re.I)


def keep_working_criteria(reqs: dict, ids: list[str]) -> set[str]:
    """Criteria that only say "what exists keeps working". The part's whole old test suite passing (no regressions)
    is their test, so they count as covered when the suite is green."""
    text = {c["id"]: str(c.get("text", "")) for c in reqs.get("criteria", [])}
    return {c for c in ids if KEEP_WORKING.search(text.get(c, ""))}


def _ai_mode(cfg: dict) -> str:
    """quality.review.ai: "off" | "advisory" | "blocking". YAML reads a bare off as False: treat that as off too."""
    v = cfg.get("ai", "off")
    return "off" if v in (False, None, "off", "false", "no") else str(v)


def _ask_human(sup, task: st.Task, info: dict, feedback: str | None) -> str | None:
    """Opt-in (human_help.mode: on_stuck): before a task ends partial or stuck, ask a person on the control screen
    for a hint and wait human_help.wait_seconds. No answer -> None, the run carries on as before (never hangs)."""
    cfg = config("factory").get("human_help") or {}
    if str(cfg.get("mode", "off")).lower() != "on_stuck":
        return None
    asked_tasks = sup.state.extra.setdefault("human_asked_tasks", [])
    if task.id in asked_tasks or len(asked_tasks) >= int(cfg.get("max_per_run", 2)):
        return None                                   # once per task, a few per run
    asked_tasks.append(task.id)
    sup.save()
    from core import questions
    fails = ", ".join(t.split(" > ")[-1] for t in (info.get("failing_tests") or [])[:3]) or "-"
    q = (f"Task {task.id} \"{task.title}\" keeps failing. Failing: {fails}"
         + (f"; {info.get('regressions')} existing test(s) broken" if info.get("regressions") else "")
         + f". Key error: {(feedback or '').strip().splitlines()[-1][:160] if feedback else '-'}. "
           "A one-line hint for the builder? (Answering counts as a human intervention; leave it to let the "
           f"factory carry on in {int(cfg.get('wait_seconds', 180))} s.)")
    ans = questions.ask(sup.rd, sup.log, q, phase="build", timeout_s=int(cfg.get("wait_seconds", 180)))
    if not ans:
        sup.log.emit("assumption", phase="build", task=task.id, text="No answer to the question: carried on alone")
        return None
    return ans.strip()[:600]


def _all_unreachable(output: str, info: dict) -> bool:
    """Every failing new test got 404/401 back: the test cannot reach the app (wrong path, no token), so waiting for
    more builder attempts is pointless; call the test doctor now."""
    n = len(info.get("failing_tests") or [])
    hits = len(re.findall(r"expected 40[14] to (?:be|equal)|40[14] (?:!=|does not equal)|assert 40[14] ==", output or ""))
    return n > 0 and hits >= n


def _test_doctor(sup, ws: Path, pdir: Path, prof: dict, task: st.Task, criteria: list[dict], test_files: list[str],
                 info: dict, output: str, task_base: str, hint: str = "") -> bool:
    """One small call: is the failing new test itself wrong? If so, write the corrected test (only our own test
    file, committed on top of the task's code), and return True."""
    from agents.base import run_agent
    file = info["failing_tests"][0].split("::")[0]
    if file not in test_files or not (pdir / file).is_file():
        return False
    changed = [f for f in git._git(ws, "diff", "--name-only", task_base, check=False).splitlines()
               if not TEST_LIKE.search(f)][:3]
    code = "\n".join(f"--- {f} ---\n" + (ws / f).read_text(encoding="utf-8", errors="replace")[:2500]
                     for f in changed if (ws / f).is_file())
    from core import test_context as tc
    tfiles, ttitle = list(getattr(task, "files", []) or []), str(getattr(task, "title", "") or "")
    app = "\n\n".join(x for x in (_test_helpers(pdir, 2000), tc.route_index(pdir, tfiles, 1800),
                                   tc.tests_by_content(pdir, tfiles, ttitle, limit=2000, max_files=1)) if x)
    before_bad = len(_bad_calls(pdir, task, [file], getattr(sup, "rd", None)))
    before_fail = sum(1 for t in info.get("failing_tests") or [] if _test_in_file(t, file))
    try:
        out = run_agent("test_doctor", {"criteria": "\n".join(f"- {c['id']}: {c['text']}" for c in criteria),
                                        "path": file, "test": (pdir / file).read_text(encoding="utf-8")[:6000],
                                        "failure": output[-1500:], "code": code[:6000] or "(no code changed)",
                                        "app": app or "(not available)", "hint": hint or "(nobody)"},
                        log=sup.log, phase="build", task=task.id)
    except Exception as e:  # noqa: BLE001 - the doctor is optional
        sup.log.emit("notice", phase="build", task=task.id, what=f"test doctor skipped: {e}"[:200])
        return False
    verdict, why = str(out.get("verdict", "code")).lower(), str(out.get("why", ""))[:300]
    if verdict != "test" or not str(out.get("content", "")).strip():
        sup.log.emit("guard", phase="build", task=task.id, guard="test doctor",
                     what=f"the test looks right, the code must change: {why}")
        return False
    (pdir / file).write_text(out["content"], encoding="utf-8")
    check = _check_tests(pdir, prof, [file])
    if check is not None and not check.ok:                # the corrected test does not even load: keep the old one
        git._git(ws, "checkout", "HEAD", "--", str((pdir / file).relative_to(ws)), check=False)
        return False
    # the fix must make things better, never just different (fc61: the doctor swapped a working route for one that
    # does not exist, 2 failing before and after, and task 2 then copied that test)
    after_bad = len(_bad_calls(pdir, task, [file], getattr(sup, "rd", None)))
    after = run_step(pdir, prof, "test_one", [file]) if prof.get("test_one") else None
    after_fail = sum(1 for t, ok in (after.tests if after else {}).items() if not ok and _test_in_file(t, file))
    better = after_bad < before_bad or (after is not None and after.tests and after_fail < before_fail)
    unverifiable = after is None and after_bad == before_bad        # no way to run one test file: trust the check
    if after_bad > before_bad or not (better or unverifiable):
        git._git(ws, "checkout", "HEAD", "--", str((pdir / file).relative_to(ws)), check=False)
        sup.log.emit("guard", phase="build", task=task.id, guard="test doctor",
                     what=f"correction rejected: it did not improve the test (failing {before_fail} -> {after_fail}, "
                          f"bad calls {before_bad} -> {after_bad}): {why}"[:400])
        return False
    rel = str((pdir / file).relative_to(ws))
    git._git(ws, "commit", "-q", "-m", f"test: corrected by the test doctor (task {task.id})", "--", rel, check=False)
    sup.log.emit("guard", phase="build", task=task.id, guard="test doctor", what=f"corrected the test {file}: {why}")
    return True


MANIFESTS = re.compile(r"(^|/)(package\.json|pnpm-lock\.yaml|package-lock\.json|yarn\.lock|requirements[^/]*\.txt|"
                       r"pyproject\.toml|poetry\.lock|uv\.lock|pom\.xml|build\.gradle(\.kts)?|go\.mod|go\.sum|"
                       r"[^/]+\.csproj|Gemfile(\.lock)?|composer\.json)$")


def _reinstall_if_needed(sup, role: str, ws: Path, pdir: Path, prof: dict, edits, task_id) -> str | None:
    """The builder changed a dependency manifest (a new package): run the part's install again, once per distinct
    manifest content, so the gate tests the code with the dependency present. Returns feedback when the install
    failed, else None. (Install only ran at scaffold time; a new import then failed as "module not found".)"""
    changed = [f for f in edits if MANIFESTS.search(f.replace("\\", "/"))]
    if not changed or not prof.get("install"):
        return None
    import hashlib
    sig = hashlib.sha1("".join((ws / f).read_text(encoding="utf-8", errors="replace") if (ws / f).is_file() else ""
                               for f in sorted(changed)).encode()).hexdigest()
    seen = sup.state.extra.setdefault("manifest_sig", {})
    if seen.get(role) == sig:
        return None
    res = run_step(pdir, prof, "install")
    seen[role] = sig
    sup.log.emit("guard", phase="build", task=task_id, guard="reinstall",
                 what=f"dependency manifest changed ({', '.join(changed)}): install "
                      + ("ok" if res.ok else "FAILED"))
    if res.ok:
        return None
    return ("You changed the dependencies (" + ", ".join(changed) + ") and the install FAILED. Use a package and "
            "version that exist, or do it without a new dependency:\n" + res.output[-1200:])


def _fixer_feedback(sup, task, pdir: Path, feedback: str, edits) -> str | None:
    """Compile/lint-only failure: the fixer sees just the error lines and the changed files and returns one exact
    instruction. The builder then gets that instruction and the errors, not the whole gate output."""
    errors = "\n".join(l for l in (feedback or "").splitlines()
                       if re.search(r"error|Error|ERR|\.(ts|tsx|js|py|java|go|cs):\d+|line \d+", l))[:2500]
    if not errors:
        return None
    code = ""
    for rel in list(edits)[:3]:
        p = Path(rel) if Path(rel).is_absolute() else pdir / rel
        if p.is_file():
            code += f"--- {rel} ---\n{p.read_text(encoding='utf-8', errors='replace')[:2500]}\n"
    try:
        from agents.base import run_agent
        out = run_agent("fixer", {"failure": errors, "code": code or "(not available)"},
                        log=sup.log, phase="build", task=task.id)
    except Exception as e:  # noqa: BLE001 - optional help
        sup.log.emit("notice", phase="build", task=task.id, what=f"fixer skipped: {e}"[:200])
        return None
    if not out.get("instruction"):
        return None
    return (f"The code does not compile/lint. Cause: {out.get('cause', '')}\nDo exactly this: {out['instruction']}"
            f"\n\nThe errors:\n{errors[:1500]}")


def _record_verdicts(sup, role: str, verdicts: list[dict], t_try: int) -> None:
    """Judge verdicts per test file (state.extra.test_verdicts), for FACTORY.md and the end-of-run pass."""
    store = sup.state.extra.setdefault("test_verdicts", {})
    for v in verdicts:
        store.setdefault(f"{role}:{v['file']}", []).append({**v, "round": t_try})


def _drop_wrong_files(sup, role: str, pdir: Path, task, test_files: list[str], verdicts: list[dict]) -> list[str]:
    """After the one rewrite: a test file whose every test is still wrong_call/wrong_shape cannot be a fair baseline.
    It leaves the task (removed from test_files) and is parked under the run folder with the verdicts; a file with
    some good tests stays, with its verdicts noted."""
    from core import test_review
    dropped = []
    for rel in list(test_files):
        wrong = {v["test"] for v in verdicts if v["file"] == rel and v["verdict"] in test_review.WRONG and v["test"]}
        text = (pdir / rel).read_text(encoding="utf-8", errors="replace") if (pdir / rel).is_file() else ""
        if not wrong or len(wrong) < max(1, test_review.count_tests(text)):
            continue
        park_test(sup, role, task.id, rel, text, "judged wrong before the build, twice: "
                  + "; ".join(test_review.line(v) for v in verdicts if v["file"] == rel)[:1500])
        (pdir / rel).unlink(missing_ok=True)
        test_files.remove(rel)
        dropped.append(rel)
    return dropped


def park_test(sup, role: str, task_id: int, rel: str, text: str, why: str) -> None:
    """Keep a test the run could not use: runs/<id>/pending_tests/<role>/<file>, with a note next to it. Copied into
    the project's factory-logs/pending-tests/ when the trail is written."""
    d = sup.rd / "pending_tests" / role
    d.mkdir(parents=True, exist_ok=True)
    name = rel.replace("\\", "/").replace("/", "__")
    (d / name).write_text(text, encoding="utf-8")
    (d / (name + ".why.md")).write_text(f"# {rel}\n\nTask {task_id} ({role}).\n\n{why}\n", encoding="utf-8")
    sup.state.extra.setdefault("parked_tests", []).append({"role": role, "task": task_id, "file": rel,
                                                           "why": why[:400]})


def _owned_failing(sup, role: str, task_id: int) -> list[str]:
    owners = sup.state.extra.get("known_failing_task") or {}
    return [k.split(":", 1)[1] for k, v in owners.items() if v == task_id and k.startswith(role + ":")]


def unmark_known_failing(sup, role: str, task_id: int) -> list[str]:
    """Undo mark_known_failing for one task (before its end-of-run retry, or once its tests pass or are parked)."""
    mine = _owned_failing(sup, role, task_id)
    known = (sup.state.extra.get("known_failing") or {}).get(role, [])
    sup.state.extra.setdefault("known_failing", {})[role] = [t for t in known if t not in mine]
    for t in mine:
        sup.state.extra["known_failing_task"].pop(f"{role}:{t}", None)
    return mine


def _time_for_attempt(guard: Guard) -> bool:
    return guard.time_left() - _reserve_s() >= _min_attempt_s()


def end_pass(sup, ws: Path, parts: dict, guard: Guard) -> None:
    """After the last task: one more look at every partial task, in order.
    1. Its failing tests may pass now (a later task added what was missing): done.
    2. A test is reopened ONLY with evidence that the test is wrong: a call the app cannot answer (checked by code)
       or every failing call got 404/401. Then the Test Judge (with the failure) must also say wrong_call/wrong_shape,
       and the test doctor rewrites it under its "must improve" rule. Tests stay the baseline otherwise.
    3. If time allows, one builder attempt with the tests as they are, starting from the committed code.
    4. Still failing: the test files are parked (runs/<id>/pending_tests, then factory-logs/pending-tests/) and
       removed from the project, so the delivered branch has no failing tests."""
    from core import test_review
    log = sup.log
    for task in [t for t in sup.state.tasks if t.status == "unverified" and t.part in parts]:
        role = task.part
        pdir, prof = part_info(sup, role, parts[role])
        files = sorted({t.split("::")[0] for t in _owned_failing(sup, role, task.id)})
        files = [f for f in files if (pdir / f).is_file()]
        if not files or not prof.get("test_one"):
            continue
        sup.check_control()
        unmark_known_failing(sup, role, task.id)
        log.emit("station", phase="build", task=task.id, station="end-of-run retry")
        now = run_step(pdir, prof, "test_one", files)
        still = [t for t, ok in now.tests.items() if not ok]
        if now.tests and not still:
            _end_done(sup, task, "its tests pass now (a later task added what was missing)")
            continue
        criteria = _criteria(sup, task.criteria)
        evidence = _bad_calls(pdir, task, files, getattr(sup, "rd", None))
        if not evidence and _all_unreachable(now.output, {"failing_tests": still}):
            evidence = ["every failing call got 404/401 back"]
        if evidence and _time_for_attempt(guard):
            texts = {f: (pdir / f).read_text(encoding="utf-8", errors="replace") for f in files}
            try:
                verdicts = test_review.judge(sup, task, criteria, texts, pdir, failure=now.output)
            except Exception as e:  # noqa: BLE001
                verdicts = []
                log.emit("notice", phase="build", task=task.id, what=f"test judge skipped: {e}"[:200])
            _record_verdicts(sup, role, verdicts, 3)
            wrong = [v for v in verdicts if v["verdict"] in test_review.WRONG]
            log.emit("guard", phase="build", task=task.id, guard="end-of-run test check",
                     what=f"evidence the test may be wrong ({'; '.join(evidence[:2])[:200]}); judge: "
                          + (", ".join(test_review.line(v) for v in wrong[:2])[:300] if wrong else
                             "the tests stand"))
            base = f"{task.sha}~1" if task.sha else git.head(ws)          # the doctor sees the task's code change
            if wrong and _test_doctor(sup, ws, pdir, prof, task, criteria, files, {"failing_tests": still},
                                      now.output, base):
                now = run_step(pdir, prof, "test_one", files)
                still = [t for t, ok in now.tests.items() if not ok]
                if now.tests and not still:
                    _end_done(sup, task, "a wrong test was corrected (judge and test doctor agreed)")
                    continue
        if _time_for_attempt(guard):
            build_one(sup, ws, task, parts[role], guard, retry_tests=files, attempts=1)
            if task.status == "done":
                unmark_known_failing(sup, role, task.id)
                continue
            if task.status == "stuck":                     # the retry failed: the committed partial code stays
                task.status, task.stuck_reason = "unverified", None
            unmark_known_failing(sup, role, task.id)
            now = run_step(pdir, prof, "test_one", files)
            still = [t for t, ok in now.tests.items() if not ok] or still
        _park_failing(sup, ws, pdir, role, task, files, still, now.output)


def _end_done(sup, task, why: str) -> None:
    task.status = "done"
    sup.log.emit("task_done", phase="build", task=task.id, sha=task.sha, end_pass=True, why=why)
    sup.save()


def _park_failing(sup, ws: Path, pdir: Path, role: str, task, files: list[str], still: list[str], output: str) -> None:
    for rel in files:
        text = (pdir / rel).read_text(encoding="utf-8", errors="replace")
        fails = [t for t in still if _test_in_file(t, rel)]
        park_test(sup, role, task.id, rel, text,
                  f"Still failing at the end of the run ({len(fails)} test(s)): " + ", ".join(fails[:10])
                  + "\n\nLast failure:\n```\n" + (output or "")[-1500:] + "\n```")
        (pdir / rel).unlink(missing_ok=True)
    sha = git.commit(ws, f"test: park the failing tests of partial task {task.id} (see factory-logs/pending-tests)")
    if sha:
        sup.state.green_sha = sha
    sup.log.emit("guard", phase="build", task=task.id, guard="tests parked",
                 what=f"{len(files)} test file(s) still failing at the end parked and removed from the project: "
                      + ", ".join(files))
    sup.save()
    sup.push_progress(f"task {task.id}: failing tests parked")


def mark_known_failing(sup, role: str, task_id: int, tests: list[str]) -> None:
    """A partial task's failing new tests: later tasks' gates ignore them (they would otherwise fail every later task
    of the part), and the end-of-run pass knows which task they belong to."""
    known = sup.state.extra.setdefault("known_failing", {}).setdefault(role, [])
    known += [t for t in tests if t not in known]
    owners = sup.state.extra.setdefault("known_failing_task", {})
    for t in tests:
        owners[f"{role}:{t}"] = task_id
    sup.log.emit("guard", phase="build", task=task_id, guard="known failing",
                 what=f"{len(tests)} new test(s) of this partial task marked known-failing: later tasks are not "
                      f"blocked by them; they are tried again at the end")


def _partial_ok(info: dict) -> bool:
    """Gate result that could be delivered as partial: nothing broken, only new tests failing."""
    return bool(info) and info.get("regressions", 1) == 0 and info.get("lint_ok") and info.get("build_ok") \
        and info.get("suite_ran") and not info.get("no_change")


def _snapshot(ws: Path, base: str) -> str | None:
    """Save the working tree as a commit object (HEAD, branch and files untouched); kept by a ref until reused."""
    try:
        git._git(ws, "add", "-A")
        tree = git._git(ws, "write-tree")
        sha = git._git(ws, "commit-tree", tree, "-p", base, "-m", "factory: best attempt so far")
        git._git(ws, "update-ref", "refs/factory/best-attempt", sha)
        git._git(ws, "reset", "-q")
        return sha
    except Exception:  # noqa: BLE001 - a snapshot is a bonus
        return None


_GATE_S = 90.0          # time kept after the builder for the gate (tests, lint, build) of the same attempt


def _min_attempt_s() -> float:
    """The least time worth starting an attempt with: a short builder call plus its gate."""
    return float(config("factory")["budgets"].get("min_attempt_seconds", 180))


def _reserve_s() -> float:
    """Seconds kept free at the end of the run for integration and delivery (no tokens, but they take time)."""
    return float(config("factory")["budgets"].get("reserve_minutes", 6)) * 60


# ---------------------------------------------------------------- integration
def _ui_check(sup, pdir: Path, url: str | None) -> None:
    """Look-and-feel checks of the delivered frontend (core/ui_checks.py): reported in the trail, never a failure.
    Existing repos: only the files this run changed."""
    try:
        from core import ui_checks
        files = None
        base = sup.state.extra.get("base_sha")
        if sup.existing_repo and base:
            ws = Path(sup.state.extra["workspace"])
            rel = pdir.resolve().relative_to(ws.resolve()).as_posix() if pdir.resolve() != ws.resolve() else ""
            out = git._git(ws, "diff", "--name-only", base, "HEAD", check=False) or ""
            files = [f[len(rel) + 1:] if rel else f for f in out.split() if not rel or f.startswith(rel + "/")]
        ui_checks.run(sup, pdir, url, files)
    except Exception as e:  # noqa: BLE001 - a report, never a failure
        sup.log.emit("notice", phase="integration", what=f"UI check skipped: {e}"[:300])


def integration(sup) -> None:
    parts: dict = sup.state.extra.get("parts", {})
    bp = sup.blueprint()
    reqs = sup.read_json("requirements.json")
    all_ids = [c["id"] for c in reqs.get("criteria", []) if not c.get("superseded_by")]
    api_url = None                                   # the started backend, handed to the frontend
    started: list = []                               # how to stop each part started for the runtime check
    if sup.existing_repo and sup.state.extra.get("database", {}).get("database"):
        # the final check runs as from a fresh clone: reset the database with the repo's own scripts first
        from core import database
        ok = database.reset(Path(sup.state.extra["workspace"]),
                            list((sup.state.extra.get("part_dirs") or {}).values()), sup.log.emit)
        sup.log.emit("notice", phase="integration", what=f"database reset before the final check: {'OK' if ok else 'not done'}")
    for role, stack in sorted(parts.items(), key=lambda kv: kv[0] == "frontend"):
        pdir, prof = part_info(sup, role, stack)
        # final full test run + criteria coverage (tests are named test_ac_<n>_...)
        res = run_step(pdir, prof, "test")
        from core.changes import is_retired, retired_numbers
        retired = retired_numbers(reqs)
        gone = [t for t in res.tests if is_retired(t, retired)]
        for t in gone:                          # tests of replaced criteria check old behaviour: not counted
            res.tests.pop(t)
        res.total, res.passed = len(res.tests), sum(res.tests.values())
        covered = {cid for cid in all_ids for t, ok in res.tests.items() if ok and names_criterion(t, cid)}
        if prof.get("results") == "exit" and res.passed == res.total and res.total:
            # no per-test report (e.g. ng test): a criterion counts as covered when a test named after it exists
            # in the suite that passed
            covered = _criteria_in_test_files(pdir, all_ids)
        covered |= _recorded_coverage(sup, role, pdir, prof, res, all_ids)
        already = set((sup.state.extra.get("baseline_failing") or {}).get(role, []))
        old_fail = sum(1 for t, ok in res.tests.items() if not ok and t in already)
        if res.total and res.passed + old_fail == res.total and sup.existing_repo:
            # "existing ... keeps working" criteria are covered by the old suite, when it is all green; credited
            # to the part their wording points at (UI words -> frontend, API words -> backend), else to every part
            from core.guards import part_of
            ctext = {c["id"]: str(c.get("text", "")) for c in reqs.get("criteria", [])}
            covered |= {c for c in keep_working_criteria(reqs, all_ids) if part_of(ctext[c]) in (None, role)}
        sup.log.emit("test_result", phase="integration", final=True, part=role, passed=res.passed, total=res.total,
                     ok=res.passed + old_fail == res.total and res.total > 0, already_failing=old_fail,
                     retired=len(gone),
                     criteria_covered=len(covered), criteria_total=len(all_ids),
                     uncovered=[c for c in all_ids if c not in covered])
        # held-back tests: copied in, run once, removed (never committed, never seen by the builder)
        # held-back tests of delivered tasks only: a stuck task's work was reverted, its hidden tests would fail
        delivered = {t.id for t in sup.state.tasks if t.status in ("done", "unverified")}
        held = sorted(f for f in (sup.rd / "held_back" / role).glob("*") if f.is_file()
                      and (m := re.search(r"task_(\d+)", f.name)) and int(m.group(1)) in delivered)
        if held and prof.get("test_one"):
            dest = (pdir / _test_path(prof, 0, 1, "")).parent       # next to the project's own tests
            dest.mkdir(parents=True, exist_ok=True)
            copied = []
            for f in held:
                shutil.copyfile(f, dest / f.name)
                copied.append((dest / f.name).relative_to(pdir).as_posix())
            hb = run_step(pdir, prof, "test_one", copied)
            for c in copied:
                (pdir / c).unlink(missing_ok=True)
            sup.log.emit("test_result", phase="integration", held_back=True, part=role, passed=hb.passed, total=hb.total,
                         ok=hb.passed == hb.total)
        # runtime check: Docker when the part has a Dockerfile and Docker runs, else start it locally
        if not (pdir / "Dockerfile").exists() and not prof.get("run_local"):
            continue
        if not (pdir / "Dockerfile").exists() or not docker.available():
            # no Docker: start the app locally from its own environment and check /health instead
            h = localrun.start_and_check(pdir, prof, sup.rd / f"app_{role}.pid",
                                         api_url=api_url if role == "frontend" else None)
            started.append(lambda pid=sup.rd / f"app_{role}.pid": localrun.stop(pid))
            if h.ok and role != "frontend":
                api_url = api_url or h.url
            if role == "frontend":
                _ui_check(sup, pdir, h.url if h.ok else None)
            sup.log.emit("health", phase="integration", part=role, ok=h.ok, url=h.url, image=h.image,
                         reason=(h.reason or "") + (" (checked locally: no Dockerfile or no Docker)" if h.ok else ""),
                         logs=h.logs[-1500:])
            continue
        tag = f"{bp.app_name}-{role}:{sup.run_id[-4:]}"
        ok, out = docker.build(pdir, tag)
        if not ok:
            sup.log.emit("health", phase="integration", part=role, ok=False, image=tag, reason="docker build failed",
                         logs=out[-1500:])
            continue
        h = docker.run_and_check(tag, prof.get("port", 8000), prof.get("health", "/health"), keep=True)
        started.append(lambda tag=tag: docker.stop(tag))
        if h.ok and role != "frontend":
            api_url = api_url or h.url
        sup.log.emit("health", phase="integration", part=role, ok=h.ok, url=h.url, image=tag,
                     reason=h.reason, logs=h.logs[-1500:])
    # Checked, not left running: every part stays up until all are checked (the frontend is checked against the
    # started backend), then all are stopped. The dashboard's "Run app" starts the app again.
    for stop in started:
        stop()

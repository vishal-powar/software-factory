"""Existing-repo mode ("feature" mode): change a codebase we did not generate.

Contest day: "every factory gets the same codebase and problem. Fork the repo, start your factory, hands off."
So the factory must read an unknown repo without help. Everything here is deterministic (no model call):

1. prepare()  clone the repo (URL or local folder) into workspaces/<run>/ on a new branch factory/<run>.
              The original folder is never touched.
2. detect()   find the project parts (a folder with package.json, pyproject.toml, pom.xml, go.mod, ...),
              decide backend/frontend, and write a profile for each: install, lint, build, test, run commands,
              where tests live and an example test. Same keys as stacks/<stack>/profile.yaml.
3. summary()  a short repo summary (tree, parts, commands, README start, contributor rules) for the
              requirements analyst, the planner and the judges (docs/repo.md).

Rules that keep the gate fair on someone else's code (applied after the baseline run in build_loop):
- lint and type checks run only on files the factory changed ({changed});
- a check that already fails before we touch anything is switched off for this run (and logged);
- tests that already fail at the start do not block us; only new failures and regressions do.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

TEST_RE = re.compile(r"(^|/)(tests?|__tests__)/|\.(test|spec)\.[jt]sx?$")
SKIP_DIRS = {"node_modules", ".git", ".venv", "venv", "env", "__pycache__", "dist", "build", "target", ".next",
             "out", "coverage", "vendor", ".idea", ".vscode", "bin", "obj", ".factory", ".pytest_cache",
             ".mypy_cache", ".ruff_cache", ".gradle", ".tox", "site-packages", ".turbo", ".cache"}
NOT_PARTS = {"docs", "doc", "examples", "example", "samples", "scripts", ".github", "e2e"}
MANIFESTS = ["package.json", "pyproject.toml", "requirements.txt", "setup.py", "manage.py", "pom.xml",
             "build.gradle", "build.gradle.kts", "go.mod"]
FRONTEND_DEPS = ("react", "vue", "@angular/core", "svelte", "next", "nuxt", "solid-js", "preact", "vite")
BACKEND_DEPS = ("express", "fastify", "@nestjs/core", "koa", "hapi", "@hapi/hapi")
RULE_FILES = ["AGENTS.md", "CLAUDE.md", "CONTRIBUTING.md", ".cursorrules", "CODING_STANDARDS.md",
              "docs/CONTRIBUTING.md", "STYLEGUIDE.md"]
EXCLUDE = [".venv/", ".factory/", "node_modules/", "__pycache__/", ".aider*", "*.pyc", ".pytest_cache/",
           ".ruff_cache/"]


UI_SKILLS = Path(__file__).resolve().parent.parent / "standards" / "skills" / "ui"


def ui_skills(profile: dict, task_text: str = "", max_patterns: int = 2) -> str:
    """UI cards for a frontend task: quality checklist + its framework + up to 2 patterns its text mentions.
    Small on purpose (standards/skills/ui/README.md): they go with every builder and test-writer call."""
    import yaml
    if not UI_SKILLS.exists():
        return ""
    org = Path(__file__).resolve().parent.parent / "organizers" / "skills" / "frontend.md"
    fw = str(profile.get("framework", "")).lower()
    card = {"react": "react", "next": "react", "@angular/core": "angular", "angular": "angular", "vue": "vue"}
    parts = [(UI_SKILLS / "quality.md").read_text(encoding="utf-8").strip()]
    name = next((v for k, v in card.items() if k in fw), None)
    if name and (UI_SKILLS / f"{name}.md").exists():
        parts.append((UI_SKILLS / f"{name}.md").read_text(encoding="utf-8").strip())
    idx = UI_SKILLS / "patterns" / "index.yaml"
    if idx.exists() and task_text:
        low = task_text.lower()
        scored = []
        for pat, words in (yaml.safe_load(idx.read_text(encoding="utf-8")) or {}).items():
            hits = sum(1 for w in words if w in low)
            if hits and (UI_SKILLS / "patterns" / f"{pat}.md").exists():
                scored.append((-hits, pat))
        for _, pat in sorted(scored)[:max_patterns]:
            parts.append((UI_SKILLS / "patterns" / f"{pat}.md").read_text(encoding="utf-8").strip())
    if org.exists() and org.read_text(encoding="utf-8").strip() and not org.read_text(encoding="utf-8").startswith("<!--"):
        parts.append("Organizers' UI guidelines:\n" + org.read_text(encoding="utf-8").strip())
    return "\n\n".join(parts)


def is_url(source: str) -> bool:
    return bool(re.match(r"^(https?://|git@|ssh://)", source.strip()))


# ------------------------------------------------------------------ 1. workspace
def prepare(source: str, ws: Path, run_id: str, target_branch: str = "") -> dict:
    """Clone `source` into ws on branch factory/<run_id>, or directly on `target_branch` (e.g. main: the contest
    judges the last commit on main) when given. Returns facts for the event log."""
    ws = Path(ws)
    if (ws / ".git").exists():                                   # resumed run: already prepared
        return {"reused": True}
    ws.parent.mkdir(parents=True, exist_ok=True)
    if is_url(source):
        from tools.git import auth_args
        _run(["git", *auth_args(), "clone", "-q", source, str(ws)], ws.parent, 900)
        how = "cloned from URL"
    else:
        src = Path(source).expanduser().resolve()
        if not src.exists():
            raise RuntimeError(f"repo folder not found: {src}")
        if (src / ".git").exists() or ((src / "HEAD").is_file() and (src / "objects").is_dir()):  # also bare
            _run(["git", "clone", "-q", "--no-hardlinks", str(src), str(ws)], ws.parent, 900)
            how = "cloned from local folder"
        else:                                                    # a plain folder: copy and start a repo
            shutil.copytree(src, ws, ignore=shutil.ignore_patterns(*SKIP_DIRS))
            _run(["git", "init", "-q", "-b", "main"], ws)
            _git_commit(ws, "chore: import existing code")
            how = "copied (the folder had no git history)"
    _run(["git", "config", "core.autocrlf", "input"], ws)       # Windows: commit LF, compare without CR noise
    excl = ws / ".git" / "info" / "exclude"                      # keep our files out of THEIR .gitignore
    excl.parent.mkdir(parents=True, exist_ok=True)
    with open(excl, "a", encoding="utf-8") as f:
        f.write("\n# software factory\n" + "\n".join(EXCLUDE) + "\n")
    if target_branch:
        branch = target_branch
        cur = _run(["git", "rev-parse", "--abbrev-ref", "HEAD"], ws).strip()
        if cur != branch:
            _run(["git", "checkout", "-q", "-B", branch], ws)
    else:
        branch = f"factory/{run_id}"
        _run(["git", "checkout", "-q", "-b", branch], ws)
    base = _run(["git", "rev-parse", "--short", "HEAD"], ws).strip()
    return {"how": how, "branch": branch, "base": base}


def _git_commit(ws: Path, msg: str) -> None:
    _run(["git", "add", "-A"], ws)
    _run(["git", "-c", "user.name=Software Factory", "-c", "user.email=factory@users.noreply.github.com",
          "commit", "-q", "--allow-empty", "-m", msg], ws)


def _run(cmd: list[str], cwd: Path, timeout: int = 120) -> str:
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=timeout, check=False)
    if p.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd[:3])} failed: {(p.stderr or p.stdout)[-500:]}")
    return p.stdout


# ------------------------------------------------------------------ 2. detection
def walk(root: Path, max_depth: int = 6):
    """Files under root, skipping dependency/build folders. Yields paths relative to root (posix)."""
    root = Path(root)
    for dirpath, dirnames, filenames in os.walk(root):
        rel = Path(dirpath).relative_to(root)
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith(".")
                             or d in (".github",))
        if len(rel.parts) >= max_depth:
            dirnames[:] = []
        for f in sorted(filenames):
            yield (rel / f).as_posix()


def _manifest_dirs(ws: Path) -> list[str]:
    found: dict[str, list[str]] = {}
    for f in walk(ws, max_depth=3):
        p = Path(f)
        if p.name in MANIFESTS or p.suffix in (".csproj",):
            d = p.parent.as_posix()
            if d != "." and p.parts[0].lower() in NOT_PARTS:
                continue
            found.setdefault(d, []).append(p.name)
    dirs = sorted(found, key=lambda d: (d.count("/"), d))
    keep = []
    for d in dirs:
        eco = _ecosystem(ws / d)
        # a root (or parent) folder of the same ecosystem that only wraps sub-projects is not a part itself
        children = [c for c in dirs if c != d and (d == "." or c.startswith(d + "/")) and _ecosystem(ws / c) == eco]
        if children and not _has_own_code(ws / d, eco):
            continue
        if any(k != "." and d.startswith(k + "/") and _ecosystem(ws / k) == eco for k in keep):
            continue                                             # nested inside a kept part of the same kind
        keep.append(d)
    return keep[:3]


def _has_own_code(d: Path, eco: str) -> bool:
    if eco == "node":
        pkg = _pkg(d)
        return bool(pkg.get("dependencies")) and not pkg.get("workspaces")
    if eco == "python":
        return any((d / x).exists() for x in ("manage.py", "app", "src", "main.py"))
    return True


def _ecosystem(d: Path) -> str:
    if (d / "package.json").exists():
        return "node"
    if any((d / f).exists() for f in ("pyproject.toml", "requirements.txt", "setup.py", "manage.py")):
        return "python"
    if (d / "pom.xml").exists():
        return "maven"
    if (d / "build.gradle").exists() or (d / "build.gradle.kts").exists():
        return "gradle"
    if (d / "go.mod").exists():
        return "go"
    if list(d.glob("*.csproj")):
        return "dotnet"
    return "unknown"


def _pkg(d: Path) -> dict:
    try:
        return json.loads((d / "package.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def _deps(pkg: dict) -> set[str]:
    return set(pkg.get("dependencies") or {}) | set(pkg.get("devDependencies") or {})


def detect(ws: Path) -> list[dict]:
    """Returns [{"role", "dir", "ecosystem", "profile"}] for up to 3 parts."""
    ws = Path(ws)
    parts, used = [], set()
    for d in _manifest_dirs(ws) or ["."]:
        pdir = ws / d
        eco = _ecosystem(pdir)
        prof = {"python": _python, "node": _node, "maven": _maven, "gradle": _gradle, "go": _go,
                "dotnet": _dotnet}.get(eco, _unknown)(pdir)
        role = prof.pop("_role", "backend")
        if role in used:
            role = "worker" if "worker" not in used else "cli"
        used.add(role)
        prof.update(name=f"existing-{eco}", ecosystem=eco, dir=d, existing=True)
        prof.setdefault("port", 8000)
        prof["example_test"] = prof.get("example_test") or _example_test(pdir, prof)
        prof["new_test"] = _new_test_pattern(prof)
        parts.append({"role": role, "dir": d, "ecosystem": eco, "profile": prof})
    return parts


def _first(d: Path, names: list[str]) -> str | None:
    return next((n for n in names if (d / n).exists()), None)


def _python(d: Path) -> dict:
    text = "\n".join((d / f).read_text(encoding="utf-8", errors="replace")
                     for f in ("pyproject.toml", "setup.cfg") if (d / f).exists())
    reqs = [f for f in ("requirements.txt", "requirements-dev.txt", "dev-requirements.txt",
                        "requirements/dev.txt", "requirements/base.txt", "requirements-test.txt") if (d / f).exists()]
    install = "{python} -m pip install -q " + " ".join(f"-r {r}" for r in reqs)
    if not reqs and ((d / "pyproject.toml").exists() or (d / "setup.py").exists()):
        extras = [e for e in ("dev", "test", "tests") if re.search(rf"^\s*{e}\s*=", text, re.M)]
        install += f'-e ".[{",".join(extras)}]"' if extras else "-e ."
    install += " pytest ruff"                                 # our gate needs them, whatever the project uses
    own_ruff = (d / "ruff.toml").exists() or (d / ".ruff.toml").exists() or "[tool.ruff" in text
    select = "" if own_ruff else " --select E9,F63,F7,F82"      # their rules, or only real errors
    test_dir = _first(d, ["tests", "test"]) or "tests"
    django = (d / "manage.py").exists()
    pytest_cfg = (d / "pytest.ini").exists() or "[tool.pytest" in text or (d / "conftest.py").exists() \
        or any((d / t / "conftest.py").exists() for t in ("tests", "test"))
    prof = {"venv": True, "install": install,
            "lint": f"{{python}} -m ruff check{select} {{changed_py}}",
            "check_tests_lint": "{python} -m ruff check --select E9,F63,F7,F82 {files}",
            "check_tests_collect": "{python} -m pytest -q --collect-only {files}",
            "build": '{python} -m compileall -q -x "(\\.venv|node_modules|\\.git)" .',
            "test": "{python} -m pytest -q -p no:cacheprovider --junitxml=.factory/junit.xml",
            "test_one": "{python} -m pytest -q -p no:cacheprovider --junitxml=.factory/junit.xml {files}",
            "test_dir": test_dir, "lang": "python", "test_framework": "pytest", "test_ext": ".py"}
    if django and not pytest_cfg:
        prof.update(test="{python} manage.py test", test_one="{python} manage.py test", results="exit",
                    test_framework="Django test runner (unittest)", check_tests_collect=None)
    run, health, framework = _python_run(d)
    prof.update(run_local=run, health=health, framework=framework, health_any=True)
    if framework == "FastAPI":
        prof["docs"] = "/docs"                                  # FastAPI's built-in API docs page
    if django:
        prof.update(framework="Django", run_local="{python} manage.py runserver 127.0.0.1:{port} --noreload",
                    health="/")
    return prof


def _python_run(d: Path) -> tuple[str | None, str, str]:
    for f in walk(d, max_depth=4):
        if not f.endswith(".py") or "/test" in "/" + f:
            continue
        try:
            src = (d / f).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        m = re.search(r"^(\w+)\s*=\s*(FastAPI|Flask)\(", src, re.M)
        if not m:
            continue
        app_dir, mod = "", f[:-3].replace("/", ".")
        if f.startswith("src/"):
            app_dir, mod = " --app-dir src", mod[4:]
        health = "/health" if re.search(r"""["']/health["']""", src) else ("/docs" if m.group(2) == "FastAPI" else "/")
        if m.group(2) == "FastAPI":
            return (f"{{python}} -m uvicorn {mod}:{m.group(1)}{app_dir} --host 127.0.0.1 --port {{port}}",
                    health, "FastAPI")
        return f"{{python}} -m flask --app {mod}:{m.group(1)} run --port {{port}}", health, "Flask"
    return None, "/", "Python"


def _workspace_root(d: Path) -> Path:
    """The folder holding pnpm-workspace.yaml / a lockfile for d (d itself, or a parent up to the git root)."""
    d = Path(d).resolve()
    for p in [d, *d.parents]:
        if any((p / f).exists() for f in ("pnpm-workspace.yaml", "pnpm-lock.yaml", "yarn.lock", "package-lock.json")):
            return p
        if (p / ".git").exists():
            break
    return d


def _node(d: Path) -> dict:
    pkg = _pkg(d)
    deps, scripts = _deps(pkg), pkg.get("scripts") or {}
    root = _workspace_root(d)                # pnpm/yarn workspaces keep the lockfile at the repo root
    pm = "pnpm" if (root / "pnpm-lock.yaml").exists() or (root / "pnpm-workspace.yaml").exists() \
        else "yarn" if (root / "yarn.lock").exists() else "npm"
    # pnpm / yarn may not be installed on this machine: npx fetches them (no global install needed)
    pnpm = "pnpm" if shutil.which("pnpm") else "npx -y pnpm"
    yarn = "yarn" if shutil.which("yarn") else "npx -y yarn"
    install = {"pnpm": f"{pnpm} install --frozen-lockfile=false", "yarn": f"{yarn} install --non-interactive",
               "npm": "npm ci --no-audit --no-fund || npm install --no-audit --no-fund"
               if (d / "package-lock.json").exists() else "npm install --no-audit --no-fund"}[pm]
    # npm ci fails when package.json and the lockfile disagree: fall back to npm install instead of losing the part
    run_script = {"pnpm": f"{pnpm} run", "yarn": f"{yarn} run"}.get(pm, "npm run")
    frontend = any(x in deps for x in FRONTEND_DEPS) and not any(x in deps for x in BACKEND_DEPS)
    ts = (d / "tsconfig.json").exists()
    prof: dict = {"_role": "frontend" if frontend else "backend", "lang": "TypeScript" if ts else "JavaScript",
                  "test_ext": ".test.ts" if ts else ".test.js", "health": "/", "health_any": True,
                  "framework": next((x for x in ("next", "@nestjs/core", "express", "fastify", "react", "vue",
                                                 "@angular/core", "svelte", "koa") if x in deps), "Node.js")}
    angular = "@angular/core" in deps
    if angular:
        # the Angular CLI runs the tests (Karma in a headless Chrome, or Vitest via the unit-test builder in
        # Angular 21+); never watch mode, or the gate would hang. No per-test report: whole-suite results.
        browsers = " --browsers=ChromeHeadless" if any(x.startswith("karma") for x in deps) else ""
        prof.update(test=f"npx ng test --watch=false{browsers}",
                    test_one=f"npx ng test --watch=false{browsers} {{include_files}}", results="exit",
                    test_framework="Angular CLI (ng test" + (", Karma)" if browsers else ")"),
                    framework="Angular", run_local="npx ng serve --port {port} --host 127.0.0.1",
                    start_seconds=150, port=4200, _role="frontend")
        if not browsers and "vitest" in deps:
            # Angular 21+ runs Vitest through `ng test`, which writes a JUnit report (file::test ids), so the gate
            # gets per-test results like any Vitest project (checked 12 Dec on Angular 22)
            rep = " --reporters=default --reporters=junit --output-file=.factory/junit.xml"
            prof.update(test=f"npx ng test --watch=false{rep}",
                        test_one=f"npx ng test --watch=false {{include_files}}{rep}", results="junit",
                        test_framework="Angular CLI (ng test, Vitest)")
    elif "vitest" in deps:
        prof.update(test="npx vitest run --reporter=default --reporter=junit --outputFile.junit=.factory/junit.xml",
                    test_one="npx vitest run --reporter=default --reporter=junit "
                             "--outputFile.junit=.factory/junit.xml {files}", test_framework="vitest")
    elif "jest" in deps or "jest" in scripts.get("test", ""):
        # brackets matter: Windows' cmd reads "a || b && c" as "a || (b && c)", so after a successful npm ci the
        # report plugin was never installed and the tests looked broken (rehearsal 11 Dec, backend switched off)
        reporter = "jest-junit"
        if pm == "npm":
            install = f"({install}) && npm install --no-save --no-audit --no-fund jest-junit"
        else:
            # never npm-install into a pnpm/yarn project (it rewrites their node_modules): the report plugin goes to
            # the factory's own tools folder and Jest loads it by path
            tools = (Path(__file__).resolve().parent.parent / ".tools").as_posix()
            install = f'({install}) && npm install --prefix "{tools}" --no-save --no-audit --no-fund jest-junit'
            reporter = f'"{tools}/node_modules/jest-junit"'
        env = {"JEST_JUNIT_OUTPUT_DIR": ".factory", "JEST_JUNIT_OUTPUT_NAME": "junit.xml",
               "JEST_JUNIT_CLASSNAME": "{filepath}", "JEST_JUNIT_TITLE": "{title}"}
        # keep what the project's own test script passes to Jest: a config file, and ESM support
        script = scripts.get("test", "")
        cfg = re.search(r"(?:--config[= ]|-c )(\S+)", script)
        extra = f" --config {cfg.group(1)}" if cfg else ""
        if "--experimental-vm-modules" in script or (pkg.get("type") == "module" and not ts):
            env["NODE_OPTIONS"] = "--experimental-vm-modules"
        prof.update(test=f"npx jest --ci{extra} --reporters=default --reporters={reporter}",
                    test_one=f"npx jest --ci{extra} {{files}} --reporters=default --reporters={reporter}",
                    # files first: --reporters takes several values and would swallow them
                    env=env, test_framework="jest")
    elif scripts.get("test") and "no test specified" not in scripts["test"]:
        prof.update(test=f"{run_script} test", test_one=f"{run_script} test", results="exit",
                    test_framework=f"`{scripts['test']}`")
    if "eslint" in deps:
        prof["lint"] = "npx eslint {changed_js}"
    if angular:
        prof["build"] = "npx ng build"
    elif scripts.get("build"):
        prof["build"] = f"{run_script} build"
    elif ts:
        prof["build"] = "npx tsc --noEmit"
    # CI order: install -> typecheck -> test -> build. A separate "typecheck" script runs before the build (a
    # type error fails the gate like a build error); brackets keep Windows' cmd from regrouping the &&.
    tc = next((n for n in ("typecheck", "type-check", "check-types", "tsc") if scripts.get(n)), None)
    if tc and not angular:
        prof["typecheck"] = f"{run_script} {tc}"
        prof["build"] = f"({run_script} {tc}) && ({prof['build']})" if prof.get("build") else f"{run_script} {tc}"
    if angular:
        pass                                                  # set above
    elif prof["framework"] == "next":
        prof["run_local"] = "npx next dev -p {port}"
    elif "vite" in deps and frontend:
        prof["run_local"] = "npx vite --port {port} --strictPort --host 127.0.0.1"
    elif scripts.get("start"):
        prof["run_local"] = f"{run_script} start"
    elif scripts.get("dev"):
        prof["run_local"] = f"{run_script} dev"
    if not frontend and not angular:
        for f in walk(d, max_depth=4):                   # a /health route makes the "backend ✓" link meaningful
            if f.endswith((".js", ".ts", ".mjs", ".cjs")) and not TEST_RE.search(f):
                try:
                    if re.search(r"""['"`]/health['"`]""", (d / f).read_text(encoding="utf-8", errors="replace")):
                        prof["health"] = "/health"
                        break
                except OSError:
                    pass
    # what tests may import: a test that imports a missing library cannot even load (rehearsal 11 Dec:
    # @testing-library/user-event was not installed; 3 attempts wasted on code that was fine)
    prof["test_libs"] = sorted(x for x in _deps(pkg) if re.search(
        r"jest|vitest|mocha|chai|jasmine|karma|supertest|testing-library|msw|nock|sinon|playwright|cypress|jsdom|"
        r"happy-dom|enzyme", x))
    prof["install"] = install
    prof.setdefault("port", 5173 if "vite" in deps else 3000)
    return prof


def _wrapper(d: Path, name: str, fallback: str) -> str:
    if os.name == "nt" and (d / f"{name}.cmd").exists():
        return f"{name}.cmd"
    if os.name == "nt" and (d / f"{name}.bat").exists():
        return f"{name}.bat"
    return f"./{name}" if (d / name).exists() else fallback


def _maven(d: Path) -> dict:
    mvn = _wrapper(d, "mvnw", "mvn")
    pom = (d / "pom.xml").read_text(encoding="utf-8", errors="replace")
    prof = {"lang": "Java", "install": f"{mvn} -q -B -DskipTests compile", "build": f"{mvn} -q -B -DskipTests package",
            "test": f"{mvn} -q -B test", "test_one": f"{mvn} -q -B test", "junit": "target/surefire-reports/*.xml",
            "check_tests_collect": f"{mvn} -q -B test-compile", "test_framework": "JUnit (Maven)",
            "test_ext": ".java", "held_back": False, "health": "/", "health_any": True, "port": 8080,
            "start_seconds": 150}
    if "spring-boot" in pom:
        prof.update(framework="Spring Boot",
                    run_local=f"{mvn} -q spring-boot:run -Dspring-boot.run.arguments=--server.port={{port}}")
    return prof


def _gradle(d: Path) -> dict:
    gw = _wrapper(d, "gradlew", "gradle")
    return {"lang": "Java/Kotlin", "install": f"{gw} -q compileJava", "build": f"{gw} -q assemble",
            "test": f"{gw} -q test", "test_one": f"{gw} -q test", "junit": "build/test-results/test/*.xml",
            "check_tests_collect": f"{gw} -q compileTestJava", "test_framework": "JUnit (Gradle)",
            "test_ext": ".java", "held_back": False, "health": "/", "health_any": True, "port": 8080,
            "start_seconds": 150, "run_local": f"{gw} -q bootRun --args=--server.port={{port}}"}


def _go(d: Path) -> dict:
    return {"lang": "Go", "install": "go mod download", "build": "go build ./...", "lint": "go vet ./...",
            "test": "go test ./...", "test_one": "go test ./...", "results": "exit", "test_framework": "go test",
            "test_ext": "_test.go", "held_back": False, "run_local": "go run .", "health": "/", "health_any": True,
            "port": 8080}


def _dotnet(d: Path) -> dict:
    return {"lang": "C#", "install": "dotnet restore", "build": "dotnet build --no-restore -v q",
            "test": "dotnet test", "test_one": "dotnet test", "results": "exit", "test_framework": "dotnet test",
            "test_ext": ".cs", "held_back": False, "run_local": "dotnet run --urls http://127.0.0.1:{port}",
            "health": "/", "health_any": True, "port": 5000}


def _unknown(d: Path) -> dict:
    mk = (d / "Makefile").read_text(encoding="utf-8", errors="replace") if (d / "Makefile").exists() else ""
    prof = {"lang": "unknown", "results": "exit", "health": "/", "health_any": True}
    if re.search(r"^test:", mk, re.M):
        prof.update(test="make test", test_one="make test", test_framework="make test")
    if re.search(r"^build:", mk, re.M):
        prof["build"] = "make build"
    return prof


def _example_test(d: Path, prof: dict) -> str | None:
    """A real test from the project, small but not trivial: the test writer copies its style."""
    pats = {"python": r"(^|/)(test_[^/]*|[^/]*_test)\.py$", "Java": r"Test[^/]*\.java$|[^/]*Test\.java$",
            "Go": r"_test\.go$", "C#": r"Tests?\.cs$"}
    pat = pats.get(prof.get("lang", ""), r"\.(test|spec)\.[jt]sx?$" if prof.get("lang") in
                   ("TypeScript", "JavaScript") else r"$^")
    best = None
    for f in walk(d, max_depth=6):
        if re.search(pat, f) and "_heldback" not in f:
            size = (d / f).stat().st_size
            score = abs(size - 1500)                             # ~1.5 KB: a real test, cheap in tokens
            if best is None or score < best[0]:
                best = (score, f)
    return best[1] if best else None


def _new_test_pattern(prof: dict) -> str | None:
    """Where the factory writes new tests: next to the project's own tests, named after the task."""
    if not prof.get("test"):
        return None
    ex, ext = prof.get("example_test"), prof.get("test_ext", ".py")
    folder = Path(ex).parent.as_posix() if ex else prof.get("test_dir", "tests")
    folder = "" if folder == "." else folder + "/"
    if ext == ".py":
        return f"{folder}test_task_{{id}}{{n}}.py"
    if ext == ".java":
        return f"{folder}Task{{id}}{{n}}Test.java"
    if ext == "_test.go":
        return f"{folder}task_{{id}}{{n}}_test.go"
    m = re.search(r"(\.(test|spec)\.[cm]?[jt]sx?)$", ex or "")
    if m:
        ext = m.group(1)                                     # same kind of file as the project's own tests
    return f"{folder}task_{{id}}{{n}}{ext}"


# ------------------------------------------------------------------ 3. summary + conventions
ASSETS = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".webp", ".woff", ".woff2", ".ttf", ".eot", ".map",
          ".lock", ".min.js", ".min.css", ".pdf", ".zip", ".mp4", ".mp3")


def tree(d: Path, limit: int = 120) -> str:
    files = [f for f in walk(d, max_depth=5) if not f.lower().endswith(ASSETS) and not f.endswith("-lock.json")]
    shown = files[:limit]
    more = f"\n... and {len(files) - limit} more files" if len(files) > limit else ""
    return "\n".join(shown) + more


def rules_text(ws: Path, limit: int = 1500) -> str:
    """The project's own contributor rules (AGENTS.md, CONTRIBUTING.md, ...), if it has any."""
    for name in RULE_FILES:
        p = Path(ws) / name
        if p.exists():
            return f"From {name}:\n" + p.read_text(encoding="utf-8", errors="replace")[:limit]
    return ""


def readme(ws: Path, limit: int = 1200) -> str:
    p = next((Path(ws) / n for n in ("README.md", "README.rst", "README.txt", "README") if (Path(ws) / n).exists()),
             None)
    return p.read_text(encoding="utf-8", errors="replace")[:limit] if p else ""


def summary(ws: Path, parts: list[dict], facts: dict) -> str:
    lines = ["# Existing codebase", "",
             f"- Branch: `{facts.get('branch', '?')}` from `{facts.get('base', '?')}` ({facts.get('how', 'reused')})",
             "", "## Parts", ""]
    for p in parts:
        pr = p["profile"]
        lines += [f"### {p['role']}: `{p['dir']}` ({pr.get('lang')}, {pr.get('framework', '-')})", "",
                  "| Step | Command |", "| --- | --- |"]
        for k in ("install", "lint", "build", "test", "run_local"):
            if pr.get(k):
                lines.append(f"| {k} | `{pr[k]}` |")
        lines += ["", f"Tests: {pr.get('test_framework', 'none found')}; example `{pr.get('example_test')}`; "
                      f"new tests go to `{pr.get('new_test')}`", ""]
    r = rules_text(ws)
    if r:
        lines += ["## Project rules", "", r, ""]
    rd = readme(ws)
    if rd:
        lines += ["## README (start)", "", rd, ""]
    lines += ["## Files", "", "```", tree(ws), "```"]
    return "\n".join(lines)


def context_for_agents(ws: Path, parts: list[dict]) -> str:
    """Short context for the requirements analyst and the planner (kept small: tokens are time)."""
    out = ["This is an EXISTING codebase. Plan changes to it; do not rebuild what exists.",
           "Existing behaviour and existing tests must keep working."]
    for p in parts:
        pr = p["profile"]
        out.append(f"Part '{p['role']}' in folder '{p['dir']}': {pr.get('lang')} / {pr.get('framework', '-')}; "
                   f"tests: {pr.get('test_framework', 'none')}. Task file paths are relative to this folder.")
    rd = readme(ws, 600)
    if rd:
        out += ["README (start):", rd]
    out += ["Files:", tree(ws, 150)]           # code files only (no images/fonts/lockfiles)
    return "\n".join(out)


def conventions(ws: Path, part: dict, task_text: str = "") -> str:
    """The builder's and test writer's rules card for an existing project (under ~1.2K characters + rules)."""
    pr = part["profile"]
    lines = [f"- Existing {pr.get('lang')} project ({pr.get('framework', '-')}) in folder '{part['dir']}'. "
             "Follow the patterns, naming and folder layout already used; extend existing modules instead of "
             "adding parallel versions. Read related files before editing.",
             "- Keep every existing feature and test working. Do not reformat code you do not change.",
             "- Do not add or upgrade dependencies unless the task cannot be done without them; never edit lockfiles.",
             f"- Tests: {pr.get('test_framework', 'none')}. Copy the example test's imports, fixtures and style."]
    if pr.get("new_test"):
        lines.append(f"- New test files are created by the factory at {pr['new_test']} (file name decided for you).")
    if pr.get("test_libs"):
        lines.append("- Test libraries installed in this project (import ONLY these, add none): "
                     + ", ".join(pr["test_libs"]) + ".")
        if not any("jest-dom" in x for x in pr["test_libs"]) and pr.get("lang") != "Python":
            lines.append("- @testing-library/jest-dom is NOT installed: do not use toBeInTheDocument, toBeChecked, "
                         "toHaveTextContent, toBeDisabled or other jest-dom matchers; use plain assertions "
                         "(toBeTruthy, toBeNull, expect(el.checked).toBe(true), expect(el.textContent).toContain(x)).")
    if pr.get("lang") == "Java":
        lines.append("- In Java test files the public class name must match the file name exactly.")
    if pr.get("framework") == "Angular":
        lines.append("- Angular: follow the existing module/standalone style, put logic in services, use the "
                     "existing routing; new tests are *.spec.ts using TestBed like the example.")
    if pr.get("base_styles"):
        from core.ui_polish import CARD
        lines.append(CARD)
    if part.get("role") == "frontend":
        from core import ui_libs
        style = ui_libs.style_card(ws / part["dir"], str(pr.get("framework", "")))
        if style:
            lines += ["", style]
        ui = ui_skills(pr, task_text)
        if ui:
            lines += ["", ui]
    mig = migration_rule(ws / part["dir"])
    if mig:
        lines.append(mig)
    r = rules_text(ws, 1000)
    if r:
        lines += ["", "Project rules:", r]
    return "\n".join(lines)


def migration_rule(pdir: Path) -> str:
    """Projects whose tables come from numbered .sql migrations: a schema change needs a NEW migration file (run 1a6e,
    12 Dec: a column added only to the ORM schema made every test's database setup fail)."""
    sql = [f for f in walk(pdir) if f.endswith(".sql") and "/migrations/" in "/" + f]
    if not sql:
        return ""
    folder = sql[0].rsplit("/", 1)[0]
    last = sorted(f.rsplit("/", 1)[1] for f in sql if f.rsplit("/", 1)[0] == folder)[-1]
    m = re.match(r"\d+", last)
    nxt = f"{int(m.group()) + 1:0{len(m.group())}d}_<what>.sql" if m else "a new .sql file named like the others"
    return (f"- Database: the tables come from the migration files in '{folder}' (last: {last}). A schema change (new "
            f"column or table) needs a NEW migration file there ({nxt}) as well as the schema/model change; never "
            "edit an existing migration.")



# --- reference files for the builder (rehearsal 12 Dec, run e96e) -----------------------------------------------
# The builder only sees the task's files. A new app/routes/loans.py was written with FastAPI's HTTPException
# (errors nested under "detail") because the project's own AppError (top-level {code, message}) was in a file it never
# saw: 6 tests failed on every try. Now it may READ (not edit) the files that show the project's patterns.
_PY_IMPORT = re.compile(r"^\s*(?:from\s+([\w.]+)\s+import\s+([\w, ]+)|import\s+([\w.]+))", re.M)
_JS_IMPORT = re.compile(r"""(?:require\(\s*|from\s+)['"](\.{1,2}/[^'"]+)['"]""")
_JS_ALIAS = re.compile(r"""from\s+['"]([@~]/)([^'"]+)['"]""")


def _py_module_file(pdir: Path, mod: str) -> str | None:
    base = mod.replace(".", "/")
    for cand in (base + ".py", base + "/__init__.py"):
        if (pdir / cand).is_file():
            return cand
    return None


def _imports_of(pdir: Path, rel: str) -> list[str]:
    try:
        text = (pdir / rel).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out: list[str] = []
    if rel.endswith(".py"):
        for m in _PY_IMPORT.finditer(text):
            if m.group(1):
                f = _py_module_file(pdir, m.group(1))
                if f and f.endswith("__init__.py"):          # from app.routes import books -> app/routes/books.py
                    f = next((g for n in m.group(2).split(",") if (g := _py_module_file(pdir, m.group(1) + "."
                                                                                           + n.strip()))), f)
                if f:
                    out.append(f)
            elif m.group(3) and (f := _py_module_file(pdir, m.group(3))):
                out.append(f)
    elif re.search(r"\.[cm]?[jt]sx?$", rel):
        out = js_imports(pdir, rel)
    return out


def _js_file(pdir: Path, target: str) -> str | None:
    """The file an import path names: "src/pages/../api/client" -> src/api/client.ts."""
    parts: list[str] = []
    for seg in target.split("/"):
        parts = parts[:-1] if seg == ".." else parts + ([seg] if seg not in (".", "") else [])
    t = "/".join(parts)
    # TypeScript ESM imports name the compiled file: "./routes/activity.js" is src/routes/activity.ts
    ts = re.sub(r"\.(m?)js(x?)$", r".\1ts\2", t) if re.search(r"\.m?jsx?$", t) else ""
    return next((c for c in (t, t + ".js", t + ".ts", t + ".jsx", t + ".tsx", t + "/index.js", t + "/index.ts",
                             *([ts] if ts else [])) if (pdir / c).is_file()), None)


def _text(pdir: Path, rel: str) -> str:
    try:
        return (pdir / rel).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def js_imports(pdir: Path, rel: str, alias: tuple[str, str] | None = None) -> list[str]:
    """The project's own files a JS/TS file (or a .vue/.svelte one) imports; alias: js_alias()."""
    text = _text(pdir, rel)
    targets = [(Path(rel).parent / t).as_posix() for t in _JS_IMPORT.findall(text)]
    if alias:
        targets += [alias[1] + t for prefix, t in _JS_ALIAS.findall(text) if prefix == alias[0]]
    return [f for t in targets if (f := _js_file(pdir, t))]


def js_alias(pdir: Path, files: list[str]) -> tuple[str, str] | None:
    """("@/", "src/") when one of these files imports a project file as "@/api/client" for src/api/client.ts.
    shortcut: the usual @/ and ~/ only; read "paths" in tsconfig.json when a project names its alias differently."""
    return next(((prefix, base) for f in files for prefix, t in _JS_ALIAS.findall(_text(pdir, f))
                 for base in ("src/", "") if _js_file(pdir, base + t)), None)


_JS_SKIP = re.compile(r"//[^\n]*|/\*.*?\*/|'(?:[^'\\\n]|\\.)*'|\"(?:[^\"\\\n]|\\.)*\"|`(?:[^`\\]|\\.)*`", re.S)
_JS_EXPORT = re.compile(r"^export\s+(default\b\s*)?(?:(?:async|abstract)\s+)*(?:(function\*?|class|const|let|enum)\s+"
                        r"([\w$]+)|(?:const\s*)?\{([^}]*)\})?", re.M)
_JS_CALL = re.compile(r"\s*([:=]\s*(?:async\s*)?)?(<[^(]*>)?\(")          # after a name: (..), <T>(..), = (..), : (..)
_JS_MEMBER = re.compile(r"\s*(?:(?:public|static|async|override|readonly)\s+)*(?!(?:private|protected|constructor)\b)"
                        r"([A-Za-z_$][\w$]*)(?=\s*[?!]?\s*(?:[(<:,=]|$))", re.M)


def _js_close(code: str, i: int) -> int:
    """The position just after the bracket that closes the one at i."""
    depth = 0
    for k in range(i, len(code)):
        depth += (code[k] in "([{") - (code[k] in ")]}")
        if not depth:
            return k + 1
    return len(code)


def _js_params(text: str, code: str, i: int) -> str | None:
    """"<T>(path: string): Promise<T>" when the name that ends at i is a function, an arrow or a method, else None."""
    m = _JS_CALL.match(code, i)
    if not m:
        return None
    end = _js_close(code, m.end() - 1)
    after = re.compile(r"(\s*:[^\n]*?)?\s*" + ("=>" if m[1] else r"[{;\n]")).match(code, end)
    if m[1] and not after:                          # a value in brackets: (1 + 2) * 3
        return None
    returns = text[end:after.end(1)] if after and after[1] else ""
    return (m[2] or "") + text[m.end() - 1:end] + (returns if returns.count("<") == returns.count(">") else "")


def _js_members(text: str, code: str, i: int, ends: str) -> list[str]:
    """The public members of the object, enum or class body that opens at i; `ends`: what comes before a member."""
    out, depth, start, k, last = [], 0, True, i + 1, _js_close(code, i) - 1
    while k < last:
        if start and not depth and (m := _JS_MEMBER.match(code, k, last)):
            out.append(m[1] + (_js_params(text, code, m.end()) or ""))
            k, start = m.end(), False
            continue
        depth += (code[k] in "([{") - (code[k] in ")]}")
        start = not depth and (code[k] in ends or start and code[k].isspace())
        k += 1
    return out


def exports(pdir: Path, rel: str, width: int = 240) -> list[str]:
    """What a JS/TS module gives to others, with parameters: "api<T>(path: string): Promise<T>", "store { get(), size }",
    "default App()". Types are left out: core/test_context.py: data_model lists them.
    shortcut: a .vue or .svelte component is only "default", without its props; read defineProps when one runs."""
    if rel.endswith((".vue", ".svelte")):
        return ["default"]
    raw, out = _text(pdir, rel), []
    text = _JS_SKIP.sub(lambda m: " " * len(m[0]) if m[0][0] == "/" else m[0], raw)      # comments blanked
    code = _JS_SKIP.sub(lambda m: " " * len(m[0]), raw)                                   # strings too: same positions
    for m in _JS_EXPORT.finditer(code):
        default, kind, name, names = m.groups()
        if names is not None and not default:       # export { a, b as c }; export const { a, b } = ...
            out += [n.split()[-1] for n in names.split(",") if n.strip() and n.split()[0] != "type"]
            continue
        if not name:
            out += ["default"] if default else []
            continue
        at, body = m.end(), []
        if kind == "class":
            opens = code.find("{", at)
            name = f"class {name}{text[at:opens]}".rstrip()
            body = _js_members(text, code, opens, ";}\n") if opens > 0 else []
        elif (params := _js_params(text, code, at)) is not None:
            name += params
        elif typed := re.compile(r"\s*:\s*([^=\n]+?)\s*=").match(text, at):
            name += ": " + typed[1]
        elif opens := re.compile(r"\s*=?\s*\{").match(code, at):
            body = _js_members(text, code, opens.end() - 1, ",")
        sig = " ".join((name + (" { " + ", ".join(body) + " }" if body else "")).split())
        out.append(("default " if default else "") + (sig if len(sig) <= width else sig[:width] + "..."))
    return out


DECL_RX = re.compile(r"^(export\s+)?(default\s+)?(async\s+)?(const|let|function|class|interface|type|enum|def|"
                     r"async def)\b|^\s*(app|router|fastify|server)\.(get|post|put|patch|delete|register|route)\b"
                     r"|^@(app|router)\.")


# A field and its type. In an object: id: serial("id"), name: z.string(). In a TypeScript interface, type or class:
# id: number. In a Python class: id: int, id: Mapped[int], id = Column(Integer), name = models.CharField(...)
_FIELD = re.compile(r"\s+(\w+)\s*(?::\s*(?:z\.)?(\w+)\s*\(|[:(])")
_TS_FIELD = re.compile(r"\s+(?:(?:readonly|public|private|protected)\s+)*(\w+)\??\s*:\s*([^;={]*)")
_PY_FIELD = re.compile(r"(?: {4}|\t)(\w+)\s*(?::\s*([^=#]+)|=\s*(?:\w+\.)*(?:Column\(\s*(?:[\"']\w+[\"']\s*,\s*)?"
                       r"(?:\w+\.)*)?(\w+)\s*[(,)])")


def _field(line: str, head: str, py: bool) -> str:
    """ "id serial" when the line declares a field of `head` with its type, "id" without one, "" when it is no field."""
    if py:
        m = _PY_FIELD.match(line) if head.startswith("class ") else None
    else:
        m = (head.startswith(("interface ", "type ", "class ")) and _TS_FIELD.match(line)) or _FIELD.match(line)
    if not m:
        return ""
    kind = next((g for g in m.groups()[1:] if g), "").strip().rstrip(",")
    kind = re.sub(r"^Mapped\[(.*)\]$", r"\1", kind)
    return f"{m.group(1)} {kind[:40]}".strip()


def outline(pdir: Path, rel: str, max_chars: int = 6000) -> str:
    """A big file in a few lines: its declarations, with the keys of each object it declares on one line
    ("users: id, email, name, role, ..."), routes it registers, functions it exports. For a file the model asked for
    that no request can hold whole (rerun 48ae, 14 Dec: schema.ts 15 KB, voyages.ts 10 KB)."""
    try:
        lines = (pdir / rel).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    out, keys, head, depth, py = [], [], None, 0, rel.endswith(".py")
    route = re.compile(r"\b(app|router|fastify|server)\.(get|post|put|patch|delete)\(\s*[\"'`]([^\"'`]+)")
    for line in lines:
        if (m := route.search(line)):                     # a route at any depth: METHOD /path
            out.append(f"  {m.group(2).upper()} {m.group(3)}")
        elif depth == 0 and DECL_RX.search(line):
            if head and keys:
                out[-1] += " { " + ", ".join(keys) + " }"
            head, keys = line.strip().rstrip("{(").strip(), []
            head = re.sub(r"^export\s+", "", head)
            out.append(head if len(head) <= 70 else head[:67] + "...")
        elif head and (depth == 1 or py) and (f := _field(line, head, py)):
            keys.append(f)              # with its type, not only its name (rerun ebdf)
        depth = max(0, depth + line.count("{") - line.count("}"))
    if head and keys:
        out[-1] += " { " + ", ".join(keys) + " }"
    text = "\n".join(out)
    return text[:max_chars] + ("\n..." if len(text) > max_chars else "")


def registration_files(pdir: Path, task_files: list[str], limit: int = 2, max_bytes: int = 12000) -> list[str]:
    """Existing files a task must EDIT besides the new files it lists: where the new file's siblings are wired in.
    A new src/routes/autoPlan.ts is useless until the file that registers src/routes/activity.ts registers it too
    (rerun 041f, 14 Dec: the task listed only new files, Aider asked for app.ts and the schema mid-call and the
    request grew past the model's limit). Found by code: the files that import a sibling of the new file."""
    own, out = set(task_files), []
    new = [f for f in task_files if not (pdir / f).exists() and (pdir / f).parent.is_dir() and Path(f).suffix]
    if not new:
        return []
    sources = [r for r in walk(pdir) if re.search(r"\.(py|[cm]?[jt]sx?)$", r)
               and not re.search(r"(^|/)(tests?|__tests__|spec)/|\.(test|spec)\.", r)]
    imports = {r: set(_imports_of(pdir, r)) for r in sources}
    for f in new:
        sibs = {x.relative_to(pdir).as_posix() for x in (pdir / f).parent.iterdir()
                if x.is_file() and x.suffix == Path(f).suffix and x.name not in ("index.ts", "index.js", "__init__.py")}
        need = len(sibs) if len(sibs) <= 2 else len(sibs) // 2 + 1        # more than half the folder
        # a registry imports most of the folder (app.ts imports every route module), and is one of very few that
        # do; a helper folder such as lib/ is imported half-way by every route: nothing there to register
        hubs = [r for r in sources if r not in sibs and len(sibs & imports[r]) >= need]
        if not hubs or len(hubs) > 2:
            continue
        for r in hubs:
            if r not in own and r not in out and len(out) < limit and (pdir / r).stat().st_size <= max_bytes:
                out.append(r)
    return out


def reference_files(pdir: Path, task_files: list[str], limit: int = 4, max_bytes: int = 6000,
                    total_bytes: int = 8000) -> list[str]:
    """Read-only files that show the project's own patterns to the builder: for a NEW file, one existing sibling of
    the same kind (app/routes/books.py for app/routes/loans.py); then the local modules the task's existing files
    import (one level: error helpers, models, store). Small files only, never tests, never the task's own files."""
    own = set(task_files)
    picked: list[str] = []

    def add(f: str) -> None:
        # total capped: Groq's free tier counts the whole request against 8K tokens a minute, and a request larger
        # than that is refused outright ("Request too large"), costing a model fallback each time
        size = sum((pdir / x).stat().st_size for x in picked)
        if (f not in own and f not in picked and len(picked) < limit and not re.search(
                r"(^|/)(tests?|__tests__|spec)/|\.(test|spec)\.|(^|/)test_[^/]*$|conftest\.py$", f)
                and (pdir / f).is_file() and (pdir / f).stat().st_size <= max_bytes
                and size + (pdir / f).stat().st_size <= total_bytes):
            picked.append(f)
    for f in task_files:                                  # new files first: their sibling is the best example
        p = pdir / f
        if not p.exists() and p.parent.is_dir() and p.suffix:
            sib = sorted(x for x in p.parent.iterdir() if x.is_file() and x.suffix == p.suffix
                         and x.name not in ("__init__.py", "index.js", "index.ts") and not x.name.startswith("test"))
            if sib:
                add(sib[0].relative_to(pdir).as_posix())
    for f in task_files:
        if (pdir / f).is_file():
            for g in _imports_of(pdir, f):
                add(g)
    for f in list(picked):                                # the sibling's own imports (e.g. app/errors.py)
        for g in _imports_of(pdir, f):
            add(g)
    return picked

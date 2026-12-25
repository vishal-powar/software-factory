"""What the test writer, the test doctor and the builder must know about an existing app before they write for it.

Final run fc61 (12 Dec): the test writer never saw the project's test helpers, never saw the existing voyage tests
(chosen by file NAME, and "operations.test.ts" does not match "voyages"), saw voyages.ts cut off at 5,000 characters
before its POST route, and had no idea of the seed data. It invented setup calls that returned 404, and the test
doctor then "corrected" one to a route that does not exist. Everything here is read from the files: no model call.

- route_index(pdir)            every route the code defines ("POST /voyages  (src/routes/voyages.ts)") + prefixes
- tests_by_content(pdir, ...)  the project's tests that talk about the same things as the task
- seed_summary(pdir)           the start of the seed data file
- data_model(pdir, text)       the tables and data types the code declares, with field types
- signatures(pdir, files, ..)  what the project's modules these files import export, with parameters (JS/TS)
- task_tests(pdir, files)      the task's own tests, without comments and blank lines
- fit_code(text, room)         a long file as its head plus an outline of the rest, never a blind cut
"""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

SOURCE_EXT = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".py", ".java", ".kt", ".go", ".cs")
TESTISH = re.compile(r"(^|/)(tests?|__tests__|spec|specs)/|(^|/)test_[^/]*$|_test\.[a-z]+$|\.(test|spec)\.[jt]sx?$",
                     re.I)
ROUTE_RX = [
    # Express / Fastify / Koa / Hono: app.get("/x", ...), router.post('/x'), fastify.route? (method in the call)
    re.compile(r"\b(?:app|router|fastify|server|api|r|routes|instance)\.(get|post|put|patch|delete)\(\s*['\"`]([^'\"`]+)"),
    # FastAPI / Flask / APIRouter decorators
    re.compile(r"@\w+\.(get|post|put|patch|delete|route)\(\s*['\"]([^'\"]+)"),
    # Spring
    re.compile(r"@(Get|Post|Put|Patch|Delete|Request)Mapping\(\s*(?:value\s*=\s*|path\s*=\s*)?['\"]([^'\"]+)"),
]
PREFIX_RX = re.compile(r"""(?:prefix\s*[:=]\s*|app\.use\(\s*|include_router\([^)]*prefix\s*=\s*)['"`](/[^'"`]*)['"`]""")
OUTLINE_RX = re.compile(r"^\s*(export\s|async\s+function|function\s|def\s|async\s+def\s|class\s|public\s|"
                        r"(?:app|router|fastify|server)\.\w+\(|@\w+)")
GENERIC = {"index", "main", "app", "server", "routes", "route", "utils", "util", "types", "lib", "src", "api"}


def _sources(pdir: Path, max_files: int = 600) -> list[str]:
    from core.repo import walk
    out = []
    for rel in walk(pdir, max_depth=7):
        if rel.endswith(SOURCE_EXT) and not TESTISH.search(rel) and "node_modules" not in rel and "/dist/" not in rel:
            out.append(rel)
            if len(out) >= max_files:
                break
    return out


def _read(p: Path, limit: int = 200_000) -> str:
    try:
        return p.read_text(encoding="utf-8", errors="replace")[:limit]
    except OSError:
        return ""


def routes(pdir: Path) -> tuple[dict[str, list[str]], set[str]]:
    """({file: ["METHOD /path", ...]}, {mount prefixes}) read from the source files."""
    pdir = Path(pdir)
    by_file: dict[str, list[str]] = {}
    prefixes = set()
    for rel in _sources(pdir):
        text = _read(pdir / rel)
        for rx in ROUTE_RX:
            for m in rx.finditer(text):
                method = m.group(1).upper().replace("REQUEST", "ANY").replace("ROUTE", "ANY")
                by_file.setdefault(rel, []).append(f"{method} {m.group(2)}")
        prefixes |= {m.group(1).rstrip("/") for m in PREFIX_RX.finditer(text) if len(m.group(1)) > 1}
    return by_file, prefixes


def route_index(pdir: Path, first: list[str] | None = None, limit: int = 2400) -> str:
    """Every route the code defines, grouped by file (the task's own files and files named like them first), plus
    any mount prefix found (e.g. /api)."""
    by_file, prefixes = routes(pdir)
    if not by_file:
        return ""
    keys = keywords(first or [], "")
    order = sorted(by_file, key=lambda r: (r not in (first or []), not any(k in r.lower() for k in keys), r))
    head = "ROUTES THE CODE DEFINES (the only routes that exist today; any other route is new"
    head += f"; mounted under the prefix {', '.join(sorted(prefixes))}, which the project's test helpers add" \
        if prefixes else ""
    head += "):"
    out, used = [head], len(head)
    for i, rel in enumerate(order):
        ln = f"{rel}: " + ", ".join(dict.fromkeys(by_file[rel]))
        if used + len(ln) + 1 > limit:
            out.append(f"... (routes in {len(order) - i} more file(s))")
            break
        out.append(ln)
        used += len(ln) + 1
    return "\n".join(out)


TABLE_RX = re.compile(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:[\"`\[]?\w+[\"`\]]?\.)?[\"`\[]?(\w+)[\"`\]]?\s*"
                      r"\((.*?)\)\s*(?:;|[\"'`]|\Z)", re.I | re.S)
COLUMN_RX = re.compile(r"\s*(?!(?:CONSTRAINT|PRIMARY|FOREIGN|UNIQUE|CHECK|KEY|INDEX|EXCLUDE)\b)[\"`\[]?(\w+)[\"`\]]?"
                       r"\s+(\w+(?:\([\d, ]+\))?)", re.I)


def _words(name: str) -> list[str]:
    """"InvoiceLines" -> invoice, line; "category" and "categories" are one word."""
    return [re.sub(r"(ies|y|s)$", "", w.lower()) for w in re.findall(r"[A-Z]?[a-z]+|[A-Z]+", name)]


def _mentions(name: str, said: Counter) -> float:
    """How often the text names it: the average over the name's words, so a table comes before longer names that
    contain its word."""
    ws = _words(name)
    return sum(said[w] for w in ws) / max(1, len(ws))


def _first_lines(lines: list[str], limit: int) -> str:
    """As many whole lines as `limit` characters hold; always the first (cut when it alone is longer)."""
    out, room = [], limit
    for ln in lines:
        if out and len(ln) > room:
            break
        out.append(ln[:room])
        room -= len(ln) + 1
    return "\n".join(out)


def data_model(pdir: Path, text: str, limit: int = 2400) -> str:
    """The tables and data types the code declares, one per line with the type of each field
    ("src/db/schema.ts: invoices { id serial, customerId text }"): those `text` mentions, most mentioned first, or all
    when it mentions none; cut at a whole line. From typed declarations (an ORM schema, interfaces, Python models),
    then CREATE TABLE for tables those do not name. "" when the project declares none.
    shortcut: Java, Go, C# and Prisma types come from SQL only, and a column added by a later ALTER TABLE is missed;
    add them here when such a project runs."""
    from core import repo
    pdir, said = Path(pdir), Counter(_words(text))
    found: dict[str, tuple[float, str]] = {}

    def add(rel: str, name: str, fields: str, parent: str = "") -> None:
        # invoiceLines and invoice_lines are one table
        found.setdefault(name.replace("_", "").lower(), (_mentions(name, said), f"{rel}: {name}{parent} {{ {fields} }}"))
    sources = [r for r in _sources(pdir) if not SEED_RX.search(r)]      # a seed script's helper types are not the app's
    for rel in sources:
        for ln in repo.outline(pdir, rel, 100_000).splitlines():
            m = re.match(r"(?:const|let|class|interface|type)\s+(\w+)(\([^)]*\)| extends [\w, ]+)?.*? \{ (.*) \}$", ln)
            if m and " " in m.group(3).replace(", ", ","):          # at least one field has a type
                add(rel, m.group(1), m.group(3), (m.group(2) or "").rstrip())
    for rel in [*sources, *(r for r in repo.walk(pdir, max_depth=7) if r.endswith(".sql"))]:
        for name, body in TABLE_RX.findall(_read(pdir / rel)):
            cols = re.split(r",(?![^()]*\))", re.sub(r"--[^\n]*", "", body))
            add(rel, name, ", ".join(f"{m.group(1)} {m.group(2)}" for c in cols if (m := COLUMN_RX.match(c))))
    ranked = sorted(found.values(), key=lambda x: -x[0])
    return _first_lines([ln for _, ln in [x for x in ranked if x[0]] or ranked], limit)


def signatures(pdir: Path, files: list[str], text: str, limit: int = 2400) -> str:
    """What the project's own JS/TS modules give to these files, one module per line with the parameters
    ("@/api/client: get<T>(path: string), post<T>(path: string, body: unknown)"): the modules the files import (for a
    new file, those the files next to it import) and what these import in turn; the most imported and most named in
    `text` first; cut at a whole line. The builder invented such names: an `apiClient` the project's API client does
    not export (309a task 3, 25 Dec)."""
    from core import repo
    pdir, said = Path(pdir), Counter(_words(text))
    near: list[str] = []
    for f in files:
        p = pdir / f
        near += [f] if p.is_file() else [x.relative_to(pdir).as_posix() for x in sorted(p.parent.glob("*" + p.suffix))
                                         if not TESTISH.search(x.name)]
    alias = repo.js_alias(pdir, near + [m for f in near for m in repo.js_imports(pdir, f)])
    used = Counter(m for f in near for m in repo.js_imports(pdir, f, alias))
    for m in list(used):
        used.update(repo.js_imports(pdir, m, alias))
    lines = []
    for m in sorted(used, key=lambda m: -(used[m] + _mentions(Path(m).stem, said))):
        if m in files or not (gives := repo.exports(pdir, m)):
            continue
        if alias and m.startswith(alias[1]):                    # as the project writes it: "@/api/client"
            m = alias[0] + re.sub(r"(/index)?\.[cm]?[jt]sx?$", "", m[len(alias[1]):])
        lines.append(f"{m}: " + ", ".join(gives))
    return _first_lines(lines, limit)


COMMENT_RX = re.compile(r"^[ \t]*(?://[^\n]*|#[ !][^\n]*|/\*(?:(?!\*/).)*\*/[ \t]*)$", re.M | re.S)


def task_tests(pdir: Path, files: list[str]) -> str:
    """These test files without comment lines and blank lines: what a task's code must satisfy, imports included (they
    name the files and exports the task creates)."""
    return "\n".join(f"--- {f} ---\n" + "\n".join(ln.rstrip() for ln in COMMENT_RX.sub("", _read(Path(pdir) / f)).splitlines()
                                                 if ln.strip()) for f in files if (Path(pdir) / f).is_file())


def keywords(task_files: list[str], title: str) -> set[str]:
    words = {Path(f).stem.lower().split(".")[0] for f in task_files}
    words |= {w.lower() for w in re.findall(r"[A-Za-z]{5,}", title or "")}
    out = set()
    for w in words:
        if w and w not in GENERIC:
            out.add(w)
            if w.endswith("s") and len(w) > 4:
                out.add(w[:-1])                       # voyages -> voyage
    return out


def tests_by_content(pdir: Path, task_files: list[str], title: str, skip: set[str] | None = None,
                     limit: int = 3000, max_files: int = 2) -> str:
    """The project's own tests that mention what the task is about, best first (by how often they mention it)."""
    from core.repo import walk
    pdir, skip = Path(pdir), skip or set()
    keys = keywords(task_files, title)
    if not keys:
        return ""
    scored = []
    for rel in walk(pdir, max_depth=6):
        name = Path(rel).name
        if (not TESTISH.search(rel) or "node_modules" in rel or "task_" in name or "heldback" in name
                or rel in skip or not rel.endswith(SOURCE_EXT)):
            continue
        low = _read(pdir / rel).lower()
        score = sum(low.count(k) for k in keys)
        if score:
            scored.append((score, rel))
    out, used = [], 0
    for _, rel in sorted(scored, reverse=True)[:max_files]:
        text = _read(pdir / rel)
        chunk = f"--- {rel} (the project's own test of the same area: copy how it sets up data and calls the app) ---\n" \
            + fit_code(text, max(400, limit - used))
        out.append(chunk)
        used += len(chunk)
        if used >= limit:
            break
    return "\n\n".join(out)


SEED_RX = re.compile(r"(^|/)(seed|seeds|fixtures?)(\.|/|_)", re.I)


def seed_summary(pdir: Path, limit: int = 1200) -> str:
    """The start of the project's seed data (what exists before any test runs)."""
    from core.repo import walk
    pdir = Path(pdir)
    cands = [r for r in walk(pdir, max_depth=6) if SEED_RX.search(r)
             and r.endswith(SOURCE_EXT + (".sql", ".json")) and "node_modules" not in r and not TESTISH.search(r)]
    if not cands:
        return ""
    rel = sorted(cands, key=lambda r: (r.count("/"), len(r)))[0]
    return f"--- SEED DATA {rel} (what already exists in the database before a test) ---\n" + \
        fit_code(_read(pdir / rel), limit)


def fit_code(text: str, room: int) -> str:
    """The whole file if it fits; else its head and an outline (signatures, routes, exports) of the rest."""
    if len(text) <= room:
        return text
    head_n = max(200, int(room * 0.45))
    head = text[:head_n]
    rest = text[head_n:].splitlines()
    outline, used = [], 0
    for ln in rest:
        if OUTLINE_RX.match(ln):
            s = ln.rstrip()[:160]
            if used + len(s) + 1 > room - head_n - 60:
                break
            outline.append(s)
            used += len(s) + 1
    return head + "\n... (file continues; outline of the rest: every route, function and export) ...\n" + "\n".join(outline)


# ---------------------------------------------------------------- item 8: check a new test's calls before the build
CALL_RX = [
    ("raw", re.compile(r"inject\(\s*\{[^}]*?method:\s*['\"](\w+)['\"][^}]*?url:\s*[`'\"]([^`'\"]+)", re.S)),
    ("raw", re.compile(r"inject\(\s*\{[^}]*?url:\s*[`'\"]([^`'\"]+)[`'\"][^}]*?method:\s*['\"](\w+)", re.S)),
    ("helper", re.compile(r"\bapi\([^)]*\)\s*\.(get|post|put|patch|delete)\(\s*[`'\"]([^`'\"]+)")),
    ("plain", re.compile(r"\b(?:request\([^)]*\)|client|agent|supertest\([^)]*\))\s*\.(get|post|put|patch|delete)"
                         r"\(\s*[`'\"]([^`'\"]+)")),
]


def _norm(path: str) -> str:
    path = re.sub(r"\$\{[^}]*\}|\{[^}]*\}", ":p", path.split("?")[0])
    return "/" + "/".join(seg for seg in path.split("/") if seg)


def _matches(route: str, path: str) -> bool:
    rx = "^" + re.sub(r":\w+|\{[^}]+\}|<[^>]+>", "[^/]+", re.escape(_norm(route)).replace("\\:", ":")) + "$"
    rx = re.sub(r":\w+", "[^/]+", rx)
    return bool(re.match(rx, path))


def test_calls(text: str) -> list[tuple[str, str, str]]:
    """[(kind, METHOD, path)] for every app call a test makes: raw inject, the project's api() helper, or a client."""
    out = []
    for kind, rx in CALL_RX:
        for m in rx.finditer(text):
            a, b = m.group(1), m.group(2)
            method, path = (b, a) if a.startswith("/") or a.startswith("`") else (a, b)
            if path.startswith(("/", "${")):
                out.append((kind, method.upper(), path))
    return out


def call_problems(text: str, pdir: Path, task_files: list[str], title: str, helpers: str = "",
                  planned: list[tuple[str, str]] | None = None) -> list[str]:
    """Calls in a new test that cannot work on the app as it is, before anything is built:
    - a raw call without the mount prefix (e.g. /api) while the project's helper adds it (fc61: every setup -> 404);
    - a call to a route that does not exist with that method, and is not plausibly the task's new route.
    planned: [(METHOD, path)] the API contract plans (routes a task will add: never a problem).
    Returns one line per problem, for the test writer."""
    by_file, prefixes = routes(pdir)
    if not by_file:
        return []
    known = [r.split(" ", 1) for rs in by_file.values() for r in rs]
    keys = {k.replace("-", "").replace("_", "") for k in keywords(task_files, title)}
    helper_adds = bool(re.search(r"/api\$\{|`\$\{?prefix|['\"]/api['\"]\s*\+", helpers)) or bool(prefixes and helpers)
    problems = []
    for kind, method, raw_path in test_calls(text):
        path = _norm(raw_path)
        pre = next((p for p in sorted(prefixes, key=len, reverse=True) if path.startswith(p + "/") or path == p), "")
        if kind == "raw" and prefixes and not pre and helper_adds:
            problems.append(f"{method} {raw_path}: a raw call without the prefix {', '.join(sorted(prefixes))}; it "
                            f"gets 404. Use the project's test helper (it adds the prefix and the login token).")
            continue
        rel = path[len(pre):] or "/" if pre else path
        if any(m in (method, "ANY") and (_matches(p, rel) or _matches(p, path)) for m, p in planned or []):
            continue                                   # the contract plans this route: a task adds it
        flat = re.sub(r"[-_]", "", rel.lower())        # auto-plan matches autoPlan.ts
        same_path = [m for m, r in known if _matches(r, rel) or _matches(r, path)]
        if method in same_path or "ANY" in same_path:
            continue
        new_route = any(k in flat for k in keys) and not same_path
        if new_route:
            continue                                   # most likely the route this task builds
        if same_path:
            problems.append(f"{method} {raw_path}: this route exists only as {', '.join(sorted(set(same_path)))}; "
                            f"unless this task adds {method} there, set up data with the routes that exist.")
        elif not any(k in flat for k in keys):
            problems.append(f"{method} {raw_path}: no such route in the code (see ROUTES THE CODE DEFINES).")
    return list(dict.fromkeys(problems))

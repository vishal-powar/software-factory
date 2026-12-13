"""What the test writer (and the test doctor) must know about an existing app before writing a test for it.

Final run fc61 (12 Dec): the test writer never saw the project's test helpers, never saw the existing voyage tests
(chosen by file NAME, and "operations.test.ts" does not match "voyages"), saw voyages.ts cut off at 5,000 characters
before its POST route, and had no idea of the seed data. It invented setup calls that returned 404, and the test
doctor then "corrected" one to a route that does not exist. Everything here is read from the files: no model call.

- route_index(pdir)            every route the code defines ("POST /voyages  (src/routes/voyages.ts)") + prefixes
- tests_by_content(pdir, ...)  the project's tests that talk about the same things as the task
- seed_summary(pdir)           the start of the seed data file
- fit_code(text, room)         a long file as its head plus an outline of the rest, never a blind cut
"""
from __future__ import annotations

import re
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


def route_index(pdir: Path, first: list[str] | None = None, limit: int = 2400) -> str:
    """Every route the code defines, grouped by file (the task's own files and files named like them first), plus
    any mount prefix found (e.g. /api)."""
    pdir = Path(pdir)
    by_file: dict[str, list[str]] = {}
    prefixes = set()
    for rel in _sources(pdir):
        text = _read(pdir / rel)
        for rx in ROUTE_RX:
            for m in rx.finditer(text):
                method = m.group(1).upper().replace("REQUEST", "ANY").replace("ROUTE", "ANY")
                by_file.setdefault(rel, []).append(f"{method} {m.group(2)}")
        prefixes |= {m.group(1) for m in PREFIX_RX.finditer(text) if len(m.group(1)) > 1}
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


def seed_summary(pdir: Path, limit: int = 1200) -> str:
    """The start of the project's seed data (what exists before any test runs)."""
    from core.repo import walk
    pdir = Path(pdir)
    cands = [r for r in walk(pdir, max_depth=6) if re.search(r"(^|/)(seed|seeds|fixtures?)(\.|/|_)", r, re.I)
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

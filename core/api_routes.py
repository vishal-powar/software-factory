"""Find a backend's HTTP routes by reading its code (no model, no running app): method + path + file.

Used by the API explorer page (control screen: the backend button of a running app), so a backend without its own
docs page (Express, Flask, Spring, ...) can still be shown and tried. Best effort: what it cannot read, it leaves out.
"""
from __future__ import annotations

import re
from pathlib import Path

METHODS = ("get", "post", "put", "patch", "delete")
SKIP = re.compile(r"(^|/)(node_modules|dist|build|target|\.git|\.venv|venv|__pycache__|coverage)(/|$)")
TEST = re.compile(r"(^|/)(tests?|__tests__|spec)/|\.(test|spec)\.[jt]sx?$|(^|/)test_[^/]*\.py$", re.I)

# Express: app.get('/x', ...), router.patch("/:id/stock", ...)
JS_ROUTE = re.compile(r"\b(\w+)\.(get|post|put|patch|delete)\(\s*['\"`](/[^'\"`]*)['\"`]")
# Express mounts: app.use('/products', products) / app.use('/products', require('./routes/products'))
JS_USE = re.compile(r"\b\w+\.use\(\s*['\"`](/[^'\"`]*)['\"`]\s*,\s*(?:require\(\s*['\"`]([^'\"`]+)['\"`]\s*\)|(\w+))")
JS_REQ = re.compile(r"(?:const|let|var)\s+(\w+)\s*=\s*require\(\s*['\"`]([^'\"`]+)['\"`]\s*\)")
JS_IMP = re.compile(r"import\s+(\w+)\s+from\s+['\"`]([^'\"`]+)['\"`]")
# Python: @app.get("/x"), @router.post('/x'), @app.route('/x', methods=['GET', 'POST']) (patterns in _python)
PY_PREFIX = re.compile(r"(\w+)\s*=\s*(?:APIRouter|Blueprint)\([^)]*?(?:prefix|url_prefix)\s*=\s*['\"](/[^'\"]*)['\"]")
# Spring: @GetMapping("/x"), class-level @RequestMapping("/api")
JAVA_ROUTE = re.compile(r"@(Get|Post|Put|Patch|Delete)Mapping\(\s*(?:value\s*=\s*|path\s*=\s*)?\"([^\"]*)\"")
JAVA_BASE = re.compile(r"@RequestMapping\(\s*(?:value\s*=\s*|path\s*=\s*)?\"([^\"]*)\"\s*\)\s*(?:@\w+\s*)*public\s+class")


def _join(a: str, b: str) -> str:
    p = "/" + "/".join(x.strip("/") for x in (a, b) if x and x.strip("/"))
    return p if p != "" else "/"


def _files(pdir: Path, exts: tuple[str, ...]):
    for f in sorted(pdir.rglob("*")):
        rel = f.relative_to(pdir).as_posix()
        if f.is_file() and f.suffix in exts and not SKIP.search(rel) and not TEST.search(rel):
            try:
                if f.stat().st_size < 400_000:
                    yield rel, f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue


def _resolve(base_rel: str, spec: str, known: set[str]) -> str | None:
    if not spec.startswith("."):
        return None
    base = Path(base_rel).parent
    target = (base / spec).as_posix()
    parts: list[str] = []
    for seg in target.split("/"):
        if seg == "..":
            parts = parts[:-1]
        elif seg not in (".", ""):
            parts.append(seg)
    t = "/".join(parts)
    for cand in (t, t + ".js", t + ".ts", t + "/index.js", t + "/index.ts", t + ".mjs", t + ".cjs"):
        if cand in known:
            return cand
    return None


def _express(pdir: Path) -> list[dict]:
    src = dict(_files(pdir, (".js", ".ts", ".mjs", ".cjs")))
    known = set(src)
    prefix: dict[str, str] = {}                        # route file -> mount path
    for rel, text in src.items():
        names = {m.group(1): m.group(2) for m in JS_REQ.finditer(text)} | \
            {m.group(1): m.group(2) for m in JS_IMP.finditer(text)}
        for m in JS_USE.finditer(text):
            spec = m.group(2) or names.get(m.group(3) or "", "")
            target = _resolve(rel, spec, known) if spec else None
            if target:
                prefix[target] = _join(prefix.get(rel, ""), m.group(1))
    out = []
    for rel, text in src.items():
        for m in JS_ROUTE.finditer(text):
            obj, method, path = m.group(1), m.group(2), m.group(3)
            if obj in ("axios", "request", "fetch", "http", "https", "client", "api", "supertest", "agent", "res", "req"):
                continue
            out.append({"method": method.upper(), "path": _join(prefix.get(rel, ""), path), "file": rel})
    return out


def _python(pdir: Path) -> list[dict]:
    out = []
    for rel, text in _files(pdir, (".py",)):
        prefixes = {m.group(1): m.group(2) for m in PY_PREFIX.finditer(text)}
        for m in re.finditer(r"@(\w+)\.(get|post|put|patch|delete)\(\s*['\"](/[^'\"]*|)['\"]", text):
            out.append({"method": m.group(2).upper(), "path": _join(prefixes.get(m.group(1), ""), m.group(3)),
                        "file": rel})
        for m in re.finditer(r"@(\w+)\.route\(\s*['\"](/[^'\"]*)['\"](?:[^)]*methods\s*=\s*\[([^\]]*)\])?", text):
            methods = re.findall(r"['\"](\w+)['\"]", m.group(3) or "") or ["GET"]
            for meth in methods:
                out.append({"method": meth.upper(), "path": _join(prefixes.get(m.group(1), ""), m.group(2)),
                            "file": rel})
    return out


def _java(pdir: Path) -> list[dict]:
    out = []
    for rel, text in _files(pdir, (".java", ".kt")):
        base = JAVA_BASE.search(text)
        for m in JAVA_ROUTE.finditer(text):
            out.append({"method": m.group(1).upper(), "path": _join(base.group(1) if base else "", m.group(2)),
                        "file": rel})
    return out


def discover(pdir: Path) -> list[dict]:
    """Every route found in the part's code, sorted by path then method, duplicates removed."""
    found = _express(pdir) + _python(pdir) + _java(pdir)
    seen, out = set(), []
    order = {m.upper(): i for i, m in enumerate(METHODS)}
    for r in sorted(found, key=lambda r: (r["path"], order.get(r["method"], 9))):
        k = (r["method"], r["path"])
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out

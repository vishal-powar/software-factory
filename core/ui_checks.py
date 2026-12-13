"""Look-and-feel checks after the build (integration phase), reported in the trail; they never fail a run.

1. Static, always (0 tokens, no browser): in the frontend code the factory changed or created, outside the UI
   library's own files: raw hex colours, inline styles, fixed pixel widths, images without alt text, icon-only
   buttons without a label, placeholder text (lorem ipsum, TODO), and pages with no h1.
2. In a browser, when Playwright is installed (pip install playwright && python -m playwright install chromium):
   the running app at desktop (1280 px) and phone (360 px) width: a screenshot of each, horizontal overflow at
   360 px, images without alt, form fields without an accessible name, buttons without text, and text with too
   little contrast. Screenshots go to factory-logs/screenshots/ in the delivered repo.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

CODE_EXT = (".tsx", ".jsx", ".ts", ".js", ".vue", ".html", ".css", ".scss")
SKIP_DIRS = ("node_modules", "dist", "build", ".factory", "coverage", ".angular", "src/ui", "src/components/ui")
RULES = [
    ("raw-colour", re.compile(r"(?<![\w&])#(?:[0-9a-fA-F]{3}){1,2}\b(?![\w-])"), "raw hex colour: use the design tokens"),
    ("inline-style", re.compile(r"\bstyle=(?:\{\{|\"[^\"]{12,})"), "inline style: use classes/components"),
    ("fixed-width", re.compile(r"\b(?:min-)?width:\s*(?:[4-9]\d\d|\d{4,})px"), "fixed width over 400px: breaks on phones"),
    ("img-alt", re.compile(r"<img(?![^>]*\balt=)[^>]*>", re.I), "image without alt text"),
    ("icon-button", re.compile(r"<button(?![^>]*aria-label)[^>]*>\s*<(?:svg|i|img)\b", re.I), "icon-only button without aria-label"),
    ("placeholder", re.compile(r"lorem ipsum|\bTODO\b|\bFIXME\b", re.I), "placeholder text left in the UI"),
]
MAX_FINDINGS = 40


def _skip(rel: str) -> bool:
    return any(f"/{d}/" in f"/{rel}" for d in SKIP_DIRS) or rel.endswith((".test.ts", ".test.tsx", ".test.js",
                                                                        ".spec.ts", ".d.ts"))


def static(pdir: Path, files: list[str] | None = None) -> list[dict]:
    """Findings in the given files (relative to pdir), or in every code file under src/ and index.html."""
    pdir = Path(pdir)
    if files is None:
        files = [p.relative_to(pdir).as_posix() for p in (pdir / "src").rglob("*") if p.suffix in CODE_EXT] \
            if (pdir / "src").exists() else []
        if (pdir / "index.html").exists():
            files.append("index.html")
    out: list[dict] = []
    for rel in sorted(set(files)):
        p = pdir / rel
        if _skip(rel) or p.suffix not in CODE_EXT or not p.is_file():
            continue
        try:
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for n, line in enumerate(lines, 1):
            for rule, rx, why in RULES:
                if rule == "raw-colour" and (p.suffix in (".ts", ".js") and "color" not in line.lower()):
                    continue                  # ids like "#app" or "#root" in scripts are not colours
                if rx.search(line):
                    out.append({"file": rel, "line": n, "rule": rule, "why": why, "text": line.strip()[:120]})
                    if len(out) >= MAX_FINDINGS:
                        return out
    return out


_BROWSER_JS = r"""() => {
  const lum = (c) => { const m = c.match(/\d+(\.\d+)?/g); if (!m) return null;
    const [r, g, b] = m.slice(0, 3).map((v) => { v = +v / 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
    return { l: 0.2126 * r + 0.7152 * g + 0.0722 * b, a: m.length > 3 ? +m[3] : 1 }; };
  const bgOf = (el) => { while (el) { const c = getComputedStyle(el).backgroundColor; const v = lum(c);
    if (v && v.a > 0.5) return v.l; el = el.parentElement; } return 1; };
  const lowContrast = [];
  for (const el of document.querySelectorAll('body *')) {
    if (lowContrast.length >= 5) break;
    const text = [...el.childNodes].filter((n) => n.nodeType === 3).map((n) => n.textContent.trim()).join(' ');
    if (!text || el.offsetParent === null) continue;
    const fg = lum(getComputedStyle(el).color); if (!fg) continue;
    const bg = bgOf(el); const ratio = (Math.max(fg.l, bg) + 0.05) / (Math.min(fg.l, bg) + 0.05);
    if (ratio < 4.5) lowContrast.push(`${text.slice(0, 40)} (${ratio.toFixed(1)}:1)`);
  }
  const named = (el) => (el.getAttribute('aria-label') || el.getAttribute('title') || el.textContent || '').trim()
    || (el.id && document.querySelector(`label[for="${el.id}"]`)) || el.closest('label');
  return {
    overflow: document.documentElement.scrollWidth > window.innerWidth + 1,
    width: document.documentElement.scrollWidth,
    h1: document.querySelectorAll('h1').length,
    imgNoAlt: [...document.querySelectorAll('img:not([alt])')].length,
    unnamedFields: [...document.querySelectorAll('input:not([type=hidden]), select, textarea')].filter((e) => !named(e)).length,
    unnamedButtons: [...document.querySelectorAll('button, [role=button]')].filter((e) => !named(e)).length,
    lowContrast,
  };
}"""


def browser(url: str, out_dir: Path) -> dict:
    """Desktop and phone screenshots plus layout/accessibility facts. {"ran": False, "why": ...} without Playwright."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return {"ran": False, "why": "Playwright is not installed (pip install playwright && "
                                     "python -m playwright install chromium)"}
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    result: dict = {"ran": True, "url": url, "views": {}}
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(headless=True)
            for name, (w, h) in {"desktop": (1280, 800), "phone": (360, 740)}.items():
                page = b.new_page(viewport={"width": w, "height": h})
                errors: list[str] = []
                page.on("console", lambda m, errs=errors: errs.append(m.text[:200]) if m.type == "error" else None)
                page.goto(url, wait_until="networkidle", timeout=20_000)
                page.wait_for_timeout(500)
                shot = out_dir / f"ui-{name}.png"
                page.screenshot(path=str(shot), full_page=True)
                facts = page.evaluate(_BROWSER_JS)
                result["views"][name] = {**facts, "screenshot": shot.name, "console_errors": errors[:5]}
                page.close()
            b.close()
    except Exception as e:  # noqa: BLE001 - a check, never a failure
        result.update(ran=False, why=f"browser check failed: {e}"[:300])
    return result


def problems(static_findings: list[dict], b: dict) -> list[str]:
    """Plain-language list for the trail."""
    out = []
    counts: dict[str, int] = {}
    for f in static_findings:
        counts[f["why"]] = counts.get(f["why"], 0) + 1
    out += [f"{why} ({n}x)" for why, n in sorted(counts.items(), key=lambda kv: -kv[1])]
    for name, v in (b.get("views") or {}).items():
        if v.get("overflow"):
            out.append(f"{name}: page is wider than the screen ({v.get('width')}px): horizontal scrolling")
        if name == "desktop" and not v.get("h1"):
            out.append("no h1 heading on the first screen")
        for key, why in (("imgNoAlt", "images without alt"), ("unnamedFields", "form fields without a label"),
                         ("unnamedButtons", "buttons without text or label")):
            if v.get(key) and name == "desktop":
                out.append(f"{why}: {v[key]}")
        if v.get("lowContrast") and name == "desktop":
            out.append("low contrast text: " + "; ".join(v["lowContrast"][:3]))
    return out


def run(sup, pdir: Path, url: str | None, files: list[str] | None = None) -> dict:
    """Both checks for a frontend; logged as a ui_check event and saved to runs/<id>/ui_check.json."""
    s = static(pdir, files)
    b = browser(url, Path(sup.state.extra.get("workspace", sup.rd)) / "factory-logs" / "screenshots") if url \
        else {"ran": False, "why": "the app did not start"}
    found = problems(s, b)
    report = {"static": s, "browser": b, "problems": found}
    (Path(sup.rd) / "ui_check.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    sup.log.emit("ui_check", phase="integration", problems=found[:12], static=len(s), browser=b.get("ran", False),
                 why=b.get("why", ""))
    return report

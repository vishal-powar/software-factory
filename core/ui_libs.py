"""Docs for AI agents shipped inside a project's UI component library (existing-repo mode).

Many component libraries ship guidance for coding agents in their npm package: `llms.txt`, `AGENTS.md`, or an
`agents/` folder with one markdown file per component. When a frontend depends on such a library, the builder gets:
- a short card: build screens from this library's components, follow its rules, no other UI kit;
- read-only files: the library's agent guide plus the component docs the task mentions (and its layout ones).

No library is named here: any package that ships these files is found the same way (private ones included, as long
as the project's install could fetch them). Files are capped in size: everything sent goes with every builder call.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

GUIDES = ("agents/llms.txt", "llms.txt", "AGENTS.md", "agents/AGENTS.md", "docs/llms.txt")
COMPONENT_DIRS = ("agents/components", "docs/agents/components", "llms/components")
UI_WORDS = ("ui", "components", "component-library", "design-system", "design system", "react-components",
            "vue-components", "angular-components", "web-components", "widgets")
LAYOUT = ("page", "layout", "grid", "stack")
MAX_FILE = 8000          # characters; a bigger guide is skipped (llms-full.txt style files are far too big)
MAX_LIBS = 2


def _pkg(d: Path) -> dict:
    try:
        return json.loads((d / "package.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _small(p: Path) -> bool:
    try:
        return p.is_file() and p.stat().st_size <= MAX_FILE
    except OSError:
        return False


def _is_ui_library(lib_dir: Path, comp_dir: Path | None) -> bool:
    if comp_dir is not None:
        return True
    meta = _pkg(lib_dir)
    words = " ".join(str(k).lower() for k in (meta.get("keywords") or []))
    words += " " + str(meta.get("description", "")).lower()
    return any(re.search(rf"\b{re.escape(w)}\b", words) for w in UI_WORDS)


def find(part_dir: Path) -> list[dict]:
    """UI libraries of this frontend that ship agent docs: [{"pkg", "guide", "components"}] (paths absolute)."""
    part_dir = Path(part_dir)
    deps = list((_pkg(part_dir).get("dependencies") or {}).keys())
    out = []
    for dep in deps:
        lib = part_dir / "node_modules" / Path(dep)
        if not lib.is_dir():
            continue
        guide = next((lib / g for g in GUIDES if _small(lib / g)), None)
        comp = next((lib / c for c in COMPONENT_DIRS if (lib / c).is_dir()), None)
        if (guide or comp) and _is_ui_library(lib, comp):
            out.append({"pkg": dep, "guide": guide, "components": comp})
        if len(out) >= MAX_LIBS:
            break
    return out


def card(libs: list[dict]) -> str:
    if not libs:
        return ""
    names = ", ".join(f'"{x["pkg"]}"' for x in libs)
    return ("UI library (this project builds its screens with " + names + "):\n"
            "- Build new screens from this library's components and layout parts, imported the way existing screens "
            "import them; no other UI kit, icon set or hand-made look-alike components.\n"
            "- Follow the library's own rules in its agent guide and component docs (given to you as read-only "
            "files): props, controlled pairs, composition, theming variables. Do not restyle its components; wrap "
            "them in your own element for spacing.")


def docs(part_dir: Path, text: str, limit: int = 4) -> list[str]:
    """Read-only files for one task, relative to part_dir: each library's guide, then component docs the task
    mentions, then its layout docs; at most `limit` component docs in all."""
    part_dir = Path(part_dir)
    low = text.lower()
    guides, comps = [], []
    for lib in find(part_dir):
        if lib["guide"]:
            guides.append(lib["guide"])
        if lib["components"]:
            files = {p.stem.lower(): p for p in lib["components"].glob("*.md") if _small(p)}
            picked = [p for n, p in files.items() if re.search(rf"\b{re.escape(n)}s?\b", low)]
            picked += [files[n] for n in LAYOUT if n in files and files[n] not in picked]
            comps += picked
    rel = []
    for p in guides + comps[:limit]:
        try:
            rel.append(p.relative_to(part_dir).as_posix())
        except ValueError:          # pnpm links outside the folder: give the path Aider can still open
            rel.append(p.as_posix())
    return rel


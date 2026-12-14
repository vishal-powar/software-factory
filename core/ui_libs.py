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


BUDGET = 6000            # characters of library docs per builder call, all files together (~1,500 tokens)


def docs(part_dir: Path, text: str, limit: int = 3, budget: int = BUDGET) -> list[str]:
    """Read-only files for one task, relative to part_dir: each library's guide, then component docs the task
    mentions, then its layout docs; at most `limit` component docs, and all files together at most `budget`
    characters (they go into every frontend builder call: up to 4 x 8,000 characters cost ~8K tokens a call)."""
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
    rel, left, n_comp = [], budget, 0
    for p in guides + comps:
        if p in comps and n_comp >= limit:
            break
        size = p.stat().st_size
        if size > left:                       # too big for what is left: skip it, a smaller one may still fit
            continue
        left -= size
        n_comp += p in comps
        try:
            rel.append(p.relative_to(part_dir).as_posix())
        except ValueError:          # pnpm links outside the folder: give the path Aider can still open
            rel.append(p.as_posix())
    return rel


# ------------------------------------------------------------------ styling libraries and the Factory UI design system
DS = Path(__file__).resolve().parent.parent / "standards" / "design-system"
CSS_CARDS = {"tailwindcss": "tailwind", "@tailwindcss/vite": "tailwind", "@tailwindcss/postcss": "tailwind",
             "bootstrap": "bootstrap", "react-bootstrap": "bootstrap", "bootstrap-vue-next": "bootstrap",
             "@ng-bootstrap/ng-bootstrap": "bootstrap", "bulma": "bulma", "@picocss/pico": "pico"}
COMPONENT_LIBS = {"@mui/material": "MUI (Material UI)", "@material-ui/core": "Material UI", "antd": "Ant Design",
                  "@chakra-ui/react": "Chakra UI", "@mantine/core": "Mantine", "@angular/material": "Angular Material",
                  "primeng": "PrimeNG", "primevue": "PrimeVue", "primereact": "PrimeReact", "vuetify": "Vuetify",
                  "element-plus": "Element Plus", "quasar": "Quasar", "ng-zorro-antd": "NG-ZORRO",
                  "@radix-ui/themes": "Radix Themes", "naive-ui": "Naive UI", "@fluentui/react-components": "Fluent UI"}
WRAPPERS = {"react": 'React components in src/ui/ui.tsx: import { Page, PageHeader, Section, Card, Button, TextField, '
                     'Table, Badge, Alert, EmptyState, Loading, Tabs, Dialog } from "./ui/ui" (path relative to the file).',
            "vue": 'Vue components in src/ui/ui.ts: import { UiPage, UiPageHeader, UiSection, UiCard, UiButton, '
                   'UiTextField, UiTable, UiBadge, UiAlert, UiEmptyState, UiLoading, UiTabs, UiDialog } from "./ui/ui".',
            "angular": 'Angular standalone components in src/ui/ui.ts: add UiPage, UiPageHeader, UiSection, UiCard, '
                       'UiButton, UiTextField, UiBadge, UiAlert, UiEmptyState, UiLoading, UiDialog to imports: [...].',
            "vanilla": "Plain HTML with the classes above; src/ui/ui.js adds tabs (data-ui-tab/data-ui-panel), dialogs "
                       "(data-ui-open=\"id\", <dialog class=\"ui-dialog\">) and the theme toggle."}
FRAMEWORK_FILES = {"react": [("react/ui.tsx", "ui.tsx")], "vue": [("vue/ui.ts", "ui.ts")],
                   "angular": [("angular/ui.ts", "ui.ts")], "vanilla": [("vanilla/ui.js", "ui.js")]}
CHOICES = ("factory", "tailwind", "bootstrap", "shadcn")


def framework_of(text: str) -> str:
    """react | vue | angular | vanilla, from a framework name, a stack id or package names."""
    low = str(text).lower()
    for key, name in (("angular", "angular"), ("vue", "vue"), ("nuxt", "vue"), ("react", "react"), ("next", "react")):
        if key in low:
            return name
    return "vanilla"


def _read(p: Path) -> str:
    try:
        return p.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def factory_ui_dir(part_dir: Path) -> Path | None:
    for rel in ("src/ui", "ui", "src/app/ui"):
        if (Path(part_dir) / rel / "factory-ui.css").is_file():
            return Path(part_dir) / rel
    return None


def style_card(part_dir: Path, framework: str = "") -> str:
    """The styling card for a frontend: the Factory UI system when it is installed in the app, else the card of the
    CSS framework or component library the app already uses (existing apps keep their own look), else ''."""
    part_dir = Path(part_dir)
    meta = _pkg(part_dir)
    deps = set(meta.get("dependencies") or {}) | set(meta.get("devDependencies") or {})
    fw = framework_of(framework or " ".join(deps))
    parts = []
    if (part_dir / "components.json").is_file() and "class-variance-authority" in deps:
        parts.append(_read(DS / "cards" / "shadcn.md"))
    else:
        css = next((CSS_CARDS[d] for d in sorted(deps) if d in CSS_CARDS), None)
        if css:
            parts.append(_read(DS / "cards" / f"{css}.md"))
        lib = next((COMPONENT_LIBS[d] for d in sorted(deps) if d in COMPONENT_LIBS), None)
        if lib:
            parts.append(_read(DS / "cards" / "components.md").replace("{LIB}", lib))
    if factory_ui_dir(part_dir):
        parts.insert(0, _read(DS / "cards" / "factory.md").replace("{WRAPPERS}", WRAPPERS[fw]))
    return "\n\n".join(p for p in parts if p)


def install_design_system(part_dir: Path, framework: str, dest: str = "src/ui") -> list[str]:
    """Copy the Factory UI stylesheet and the framework's wrappers into the app (no model writes this code).
    Returns the files written, relative to part_dir. Existing files are left as they are."""
    import shutil
    fw = framework_of(framework)
    target = Path(part_dir) / dest
    target.mkdir(parents=True, exist_ok=True)
    written = []
    for src, name in [("factory-ui.css", "factory-ui.css")] + FRAMEWORK_FILES[fw]:
        out = target / name
        if not out.exists():
            shutil.copyfile(DS / src, out)
            written.append(f"{dest}/{name}")
    return written

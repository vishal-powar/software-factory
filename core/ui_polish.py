"""UI base styles: make a bare frontend look finished, at zero tokens.

When a frontend part has NO styling of its own (no UI kit, no CSS framework, almost no CSS), the factory adds
standards/ui-base/factory-base.css to it and imports it once in the app's entry file, before any task is built.
It styles plain semantic HTML (tables, forms, buttons, headings) and offers a few classes the builder may use
(badge, card, toolbar, empty-state). Apps that have their own design (Sunset UI, Tailwind, MUI, Bootstrap, their own
CSS...) are never touched: their look wins.

Safety: applied as its own commit at scaffold time; if any existing test fails afterwards, it is reverted.
Config: quality.ui_base_styles in config/factory.yaml ("auto" | "off"); start option ui_base_styles.
"""
from __future__ import annotations

import shutil
from pathlib import Path

from core.settings import ROOT

CSS = ROOT / "standards" / "ui-base" / "factory-base.css"
UI_LIBS = ("tailwindcss", "@mui/material", "@material-ui/core", "antd", "bootstrap",
           "react-bootstrap", "@chakra-ui/react", "styled-components", "@emotion/react", "@emotion/styled",
           "@angular/material", "primeng", "vuetify", "element-plus", "@mantine/core", "bulma", "semantic-ui-react",
           "@radix-ui/themes", "daisyui", "@shadcn/ui", "quasar", "ng-zorro-antd")
STYLE_EXT = (".css", ".scss", ".sass", ".less", ".styl")
ENTRIES = ["src/main.jsx", "src/main.tsx", "src/main.js", "src/main.ts", "src/index.jsx", "src/index.tsx",
           "src/index.js", "src/index.ts"]
NAME = "factory-base.css"


def needs_base_styles(pdir: Path, deps: set[str]) -> tuple[bool, str]:
    """(apply?, reason)."""
    if any(d in deps for d in UI_LIBS) or any(d == "sunset-ui" or d.endswith("/sunset-ui") for d in deps):
        return False, "the app uses a UI library: its own look wins"
    from core.repo import walk
    css_bytes = 0
    for rel in walk(pdir, max_depth=6):
        if rel.endswith(STYLE_EXT) and not rel.endswith(NAME):
            css_bytes += (pdir / rel).stat().st_size
    if css_bytes > 1500:
        return False, f"the app has its own styles ({css_bytes} bytes of CSS)"
    return True, f"the app has almost no styling ({css_bytes} bytes of CSS)"


def apply(pdir: Path, profile: dict) -> tuple[bool, str]:
    """Copy the stylesheet into the frontend and import it in the entry file. Returns (applied, what)."""
    fw = str(profile.get("framework", "")).lower()
    if "angular" in fw:
        styles = next((p for p in ("src/styles.css", "src/styles.scss") if (pdir / p).exists()), None)
        if not styles:
            return False, "Angular app without src/styles.css"
        shutil.copyfile(CSS, pdir / "src" / NAME)
        text = (pdir / styles).read_text(encoding="utf-8")
        (pdir / styles).write_text(f'@import "./{NAME}";\n' + text, encoding="utf-8")
        return True, f"src/{NAME} imported in {styles}"
    entry = next((e for e in ENTRIES if (pdir / e).exists()), None)
    if not entry:
        return False, "no known entry file (src/main.* or src/index.*)"
    shutil.copyfile(CSS, pdir / "src" / NAME)
    text = (pdir / entry).read_text(encoding="utf-8")
    if NAME not in text:
        (pdir / entry).write_text(f"import './{NAME}';\n" + text, encoding="utf-8")
    return True, f"src/{NAME} imported in {entry}"


CARD = ("- This app has a base stylesheet (src/factory-base.css). Use semantic HTML (table with thead/th, label + "
        "input, button) and these classes where they fit: badge with badge-success / badge-warning / badge-danger / "
        "badge-info for statuses, card for a panel, toolbar for a row of controls above a list, empty-state for an "
        "empty list. No inline styles.")

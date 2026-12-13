"""Set up a new frontend's UI library at scaffold time, by code (no model writes this): one choice for the whole run.

Choices (quality.ui_library in config/factory.yaml, or the start option ui_library):
- factory   (default) the Factory UI design system: stylesheet + the framework's wrappers in src/ui/
- tailwind  Factory UI + Tailwind CSS 4 with the Factory UI tokens as theme values (bg-surface, text-muted, ...)
- bootstrap Factory UI + Bootstrap 5 with its variables mapped onto the Factory UI tokens
- shadcn    React only: Tailwind + shadcn/ui components in src/components/ui (needs the network for the shadcn CLI)

Safety: if a choice cannot be set up (not offered for this framework, a package does not install, the shadcn CLI
fails), the folder is put back to the plain template and Factory UI is used. Every outcome is logged; the run never
waits on it. The builder's card follows what is really there (core/ui_libs.style_card).
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

from core import ui_libs
from core.settings import config, project_env

CHOICES = ("factory", "tailwind", "bootstrap", "shadcn")
SHADCN_COMPONENTS = ["card", "input", "label", "table", "badge", "dialog", "tabs", "select", "alert", "skeleton"]
ENTRY = {"react": "src/main.tsx", "vue": "src/main.ts", "vanilla": "src/main.js"}


def choice(opts: dict | None = None) -> str:
    """The run's UI library: start option, else config, else factory. Unknown values mean factory."""
    q = (config("factory").get("quality") or {}).get("ui_library") or "factory"
    c = str((opts or {}).get("ui_library") or q).strip().lower()
    return c if c in CHOICES else "factory"


def _npm(pdir: Path, args: list[str], timeout: int = 600) -> tuple[bool, str]:
    cmd = " ".join(["npm", *args])
    try:
        p = subprocess.run(cmd, cwd=pdir, shell=True, capture_output=True, text=True, timeout=timeout,
                           env=project_env(), encoding="utf-8", errors="replace")
        return p.returncode == 0, (p.stdout + p.stderr)[-1500:]
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)


def _npx(pdir: Path, args: str, timeout: int = 600) -> tuple[bool, str]:
    try:
        p = subprocess.run(f"npx -y {args}", cwd=pdir, shell=True, capture_output=True, text=True, timeout=timeout,
                           env=project_env(), encoding="utf-8", errors="replace")
        return p.returncode == 0, (p.stdout + p.stderr)[-1500:]
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)


def _add_deps(pdir: Path, dev: dict | None = None, deps: dict | None = None) -> None:
    """Add packages to package.json (installed later by the scaffold's normal install step)."""
    p = pdir / "package.json"
    pkg = json.loads(p.read_text(encoding="utf-8"))
    pkg.setdefault("devDependencies", {}).update(dev or {})
    if deps:
        pkg.setdefault("dependencies", {}).update(deps)
    p.write_text(json.dumps(pkg, indent=2) + "\n", encoding="utf-8")


def _replace(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    if old not in text:
        raise RuntimeError(f"{path.name}: expected text not found ({old[:40]!r})")
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def _angular_styles(pdir: Path, first: list[str]) -> None:
    a = json.loads((pdir / "angular.json").read_text(encoding="utf-8"))
    for proj in a["projects"].values():
        opts = proj["architect"]["build"]["options"]
        opts["styles"] = first + [s for s in opts.get("styles", []) if s not in first]
    (pdir / "angular.json").write_text(json.dumps(a, indent=2) + "\n", encoding="utf-8")


def _tailwind(pdir: Path, fw: str) -> None:
    shutil.copyfile(ui_libs.DS / "tailwind" / "theme.css", pdir / "src" / "ui" / "theme.css")
    (pdir / "src" / "ui" / "app.css").write_text(
        '@import "tailwindcss";\n@import "./factory-ui.css";\n@import "./theme.css";\n', encoding="utf-8")
    if fw == "angular":
        _add_deps(pdir, dev={"tailwindcss": "^4.1.0", "@tailwindcss/postcss": "^4.1.0", "postcss": "^8.5.0"})
        (pdir / ".postcssrc.json").write_text('{\n  "plugins": { "@tailwindcss/postcss": {} }\n}\n', encoding="utf-8")
        a = json.loads((pdir / "angular.json").read_text(encoding="utf-8"))
        for proj in a["projects"].values():
            styles = proj["architect"]["build"]["options"].get("styles", [])
            proj["architect"]["build"]["options"]["styles"] = (
                ["src/ui/app.css"] + [s for s in styles if s != "src/ui/factory-ui.css"])
        (pdir / "angular.json").write_text(json.dumps(a, indent=2) + "\n", encoding="utf-8")
        return
    _add_deps(pdir, dev={"tailwindcss": "^4.1.0", "@tailwindcss/vite": "^4.1.0"})
    cfg = next(p for p in (pdir / "vite.config.ts", pdir / "vite.config.js") if p.exists())
    text = cfg.read_text(encoding="utf-8")
    text = text.replace('import { defineConfig } from "vite";',
                        'import { defineConfig } from "vite";\nimport tailwindcss from "@tailwindcss/vite";', 1)
    if "plugins: [" in text:
        text = text.replace("plugins: [", "plugins: [tailwindcss(), ", 1)
    else:
        text = text.replace("export default defineConfig({", "export default defineConfig({\n  plugins: [tailwindcss()],", 1)
    cfg.write_text(text, encoding="utf-8")
    if fw == "vanilla":
        _replace(pdir / "index.html", 'href="/src/ui/factory-ui.css"', 'href="/src/ui/app.css"')
    else:
        _replace(pdir / ENTRY[fw], 'import "./ui/factory-ui.css";', 'import "./ui/app.css";')


def _bootstrap(pdir: Path, fw: str) -> None:
    shutil.copyfile(ui_libs.DS / "bootstrap" / "factory-bootstrap.css", pdir / "src" / "ui" / "factory-bootstrap.css")
    _add_deps(pdir, deps={"bootstrap": "^5.3.0"})
    if fw == "angular":
        _angular_styles(pdir, ["node_modules/bootstrap/dist/css/bootstrap.min.css", "src/ui/factory-ui.css",
                               "src/ui/factory-bootstrap.css"])
    elif fw == "vanilla":
        _replace(pdir / "index.html", '<link rel="stylesheet" href="/src/ui/factory-ui.css" />',
                 '<link rel="stylesheet" href="/node_modules/bootstrap/dist/css/bootstrap.min.css" />\n'
                 '    <link rel="stylesheet" href="/src/ui/factory-ui.css" />\n'
                 '    <link rel="stylesheet" href="/src/ui/factory-bootstrap.css" />')
    else:
        _replace(pdir / ENTRY[fw], 'import "./ui/factory-ui.css";',
                 'import "bootstrap/dist/css/bootstrap.min.css";\nimport "./ui/factory-ui.css";\n'
                 'import "./ui/factory-bootstrap.css";')


def _shadcn(pdir: Path) -> None:
    """Tailwind + shadcn/ui through its own CLI (the components are copied into the app, MIT)."""
    _add_deps(pdir, dev={"tailwindcss": "^4.1.0", "@tailwindcss/vite": "^4.1.0", "@types/node": "^22.0.0"})
    ts = json.loads((pdir / "tsconfig.json").read_text(encoding="utf-8"))
    co = ts.setdefault("compilerOptions", {})
    co["baseUrl"] = "."
    co["paths"] = {"@/*": ["./src/*"]}
    co["types"] = sorted(set(co.get("types", []) + ["vite/client", "node"]))
    (pdir / "tsconfig.json").write_text(json.dumps(ts, indent=2) + "\n", encoding="utf-8")
    cfg = pdir / "vite.config.ts"
    _replace(cfg, 'import react from "@vitejs/plugin-react";',
             'import react from "@vitejs/plugin-react";\nimport tailwindcss from "@tailwindcss/vite";\n'
             'import path from "node:path";')
    _replace(cfg, "plugins: [react()],",
             'plugins: [react(), tailwindcss()],\n  resolve: { alias: { "@": path.resolve(__dirname, "./src") } },')
    (pdir / "src" / "index.css").write_text('@import "tailwindcss";\n', encoding="utf-8")
    _replace(pdir / "src" / "main.tsx", 'import "./ui/factory-ui.css";', 'import "./index.css";')
    ok, out = _npm(pdir, ["install", "--no-audit", "--no-fund"])
    if not ok:
        raise RuntimeError("npm install failed: " + out[-400:])
    ok, out = _npx(pdir, "shadcn@latest init -y -d")
    if not ok or not (pdir / "components.json").exists():
        raise RuntimeError("shadcn init failed: " + out[-400:])
    ok, out = _npx(pdir, "shadcn@latest add -y " + " ".join(SHADCN_COMPONENTS))
    if not ok:
        raise RuntimeError("shadcn add failed: " + out[-400:])
    app = (ui_libs.DS / "shadcn" / "App.tsx").read_text(encoding="utf-8")
    name = re.search(r'"name":\s*"(.+?)-web"', (pdir / "package.json").read_text(encoding="utf-8"))
    (pdir / "src" / "App.tsx").write_text(app.replace("{{app_name}}", name.group(1) if name else "App"),
                                          encoding="utf-8")
    shutil.rmtree(pdir / "src" / "ui", ignore_errors=True)       # one system only: the builder sees shadcn alone


def setup(pdir: Path, stack: str, wanted: str, restore) -> tuple[str, str]:
    """Install the run's UI library into a freshly copied frontend template.
    restore(): puts the plain template back (called before falling back). Returns (used, note)."""
    pdir = Path(pdir)
    fw = ui_libs.framework_of(stack)
    ui_libs.install_design_system(pdir, fw)
    if wanted == "factory":
        return "factory", "Factory UI design system in src/ui/"
    if wanted == "shadcn" and fw != "react":
        return "factory", f"shadcn/ui is offered for React only; {fw} app uses Factory UI"
    try:
        {"tailwind": lambda: _tailwind(pdir, fw), "bootstrap": lambda: _bootstrap(pdir, fw),
         "shadcn": lambda: _shadcn(pdir)}[wanted]()
        return wanted, {"tailwind": "Factory UI + Tailwind CSS 4 (tokens as theme values)",
                        "bootstrap": "Factory UI + Bootstrap 5 (variables mapped to the tokens)",
                        "shadcn": "Tailwind + shadcn/ui components in src/components/ui"}[wanted]
    except Exception as e:                                       # never stuck on the look: fall back
        restore()
        ui_libs.install_design_system(pdir, fw)
        return "factory", f"{wanted} could not be set up ({str(e)[:200]}); using Factory UI"

import json
import shutil

import pytest

from core import ui_setup
from core.settings import ROOT

STACKS = ROOT / "stacks"


def _copy(tmp_path, stack):
    dest = tmp_path / stack
    shutil.copytree(STACKS / stack / "template", dest)
    return dest


@pytest.mark.parametrize("stack", ["react-vite-ts", "vue-vite-ts", "vanilla-vite", "angular"])
def test_every_frontend_template_is_ready_and_gets_factory_ui(tmp_path, stack):
    prof = (STACKS / stack / "profile.yaml").read_text(encoding="utf-8")
    assert "kind: frontend" in prof and "example_test:" in prof
    d = _copy(tmp_path, stack)
    used, note = ui_setup.setup(d, stack, "factory", lambda: None)
    assert used == "factory" and (d / "src" / "ui" / "factory-ui.css").is_file()


@pytest.mark.parametrize("stack,entry", [("react-vite-ts", "src/main.tsx"), ("vue-vite-ts", "src/main.ts"),
                                         ("vanilla-vite", "index.html"), ("angular", "angular.json")])
def test_tailwind_and_bootstrap_are_wired_in_by_code(tmp_path, stack, entry):
    d = _copy(tmp_path / "t", stack)
    assert ui_setup.setup(d, stack, "tailwind", lambda: None)[0] == "tailwind"
    pkg = json.loads((d / "package.json").read_text(encoding="utf-8"))
    assert "tailwindcss" in pkg["devDependencies"] and (d / "src" / "ui" / "app.css").is_file()
    assert "app.css" in (d / entry).read_text(encoding="utf-8")
    d = _copy(tmp_path / "b", stack)
    assert ui_setup.setup(d, stack, "bootstrap", lambda: None)[0] == "bootstrap"
    assert "bootstrap" in json.loads((d / "package.json").read_text(encoding="utf-8"))["dependencies"]
    assert "bootstrap" in (d / entry).read_text(encoding="utf-8")


def test_shadcn_only_for_react_and_any_failure_falls_back(tmp_path, monkeypatch):
    d = _copy(tmp_path, "vue-vite-ts")
    used, note = ui_setup.setup(d, "vue-vite-ts", "shadcn", lambda: None)
    assert used == "factory" and "React only" in note
    d = _copy(tmp_path, "react-vite-ts")
    restored = []
    monkeypatch.setattr(ui_setup, "_npm", lambda *a, **k: (False, "network down"))

    def restore():
        restored.append(1)
        shutil.rmtree(d)
        shutil.copytree(STACKS / "react-vite-ts" / "template", d)
    used, note = ui_setup.setup(d, "react-vite-ts", "shadcn", restore)
    assert used == "factory" and restored and "network down" in note
    assert 'import "./ui/factory-ui.css";' in (d / "src" / "main.tsx").read_text(encoding="utf-8")
    assert (d / "src" / "ui" / "ui.tsx").is_file()


def test_choice_from_start_option_then_config():
    assert ui_setup.choice({"ui_library": "Bootstrap"}) == "bootstrap"
    assert ui_setup.choice({"ui_library": "nonsense"}) == "factory"
    assert ui_setup.choice({}) in ui_setup.CHOICES


def test_every_template_file_with_the_app_name_gets_it_filled():
    """Run f42e (mock, 13 Dec): App.vue kept a literal {{app_name}}: .vue was not in TEXT_SUFFIXES, the build broke."""
    from core.build_loop import TEXT_SUFFIXES
    for f in STACKS.glob("*/template/**/*"):
        if f.is_file() and f.name not in ("Dockerfile", ".gitignore") and f.suffix not in (".ico", ".png"):
            if "{{app_name}}" in f.read_text(encoding="utf-8", errors="replace"):
                assert f.suffix in TEXT_SUFFIXES, f

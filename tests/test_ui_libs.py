import json

from core import ui_libs


def _lib(root, name, files, meta=None):
    d = root / "node_modules" / name
    d.mkdir(parents=True, exist_ok=True)
    for rel, text in files.items():
        (d / rel).parent.mkdir(parents=True, exist_ok=True)
        (d / rel).write_text(text)
    (d / "package.json").write_text(json.dumps(meta or {"name": name}))
    return d


def test_any_component_library_with_agent_docs_is_found(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": {
        "react": "19", "@acme/kit": "1", "left-pad": "1"}}))
    _lib(tmp_path, "react", {})
    _lib(tmp_path, "left-pad", {"llms.txt": "pads strings"})                  # docs, but not a UI library
    _lib(tmp_path, "@acme/kit", {"agents/llms.txt": "rules", **{f"agents/components/{n}.md": n for n in
                                 ("Button", "Dialog", "Page", "Grid", "Stack", "Table")}})
    libs = ui_libs.find(tmp_path)
    assert [x["pkg"] for x in libs] == ["@acme/kit"]
    got = ui_libs.docs(tmp_path, "Add a delete button that opens a dialog")
    assert got[0] == "node_modules/@acme/kit/agents/llms.txt"
    assert [g.rsplit("/", 1)[-1] for g in got[1:]] == ["Button.md", "Dialog.md", "Page.md"]
    assert '"@acme/kit"' in ui_libs.card(libs) and "no other UI kit" in ui_libs.card(libs)


def test_ui_keyword_library_and_size_cap(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": {"nice-ui": "1", "big-ui": "1"}}))
    _lib(tmp_path, "nice-ui", {"AGENTS.md": "use Box"}, {"keywords": ["react", "design-system"]})
    _lib(tmp_path, "big-ui", {"llms.txt": "x" * (ui_libs.MAX_FILE + 1)}, {"keywords": ["ui"]})
    assert ui_libs.docs(tmp_path, "anything") == ["node_modules/nice-ui/AGENTS.md"]


def test_docs_stay_within_the_token_budget(tmp_path):
    # 14 Dec: up to 4 x 8,000 characters went into every frontend builder call (~8K tokens); now ~1,500 tokens
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": {"@acme/kit": "1"}}))
    _lib(tmp_path, "@acme/kit", {"llms.txt": "g" * 2500, "agents/components/Button.md": "b" * 3000,
                                 "agents/components/Dialog.md": "d" * 1000, "agents/components/Table.md": "t" * 400})
    got = ui_libs.docs(tmp_path, "a button, a dialog and a table")
    names = [g.rsplit("/", 1)[-1] for g in got]
    assert names == ["llms.txt", "Button.md", "Table.md"]            # Dialog no longer fits: skipped, Table still does
    assert sum((tmp_path / g).stat().st_size for g in got) <= ui_libs.BUDGET


def test_nothing_installed_means_nothing_added(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": {"@acme/kit": "1"}}))
    assert ui_libs.find(tmp_path) == [] and ui_libs.card([]) == ""


def test_style_card_follows_the_apps_own_library(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": {"react": "19", "bootstrap": "5"}}))
    card = ui_libs.style_card(tmp_path, "React")
    assert "Bootstrap 5" in card and "Factory UI" not in card
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": {"vue": "3", "vuetify": "3"}}))
    assert "Vuetify" in ui_libs.style_card(tmp_path)
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": {"react": "19", "class-variance-authority": "1"},
                                                       "devDependencies": {"tailwindcss": "4"}}))
    (tmp_path / "components.json").write_text("{}")
    assert "shadcn/ui" in ui_libs.style_card(tmp_path) and "Tailwind CSS (" not in ui_libs.style_card(tmp_path)


def test_bare_app_gets_nothing_until_factory_ui_is_installed(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": {"vue": "3"}}))
    assert ui_libs.style_card(tmp_path) == ""
    assert ui_libs.install_design_system(tmp_path, "vue") == ["src/ui/factory-ui.css", "src/ui/ui.ts"]
    card = ui_libs.style_card(tmp_path, "Vue")
    assert card.startswith("Factory UI") and "UiPageHeader" in card and "{WRAPPERS}" not in card
    assert ui_libs.install_design_system(tmp_path, "vue") == []          # never overwrites


def test_every_framework_has_its_wrappers_and_cards_stay_small():
    for fw in ("react", "vue", "angular", "vanilla"):
        for src, _ in ui_libs.FRAMEWORK_FILES[fw]:
            assert (ui_libs.DS / src).is_file()
    for card in (ui_libs.DS / "cards").glob("*.md"):
        assert len(card.read_text(encoding="utf-8")) < 900, card.name
    assert ui_libs.framework_of("@angular/core") == "angular" and ui_libs.framework_of("static html") == "vanilla"

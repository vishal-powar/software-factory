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
    assert [g.rsplit("/", 1)[-1] for g in got[1:]] == ["Button.md", "Dialog.md", "Page.md", "Grid.md"]
    assert '"@acme/kit"' in ui_libs.card(libs) and "no other UI kit" in ui_libs.card(libs)


def test_ui_keyword_library_and_size_cap(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": {"nice-ui": "1", "big-ui": "1"}}))
    _lib(tmp_path, "nice-ui", {"AGENTS.md": "use Box"}, {"keywords": ["react", "design-system"]})
    _lib(tmp_path, "big-ui", {"llms.txt": "x" * (ui_libs.MAX_FILE + 1)}, {"keywords": ["ui"]})
    assert ui_libs.docs(tmp_path, "anything") == ["node_modules/nice-ui/AGENTS.md"]


def test_nothing_installed_means_nothing_added(tmp_path):
    (tmp_path / "package.json").write_text(json.dumps({"dependencies": {"@acme/kit": "1"}}))
    assert ui_libs.find(tmp_path) == [] and ui_libs.card([]) == ""


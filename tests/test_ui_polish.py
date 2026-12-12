"""Base styles for unstyled frontends (core/ui_polish.py)."""


def test_bare_react_app_gets_base_styles_and_styled_apps_do_not(tmp_path):
    from core import ui_polish
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "main.jsx").write_text("import React from 'react';\n")
    assert ui_polish.needs_base_styles(tmp_path, {"react"})[0]
    assert not ui_polish.needs_base_styles(tmp_path, {"react", "@mui/material"})[0]   # their look wins
    assert not ui_polish.needs_base_styles(tmp_path, {"react", "tailwindcss"})[0]
    ok, what = ui_polish.apply(tmp_path, {"framework": "react"})
    assert ok and (tmp_path / "src" / "factory-base.css").exists()
    assert (tmp_path / "src" / "main.jsx").read_text().startswith("import './factory-base.css';")
    (tmp_path / "src" / "app.css").write_text("x" * 2000)
    assert not ui_polish.needs_base_styles(tmp_path, {"react"})[0]                          # has its own CSS


def test_angular_imports_it_in_styles_css(tmp_path):
    from core import ui_polish
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "styles.css").write_text("/* global */\n")
    ok, _ = ui_polish.apply(tmp_path, {"framework": "Angular"})
    assert ok and (tmp_path / "src" / "styles.css").read_text().startswith('@import "./factory-base.css";')

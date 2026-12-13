import json
from types import SimpleNamespace

from core import design, ui_checks


class _Log:
    def __init__(self):
        self.events = []

    def emit(self, kind, **kw):
        self.events.append((kind, kw))


def _sup(tmp_path, tasks, existing=False):
    rd = tmp_path / "run"
    rd.mkdir()
    (rd / "requirements.json").write_text(json.dumps({"summary": "Track orders", "criteria": [
        {"id": "AC-1", "text": "A user sees all orders in a table"}]}))
    sup = SimpleNamespace(rd=rd, existing_repo=existing, log=_Log(), state=SimpleNamespace(tasks=tasks, extra={}),
                          read_json=lambda n: json.loads((rd / n).read_text()))
    sup.blueprint = lambda: SimpleNamespace(app_type="crud-dashboard")
    sup.doc = lambda name, text, phase: (rd / "docs" / name).write_text(text, encoding="utf-8")
    return sup


def test_design_brief_is_written_for_frontend_plans_and_goes_to_the_builder(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_MOCK_LLM", "1")
    t = SimpleNamespace(id=1, part="frontend", title="Orders page", files=["src/App.tsx"])
    sup = _sup(tmp_path, [t])
    d = design.make(sup)
    assert d["screens"] and (sup.rd / "docs" / "design.md").is_file()
    text = design.text_for(sup.rd)
    assert text.startswith("DESIGN BRIEF") and "POLISH BAR" in text and len(text) < 2600


def test_no_frontend_no_brief_but_polish_bar_still_applies(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_MOCK_LLM", "1")
    sup = _sup(tmp_path, [SimpleNamespace(id=1, part="backend", title="API", files=[])])
    assert design.make(sup) == {}
    assert design.text_for(sup.rd).startswith("POLISH BAR")


def test_a_failed_design_call_never_stops_the_run(tmp_path, monkeypatch):
    import agents.base
    monkeypatch.setattr(agents.base, "run_agent", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no model")))
    sup = _sup(tmp_path, [SimpleNamespace(id=1, part="frontend", title="UI", files=[])])
    assert design.make(sup) == {}
    assert any("design brief skipped" in kw.get("what", "") for _, kw in sup.log.events)


def test_static_ui_checks_find_the_usual_slips_outside_the_library(tmp_path):
    (tmp_path / "src" / "ui").mkdir(parents=True)
    (tmp_path / "src" / "ui" / "factory-ui.css").write_text(".x { color: #fff; width: 900px }")   # library: skipped
    (tmp_path / "src" / "App.tsx").write_text(
        'export const A = () => <div style={{color: "#ff0000"}}>\n<img src="a.png">\n'
        '<button><svg/></button>\n<p>Lorem ipsum</p></div>;\n')
    (tmp_path / "src" / "main.ts").write_text('document.querySelector("#app")\n')        # an id, not a colour
    rules = {f["rule"] for f in ui_checks.static(tmp_path)}
    assert rules == {"inline-style", "raw-colour", "img-alt", "icon-button", "placeholder"}
    found = ui_checks.problems(ui_checks.static(tmp_path), {"views": {"phone": {"overflow": True, "width": 420}}})
    assert any("wider than the screen" in p for p in found)


def test_browser_check_reports_instead_of_failing_without_playwright(tmp_path, monkeypatch):
    import builtins
    real = builtins.__import__
    monkeypatch.setattr(builtins, "__import__", lambda n, *a, **k: (_ for _ in ()).throw(ImportError(n))
                        if n.startswith("playwright") else real(n, *a, **k))
    r = ui_checks.browser("http://127.0.0.1:1", tmp_path)
    assert r["ran"] is False and "Playwright" in r["why"]


def test_trail_has_a_look_and_feel_section(tmp_path):
    from core import trail
    sup = _sup(tmp_path, [])
    (sup.rd / "docs").mkdir(exist_ok=True)
    (sup.rd / "docs" / "design.md").write_text("# Design brief\n")
    sup.state.extra["ui_library"] = "tailwind"
    ev = [{"type": "ui_check", "data": {"problems": ["image without alt text (1x)"], "browser": False,
                                        "why": "Playwright is not installed"}}]
    text = "\n".join(trail.look_section(sup, ev))
    assert "## Look and feel" in text and "**tailwind**" in text and "design.md" in text
    assert "image without alt text" in text and "browser check not run" in text
    (tmp_path / "x").mkdir()
    assert trail.look_section(_sup(tmp_path / "x", []), []) == []

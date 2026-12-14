import threading
from types import SimpleNamespace

import core.supervisor as sv


def _run(monkeypatch, addons, options=None):
    started = []
    monkeypatch.setattr(sv, "config", lambda name: {"addons": addons} if name == "factory" else {})
    fake = SimpleNamespace(start=lambda *a, **k: started.append(a))
    monkeypatch.setattr("importlib.import_module", lambda mod: fake)
    me = SimpleNamespace(rd="rd", state=SimpleNamespace(extra={"repo": "r"}), log=SimpleNamespace(emit=lambda *a, **k: None),
                         _options=lambda: dict(options or {}))
    sv.Supervisor._start_addons(me, threading.Event())
    return started


def test_the_issues_addon_is_off_by_default(monkeypatch):
    # it turns every open issue into a change request and comments on GitHub: only when asked (14 Dec)
    assert _run(monkeypatch, {}) == []


def test_issues_can_be_switched_on_in_the_config(monkeypatch):
    assert _run(monkeypatch, {"issues": True}) == [("rd", "r")]


def test_the_start_option_turns_it_on(monkeypatch):
    assert _run(monkeypatch, {}, {"issues": "yes"}) == [("rd", "r")]


def test_the_start_option_turns_it_off_over_the_config(monkeypatch):
    assert _run(monkeypatch, {"issues": True}, {"issues": "no"}) == []

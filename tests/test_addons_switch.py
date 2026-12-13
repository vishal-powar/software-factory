import threading
from types import SimpleNamespace

import core.supervisor as sv


def _run(monkeypatch, addons):
    started = []
    monkeypatch.setattr(sv, "config", lambda name: {"addons": addons} if name == "factory" else {})
    fake = SimpleNamespace(start=lambda *a, **k: started.append(a))
    monkeypatch.setattr("importlib.import_module", lambda mod: fake)
    me = SimpleNamespace(rd="rd", state=SimpleNamespace(extra={"repo": "r"}), log=SimpleNamespace(emit=lambda *a, **k: None))
    sv.Supervisor._start_addons(me, threading.Event())
    return started


def test_the_issues_addon_starts_by_default(monkeypatch):
    assert _run(monkeypatch, {}) == [("rd", "r")]          # the Factory Floor reporter was removed (14 Dec)


def test_issues_can_be_switched_off(monkeypatch):
    assert _run(monkeypatch, {"issues": False}) == []

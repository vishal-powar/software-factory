"""Fixes from the gap review of 13 Dec (one section per plan item)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest


# ---------------------------------------------------------------- item 1: post-contest safe defaults
def test_push_only_when_asked():
    from core.supervisor import push_requested
    assert push_requested({"push": "yes"}) and push_requested({"push": "TRUE"}) and push_requested({"push": 1})
    assert not push_requested({}) and not push_requested({"push": "no"}) and not push_requested({"push": ""})


def test_target_branch_alone_does_not_push(tmp_path, monkeypatch):
    from core import supervisor
    rd = tmp_path / "r"
    rd.mkdir()
    sup = supervisor.Supervisor.__new__(supervisor.Supervisor)
    sup.rd = rd
    monkeypatch.setattr(supervisor, "config", lambda name: {"delivery": {"target_branch": "main"}})
    assert sup.target_branch() == "main"
    assert not sup.push_enabled()
    (rd / "options.json").write_text(json.dumps({"push": "yes"}), encoding="utf-8")
    assert sup.push_enabled()


def test_contest_config_is_safe_after_the_contest():
    from core.settings import config
    f = config("factory")
    assert not (f.get("delivery") or {}).get("target_branch")
    assert f["budgets"]["run_tokens"] <= 600000

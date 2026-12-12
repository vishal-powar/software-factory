"""Part A: the Start popup's Time budget is the run's real time budget (replaces budgets.run_minutes)."""
import os

os.environ["FACTORY_MOCK_LLM"] = "1"


def _run_minutes():
    from core.settings import config
    return config("factory")["budgets"]["run_minutes"]


def test_user_minutes_parsing_and_clamping():
    from core.blueprint import user_minutes
    assert user_minutes({"minutes": "150"}) == 150 and user_minutes({"minutes": 45}) == 45
    assert user_minutes({}) is None and user_minutes({"minutes": ""}) is None and user_minutes({"minutes": "abc"}) is None
    assert user_minutes({"minutes": "1500"}) == 240 and user_minutes({"minutes": "2"}) == 10
    assert user_minutes(None) is None


def test_time_budget_replaces_run_minutes_higher_or_lower():
    from core.supervisor import Supervisor, create_run
    rm = _run_minutes()
    higher = Supervisor(create_run("x", None, options={"minutes": str(rm + 40)})).guard.time_left() / 60
    assert rm + 39 < higher <= rm + 40
    lower = Supervisor(create_run("x", None, options={"minutes": "30"})).guard.time_left() / 60
    assert 29 < lower <= 30
    default = Supervisor(create_run("x", None)).guard.time_left() / 60
    assert rm - 1 < default <= rm


def test_ai_budget_only_lowers_but_user_budget_can_raise():
    from core.blueprint import resolve
    rm = _run_minutes()
    ai = {"app_name": "app", "parts": [{"role": "backend", "stack": "python-fastapi"}], "budgets": {"minutes": 500}}
    assert resolve(ai, {}, app_name="app")[0].budgets.minutes == rm
    assert resolve(ai, {}, app_name="app", user_minutes=rm + 40)[0].budgets.minutes == rm + 40


def test_api_state_reports_the_runs_time_budget():
    from fastapi.testclient import TestClient

    from control.api import app
    from core.supervisor import create_run
    c = TestClient(app)
    with_budget = create_run("x", None, options={"minutes": "150"})
    assert c.get(f"/api/state?run={with_budget}").json()["budget_minutes"] == 150
    without = create_run("x", None)
    assert c.get(f"/api/state?run={without}").json()["budget_minutes"] is None

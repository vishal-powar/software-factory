"""The dashboard's /api/* adapter answers in the shapes ui/themes/default/dashboard.js reads."""
import pytest
import os

os.environ["FACTORY_MOCK_LLM"] = "1"

from fastapi.testclient import TestClient  # noqa: E402

from control.api import app  # noqa: E402
from core.supervisor import Supervisor, create_run  # noqa: E402


@pytest.mark.slow    # a whole mock factory run (~1-2 min)
def test_dashboard_endpoints_after_a_mock_run():
    rid = create_run("Build a todo API", {"auth": "mock"})
    Supervisor(rid).run()
    c = TestClient(app)
    assert c.get("/").status_code == 200                      # the screen
    assert c.get("/docs").status_code == 200                  # FastAPI's API page stays
    cfg = c.get("/api/config").json()
    assert {"phases", "budgets", "chains", "team_display", "catalog"} <= cfg.keys()
    assert any(c["id"] == "python-fastapi" and c["ready"] for c in cfg["catalog"])
    s = c.get("/api/state", params={"run": rid}).json()
    assert s["run"] == rid and len(s["tasks"]) == 3 and s["overrides"] == 1 and s["interventions"] == 0
    for key in ("usage", "last_tests", "baseline", "status_text", "analysis", "questions"):
        assert key in s
    ev = c.get("/api/events", params={"run": rid, "since": 0}).json()
    types = {e["type"] for e in ev["events"]}
    assert {"station", "llm_call", "plan", "analysis", "finished", "option"} <= types
    assert ev["next"] >= max(e["idx"] for e in ev["events"])
    m = c.get("/api/metrics", params={"run": rid}).json()
    assert m["by_role"] and m["timeline"] and "station_seconds" in m
    t = c.get("/api/task/1", params={"run": rid}).json()
    assert t["task"]["id"] == 1 and "attempts" in t
    assert any(r["run"] == rid for r in c.get("/api/runs").json()["runs"])
    assert c.post("/api/answer", json={"text": "x"}).json()["ok"] is False   # no open question


@pytest.mark.slow    # a whole mock factory run (~1-2 min)
def test_themes_status_report_and_app_endpoints():
    c = TestClient(app)
    assert c.get("/").status_code == 200 and c.get("/?theme=starter").status_code == 200
    assert c.get("/?theme=../../config").status_code == 404           # no escaping the themes folder
    assert "default" in c.get("/api/themes").json()["themes"]
    rid = create_run("Build a todo API", None)
    Supervisor(rid).run()
    st = c.get(f"/api/status?run={rid}").json()
    assert st["text"].startswith("# status · team") and "tests: " in st["text"]
    rep = c.get(f"/api/report?run={rid}").json()
    assert "Scorecard" in rep["markdown"] and rep["print_url"].startswith("/report")
    assert c.get(rep["print_url"]).status_code == 200
    c.post(f"/api/app/stop?run={rid}")


@pytest.mark.slow    # a whole mock factory run (~1-2 min)
def test_run_app_gives_the_api_docs_url_of_a_backend():
    """An API-only app has nothing at "/": "Run app" opens its docs page, which the stack profile names."""
    rid = create_run("Build a todo API", None)
    Supervisor(rid).run()
    c = TestClient(app)
    try:
        started = c.post(f"/api/app/start?run={rid}").json()
        assert started["ok"]
        part = started["parts"][0]
        assert part["part"] == "backend" and part["docs_url"] == part["url"] + "/docs"
        live = c.get(f"/api/app?run={rid}").json()["parts"][0]
        assert live["running"] and live["docs_url"] == part["docs_url"]
    finally:
        c.post(f"/api/app/stop?run={rid}")
    assert c.get(f"/api/app?run={rid}").json()["parts"] == []


def test_start_is_refused_while_a_run_is_going():
    import time

    from core.supervisor import run_dir_for
    c = TestClient(app)
    rid = create_run("Build a todo API", None)
    hb = run_dir_for(rid) / "heartbeat"
    hb.write_text(str(time.time()), encoding="utf-8")       # looks alive to the control screen
    try:
        r = c.post("/api/start", json={"problem": "Another app", "repo": "", "options": {}}).json()
        assert not r["ok"] and rid in r["error"]
    finally:
        hb.unlink()

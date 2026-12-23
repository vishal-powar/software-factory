"""Part B: Settings from the control screen (config/ui-overrides.yaml merged on top of factory/agents.yaml)."""
import hashlib
import os

import pytest

os.environ["FACTORY_MOCK_LLM"] = "1"


@pytest.fixture(autouse=True)
def overrides(tmp_path, monkeypatch):
    from core.settings import config
    monkeypatch.setenv("FACTORY_UI_OVERRIDES", str(tmp_path / "ui-overrides.yaml"))
    config.cache_clear()
    yield tmp_path / "ui-overrides.yaml"
    config.cache_clear()


def _sha(name):
    from core.settings import ROOT
    return hashlib.sha256((ROOT / "config" / name).read_bytes()).hexdigest()


def test_overrides_merge_into_factory_and_agents_only(overrides):
    from core.settings import config
    overrides.write_text("factory:\n  budgets: {task_attempts: 5}\nagents:\n  builder: {max_output_tokens: 3000}\n"
                         "models:\n  chains: {}\n")
    config.cache_clear()
    assert config("factory")["budgets"]["task_attempts"] == 5
    assert config("factory")["budgets"]["run_minutes"] > 0                 # other keys kept
    assert config("agents")["builder"]["max_output_tokens"] == 3000
    assert config("models")["chains"]                                        # models.yaml not overridable


def test_get_lists_only_whitelisted_fields():
    from fastapi.testclient import TestClient

    from control.api import app
    p = TestClient(app).get("/api/settings").json()
    paths = {f["path"] for f in p["fields"]}
    assert "factory.budgets.task_attempts" in paths and "agents.builder.edit_format" in paths
    assert not any(x.startswith(("factory.paths", "factory.phases", "factory.control.port", "factory.price"))
                   for x in paths)
    f = next(f for f in p["fields"] if f["path"] == "factory.budgets.task_attempts")
    assert f["value"] == f["default"] and f["changed"] is False


def test_put_validates_everything_and_saves_all_or_nothing(overrides):
    from fastapi.testclient import TestClient

    from control.api import app
    c = TestClient(app)
    before = (_sha("factory.yaml"), _sha("agents.yaml"))
    bad = c.put("/api/settings", json={"changes": {"factory.budgets.task_attempts": 4,
                                                    "factory.paths.runs": "x",
                                                    "factory.budgets.max_tasks": 99,
                                                    "factory.quality.review.ai": "loud"}})
    assert bad.status_code == 422
    errors = bad.json()["detail"]["errors"]
    assert set(errors) == {"factory.paths.runs", "factory.budgets.max_tasks", "factory.quality.review.ai"}
    assert not overrides.exists()                                            # nothing saved
    ok = c.put("/api/settings", json={"changes": {"factory.budgets.task_attempts": 5,
                                                   "agents.builder.temperature": 0.3}}).json()
    f = next(x for x in ok["fields"] if x["path"] == "factory.budgets.task_attempts")
    assert f["value"] == 5 and f["changed"] and ok["changed"] == 2
    from core.settings import config
    assert config("factory")["budgets"]["task_attempts"] == 5                # cache was cleared
    # back to the file value -> override removed
    default = f["default"]
    again = c.put("/api/settings", json={"changes": {"factory.budgets.task_attempts": default}}).json()
    assert not next(x for x in again["fields"] if x["path"] == "factory.budgets.task_attempts")["changed"]
    c.delete("/api/settings", params={"path": "agents.builder.temperature"})
    assert c.get("/api/settings").json()["changed"] == 0 and not overrides.exists()
    c.put("/api/settings", json={"changes": {"factory.budgets.max_tasks": 4}})
    c.delete("/api/settings")
    assert c.get("/api/settings").json()["changed"] == 0
    assert (_sha("factory.yaml"), _sha("agents.yaml")) == before             # base files untouched


@pytest.mark.slow    # a whole mock factory run (~1-2 min)
def test_a_run_records_its_settings_as_input(overrides):
    import yaml
    from fastapi.testclient import TestClient

    from control.api import app
    from core.events import read_events
    from core.metrics import compute
    from core.supervisor import Supervisor, create_run, run_dir_for
    TestClient(app).put("/api/settings", json={"changes": {"factory.budgets.task_attempts": 4}})
    rid = create_run("Build a todo API", None)
    Supervisor(rid).run()
    rd = run_dir_for(rid)
    ev = [e for e in read_events(rd) if e["type"] == "run_option" and e["data"]["key"].startswith("settings.")]
    assert [(e["data"]["key"], e["data"]["value"]) for e in ev] == [("settings.factory.budgets.task_attempts", 4)]
    used = yaml.safe_load((rd / "settings_used.yaml").read_text())
    assert used["factory.budgets.task_attempts"] == 4
    m = compute(read_events(rd))
    assert m["start_options"] >= 1 and m["human_interventions"] == 0


@pytest.mark.slow    # a whole mock factory run (~1-2 min)
def test_tries_per_task_setting_reaches_the_run(overrides):
    from fastapi.testclient import TestClient

    from control.api import app
    from core.supervisor import Supervisor, create_run
    TestClient(app).put("/api/settings", json={"changes": {"factory.budgets.task_attempts": 5}})
    rid = create_run("Build a todo API", None)
    sup = Supervisor(rid)
    sup.run()
    assert sup.blueprint().budgets.max_attempts == 5 and sup.guard.task_attempts == 5

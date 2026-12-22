"""Every test's runs and workspaces go to a temp folder, never into the repo's runs/ and workspaces/."""
import pytest


@pytest.fixture(autouse=True)
def _temp_run_folders(tmp_path_factory, monkeypatch):
    base = tmp_path_factory.mktemp("factory")
    monkeypatch.setenv("FACTORY_RUNS_DIR", str(base / "runs"))
    monkeypatch.setenv("FACTORY_WORKSPACES_DIR", str(base / "workspaces"))

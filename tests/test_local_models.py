import pytest

from core import local_models as lm
from core.settings import config


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setenv("FACTORY_LOCAL_CONFIG", str(tmp_path / "local.yaml"))
    monkeypatch.setenv("FACTORY_ENV_FILE", str(tmp_path / ".env"))
    (tmp_path / ".env").write_text("# my keys\nGITHUB_TOKEN=keepme\n")
    for v in ("GROQ_API_KEY", "GROQ_API_KEY_2", "GROQ_API_KEY_3", "GROQ_API_KEY_4", "OPENROUTER_API_KEY",
              "TOGETHER_API_KEY"):
        monkeypatch.delenv(v, raising=False)
    config.cache_clear()
    yield tmp_path
    config.cache_clear()


def test_keys_go_to_env_and_never_come_back(local):
    fams = {f["name"]: f for f in lm.providers()}
    assert {"groq", "openrouter"} <= set(fams) and not any(k["set"] for k in fams["openrouter"]["keys"])
    st = lm.add_key("openrouter", "sk-or-v1-abcdef123456")
    assert st == {"env": "OPENROUTER_API_KEY", "set": True, "last4": "3456"}
    text = (local / ".env").read_text()
    assert "OPENROUTER_API_KEY=sk-or-v1-abcdef123456" in text and "GITHUB_TOKEN=keepme" in text
    assert "abcdef123456" not in str(lm.payload())                       # only the last 4 ever leave
    lm.delete_key("OPENROUTER_API_KEY")
    assert "OPENROUTER_API_KEY" not in (local / ".env").read_text()


def test_extra_keys_join_the_chains_after_the_first_key(local):
    fam = next(f for f in lm.providers() if f["name"] == "groq")
    for k in fam["keys"]:                                                 # fill the slots the config already has
        lm.add_key("groq", "gsk_" + k["env"].lower() + "xxxx")
    st = lm.add_key("groq", "gsk_extra_key_value")
    assert st["env"].startswith("GROQ_API_KEY_") and st["set"]
    m = config("models")
    extra = next(n for n, p in m["providers"].items() if p.get("key_env") == st["env"])
    assert m["providers"][extra]["base_url"] == m["providers"]["groq"]["base_url"]
    coder = m["chains"]["coder"]
    first = next(e for e in coder if e.startswith("groq:"))
    assert coder.index(f"{extra}:{first.split(':', 1)[1]}") > coder.index(first)
    lm.delete_key(st["env"])
    assert extra not in config("models")["providers"]


def test_custom_provider_models_and_chains(local):
    with pytest.raises(ValueError):
        lm.add_provider("Bad Name", "https://x")
    lm.add_provider("together", "https://api.together.xyz/v1", "Together AI")
    lm.add_key("together", "tok_123456789")
    entry = lm.add_model("together", "meta/llama-4", tpm=6000, chain="review")
    m = config("models")
    assert entry in m["chains"]["review"] and m["limits"][entry] == {"tpm": 6000}
    assert lm.payload()["chain_changed"]["review"] is True
    with pytest.raises(ValueError):
        lm.set_chain("review", ["nope:model"])
    lm.delete_provider("together")
    m = config("models")
    assert "together" not in m["providers"] and not any(e.startswith("together:") for e in m["chains"]["review"])
    assert "TOGETHER_API_KEY" not in (local / ".env").read_text()
    with pytest.raises(ValueError):
        lm.delete_provider("groq")                                         # built-in ones stay


def test_bad_key_values_are_refused(local):
    for bad in ("", "a\nb", 'x"y', "z" * 401):
        with pytest.raises(ValueError):
            lm.add_key("openrouter", bad)


def test_endpoints_never_return_a_key_and_refuse_other_machines(local):
    from fastapi.testclient import TestClient

    from control.api import app
    c = TestClient(app)
    r = c.post("/api/providers/openrouter/keys", json={"value": "sk-or-secret-value-9876"})
    assert r.status_code == 200 and r.json() == {"env": "OPENROUTER_API_KEY", "set": True, "last4": "9876"}
    for url in ("/api/providers", "/api/settings"):
        assert "secret-value" not in c.get(url).text
    assert c.post("/api/providers/nope/keys", json={"value": "x" * 10}).status_code == 404
    assert c.put("/api/chains", json={"name": "review", "entries": ["bad"]}).status_code == 422
    assert c.delete("/api/keys/OPENROUTER_API_KEY").json() == {"ok": True}
    far = TestClient(app, client=("10.1.2.3", 5555))
    assert far.get("/api/providers").status_code == 403
    assert far.post("/api/providers/openrouter/keys", json={"value": "abcdefgh123"}).status_code == 403

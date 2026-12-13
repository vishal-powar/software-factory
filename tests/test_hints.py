from core import hints
from core.settings import config


def _coder():
    return config("models")["chains"]["coder"]


def test_a_hint_that_a_test_is_wrong_goes_to_the_test_doctor():
    assert hints.read("The test is wrong: the API is under /api")["test"]
    assert hints.read("fix the test, it calls /voyages without the prefix")["test"]
    assert hints.read("tests should use the helpers in test/helpers.ts")["test"]
    assert not hints.read("Put the button in the toolbar")["test"]


def test_a_hint_naming_a_model_picks_it_from_the_builders_chain():
    first = _coder()[-1]
    word = first.split(":", 1)[1].split("/")[-1]
    r = hints.read(f"try {word} for this one")
    assert r["model"] is not None and word in r["model"]
    unknown = hints.read("use model llama-9-mega please")
    assert unknown["model"] is None and unknown["model_word"] == "llama-9-mega"
    assert hints.read("use the existing helper")["model_word"] == ""

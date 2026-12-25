"""P1.7 (agents.builder.fullest_first): the model that gets the most complete prompt builds first; the chain's order
breaks ties. A small free model keeps the tasks it can take whole, a bigger one gets those it could take only trimmed."""
from agents import builder
from core import guards
from core.settings import config
from tests.test_budget import _repo, limits  # noqa: F401 - a fixture
from tests.test_size_dead_end import _build, fresh  # noqa: F401 - a fixture

DONE = ["Applied edit to x\nTokens: 3.0k sent, 200 received."]


def _first(monkeypatch, tmp_path, chain, on=True, **k):
    monkeypatch.setitem(config("agents")["builder"], "fullest_first", on)
    ok, _, called, _, log = _build(monkeypatch, tmp_path, chain, DONE, **k)
    assert ok
    return called[0].split("/")[-1], log


def test_the_model_that_takes_it_whole_goes_first(limits, fresh, monkeypatch, tmp_path):  # noqa: F811
    first, log = _first(monkeypatch, tmp_path, ["a:4k", "b:32k"])
    assert first == "32k" and any("fullest prompt" in str(e) for e in log.events)


def test_off_keeps_the_chain(limits, fresh, monkeypatch, tmp_path):  # noqa: F811
    first, log = _first(monkeypatch, tmp_path, ["a:4k", "b:32k"], on=False)
    assert first == "4k" and not any("fullest prompt" in str(e) for e in log.events)


def test_a_task_the_small_model_takes_whole_stays_with_it(limits, fresh, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setitem(guards.limits_of("x:4k"), "tpm", 12000)
    assert _first(monkeypatch, tmp_path, ["a:4k", "b:32k"])[0] == "4k"


def test_a_bigger_models_prompt_does_not_make_the_small_one_look_busy(limits, fresh, monkeypatch):  # noqa: F811
    guards.record("a:8k", 1000)
    assert guards.order_by_room(["a:8k", "b:8k"], {"a:8k": 5000, "b:8k": 20000}) == ["a:8k", "b:8k"]
    assert guards.order_by_room(["a:8k", "b:8k"], {"a:8k": 7500, "b:8k": 5000}) == ["b:8k", "a:8k"]


def _busy(monkeypatch, *names):
    monkeypatch.setattr(guards, "wait_needed", lambda e, est, t: 30.0 if e in names else 0.0)


def test_a_busy_model_never_passes_a_free_one(limits, monkeypatch):  # noqa: F811
    sizes = {"a:4k": 1, "b:8k": 1, "c:none": 1}
    _busy(monkeypatch, "b:8k")
    assert guards.fullest_first(["a:4k", "b:8k"], {"a:4k": (0, 1), "b:8k": (0, 0)}, sizes) == ["a:4k", "b:8k"]
    # practice run 7d88: a slow shared model listed last must not pass busy ones that get the same prompt
    same = {"b:8k": (0, 0), "c:none": (0, 0)}
    assert guards.fullest_first(["b:8k", "c:none"], same, sizes) == ["b:8k", "c:none"]
    _busy(monkeypatch, "a:4k", "b:8k")
    assert guards.fullest_first(["a:4k", "b:8k"], {"a:4k": (0, 1), "b:8k": (0, 0)}, sizes) == ["b:8k", "a:4k"]


def _missing(tmp_path, sections, own, reads, names, first):
    spec = {"max_output_tokens": 1000, "context_first": first}
    return [builder.plan_prompt(tmp_path, {"id": 1, "title": "Add a tab"}, [], sections, "error " * 900, own, reads, e, spec,
                                512)["missing"] for e in names]


def test_what_is_missing_is_ranked_by_what_matters_most(limits, tmp_path):  # noqa: F811
    small, big, unlimited = _missing(tmp_path, *_repo(tmp_path, page_kb=1), ["x:4k", "x:32k", "x:none"], False)
    assert big == unlimited < small and not any(big)


def test_required_context_that_is_cut_counts_most(limits, tmp_path):  # noqa: F811
    sections, own, reads = _repo(tmp_path, page_kb=1)
    sections[1] = ("API contract", "line of the contract\n" * 600)
    small, big = _missing(tmp_path, sections, own, reads, ["x:8k", "x:32k"], True)
    assert small[0] and not big[0] and big < small

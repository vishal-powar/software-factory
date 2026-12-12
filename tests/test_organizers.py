"""The organizers' layer: config/contest.yaml, organizers/rules.yaml, organizers/skills/*.md ADD to ours."""

import pytest

from core.settings import ROOT, config


@pytest.fixture
def org_files():
    """Write organizer files into the repo for a test, then restore the originals."""
    saved = {}
    paths = [ROOT / "config" / "contest.yaml", ROOT / "organizers" / "rules.yaml",
             ROOT / "organizers" / "skills" / "all.md", ROOT / "organizers" / "skills" / "builder.md"]
    for p in paths:
        saved[p] = p.read_bytes() if p.exists() else None
    yield
    for p, data in saved.items():
        if data is None:
            p.unlink(missing_ok=True)
        else:
            p.write_bytes(data)
    config.cache_clear()


def test_contest_yaml_merges_on_top_of_models_factory_agents(org_files):
    (ROOT / "config" / "contest.yaml").write_text(
        "models:\n  chains:\n    coder: ['event:big-coder', 'groq:qwen/qwen3.8-27b']\n"
        "factory:\n  budgets: {task_attempts: 4}\nagents:\n  builder: {max_output_tokens: 1800}\n")
    config.cache_clear()
    assert config("models")["chains"]["coder"][0] == "event:big-coder"
    assert config("models")["chains"]["planner"]                      # untouched chains stay
    assert config("factory")["budgets"]["task_attempts"] == 4 and config("factory")["budgets"]["run_minutes"]
    assert config("agents")["builder"]["max_output_tokens"] == 1800 and config("agents")["builder"]["engine"]


def test_organizer_rules_add_on_top_and_replace_same_id(org_files):
    from core.review import load_rules
    ours = {r["id"] for r in load_rules()}
    (ROOT / "organizers" / "rules.yaml").write_text(
        "- id: ORG-01\n  rule: no var\n  severity: major\n  check: {type: regex, pattern: '\\bvar\\b'}\n"
        "- id: SF-CLEAN-02\n  rule: no console.log at all\n  severity: blocker\n"
        "  check: {type: regex, pattern: 'console\\.log'}\n")
    rules = {r["id"]: r for r in load_rules()}
    assert ours <= set(rules) and "ORG-01" in rules                   # ours all still there, theirs added
    assert rules["SF-CLEAN-02"]["severity"] == "blocker"              # same id: theirs replaces ours


def test_organizer_skills_are_added_after_our_playbooks(org_files):
    from agents.base import playbook
    before = playbook("builder")
    assert "ORGANIZERS" not in before                                  # templates are ignored
    (ROOT / "organizers" / "skills" / "all.md").write_text("Use 2-space indentation.")
    (ROOT / "organizers" / "skills" / "builder.md").write_text("Prefer async/await.")
    book = playbook("builder")
    assert book.startswith(before.split("\n")[0])                      # our constitution first
    assert book.index("CONSTITUTION") < book.index("ORGANIZERS") < book.index("2-space") < book.index("async/await")
    assert "Prefer async/await" not in playbook("planner")             # per-agent file only for that agent

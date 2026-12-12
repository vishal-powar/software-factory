"""Shared machinery for every AI agent.

run_agent(name, variables, ...) does:
1. reads the agent's entry in config/agents.yaml;
2. fills its prompt file (llm/prompts/<prompt>) with {variables};
3. calls the gateway with the agent's model chain, asking for JSON;
4. parses and validates the JSON against llm/schemas/<output_schema>;
5. on invalid JSON, sends the error back to the model and retries (max_retries).

Weak free models often wrap JSON in prose or ``` fences; extract_json() handles that.
"""
from __future__ import annotations

import json

from core.events import EventLog
from core.settings import ROOT, config
from llm.gateway import call_model, extract_json


class AgentFailed(RuntimeError):
    pass


def _schema(name: str | None) -> dict | None:
    if not name:
        return None
    return json.loads((ROOT / "llm" / "schemas" / name).read_text(encoding="utf-8"))


def validate(obj: dict, schema: dict | None) -> list[str]:
    """Small validator: required keys and basic types, enough to catch weak-model mistakes."""
    if not schema:
        return []
    problems = []
    for key in schema.get("required", []):
        if key not in obj:
            problems.append(f"missing key '{key}'")
    types = {"string": str, "array": list, "object": dict, "boolean": bool, "integer": int}
    for key, spec in schema.get("properties", {}).items():
        t = types.get(spec.get("type"))
        if key in obj and t and not isinstance(obj[key], t):
            problems.append(f"'{key}' should be {spec['type']}")
        if key in obj and spec.get("type") == "array" and spec.get("minItems") and len(obj[key]) < spec["minItems"]:
            problems.append(f"'{key}' needs at least {spec['minItems']} items")
    return problems


def render(template: str, variables: dict) -> str:
    out = template
    for k, v in variables.items():
        out = out.replace("{" + k + "}", v if isinstance(v, str) else json.dumps(v, indent=2))
    return out


def playbook(name: str) -> str:
    """The factory constitution + this agent's playbook (standards/skills/agents/), as one short text."""
    d = ROOT / "standards" / "skills" / "agents"
    parts = [p.read_text(encoding="utf-8").strip() for p in (d / "constitution.md", d / f"{name}.md") if p.exists()]
    # organizers' guidelines ADD to ours (organizers/README.md): all.md for every agent, <agent>.md for one
    o = ROOT / "organizers" / "skills"
    extra = [p.read_text(encoding="utf-8").strip() for p in (o / "all.md", o / f"{name}.md") if p.exists()]
    extra = [x for x in extra if x and not x.startswith("<!--")]
    if extra:
        parts.append("ORGANIZERS' GUIDELINES (follow them too; on a conflict with the constitution, the "
                     "constitution's rule 1 (existing code and tests) still wins):\n" + "\n\n".join(extra))
    return "\n\n".join(parts)


def run_agent(name: str, variables: dict, *, log: EventLog, phase: str, task: int | None = None) -> dict:
    spec = config("agents")[name]
    prompt = render((ROOT / "llm" / "prompts" / spec["prompt"]).read_text(encoding="utf-8"), variables)
    schema = _schema(spec.get("output_schema"))
    book = playbook(name)
    messages = ([{"role": "system", "content": book}] if book else []) + [{"role": "user", "content": prompt}]
    last = ""
    for attempt in range(spec.get("max_retries", 2) + 1):
        text = call_model(spec["model_chain"], messages, log=log, agent=name, phase=phase, task=task,
                          temperature=spec.get("temperature", 0.1), json_mode=True)
        try:
            obj = extract_json(text)
            problems = validate(obj, schema)
            if not problems:
                return obj
            last = "; ".join(problems)
        except (ValueError, json.JSONDecodeError) as e:
            last = str(e)
        log.emit("retry", phase=phase, task=task, agent=name, attempt=attempt + 1, why=f"invalid JSON: {last}"[:300])
        messages = messages + [
            {"role": "assistant", "content": text[:4000]},
            {"role": "user", "content": f"Your reply was invalid: {last}. Reply again with ONLY the JSON object."},
        ]
    raise AgentFailed(f"{name}: no valid JSON after retries ({last})")

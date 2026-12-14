"""Settings the control screen may change (config/factory.yaml + config/agents.yaml, nothing else).

Changes are stored in config/ui-overrides.yaml and merged on top by core.settings.config(); the base YAML files are
never edited. A run is its own process, so a saved change applies from the NEXT run (a run already going keeps its
settings). When a run starts, every active override is logged as a run_option (input, not an intervention) and the
effective values go to runs/<id>/settings_used.yaml.

Only the whitelisted fields below can be read or written through the API; values are checked here, server-side.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import yaml

from core.settings import base_config, config, deep_merge, overrides_path

AGENTS = ["requirements", "architect", "planner", "test_writer", "builder", "fixer", "reviewer", "change_request"]


def _chains() -> list[str]:
    return list((config("models").get("chains") or {}).keys())


def _ready_stacks(kind: str) -> list[str]:
    try:
        cat = yaml.safe_load((Path(__file__).resolve().parent.parent / "stacks" / "catalog.yaml").read_text(
            encoding="utf-8")) or {}
    except OSError:
        return []
    items = cat.get("stacks", cat) if isinstance(cat, dict) else cat
    out = []
    for s in (items if isinstance(items, list) else []):
        if s.get("kind") == kind and s.get("status", "ready") == "ready":
            out.append(s["id"])
    return out


def fields() -> list[dict]:
    """The whitelist: path, label, hint, type, limits."""
    f = [
        # ---- factory
        {"path": "factory.budgets.run_minutes", "label": "Run time limit (minutes)", "type": "int", "min": 10,
         "max": 240, "hint": "Default limit of a run; a Time budget given at Start replaces it for that run."},
        {"path": "factory.budgets.reserve_minutes", "label": "Reserve at the end (minutes)", "type": "int", "min": 0,
         "max": 30, "hint": "No new task or attempt starts this close to the end: time for the app check and report."},
        {"path": "factory.budgets.task_attempts", "label": "Tries per task", "type": "int", "min": 1, "max": 5,
         "hint": "Build attempts per task before it is marked partial or stuck."},
        {"path": "factory.budgets.run_tokens", "label": "Token budget per run", "type": "int", "min": 50000,
         "max": 2000000, "hint": "No new task starts after this many tokens."},
        {"path": "factory.budgets.task_tokens", "label": "Token cap per task", "type": "int", "min": 5000,
         "max": 200000, "hint": "A task stops retrying after this many tokens."},
        {"path": "factory.budgets.max_tasks", "label": "Max tasks in a plan", "type": "int", "min": 1, "max": 12,
         "hint": "Fewer, bigger tasks save tokens."},
        {"path": "factory.budgets.same_error_limit", "label": "Same error = loop after", "type": "int", "min": 1,
         "max": 5, "hint": "The same failure this many times in a task stops its retries."},
        {"path": "factory.quality.min_line_coverage", "label": "Min line coverage (%)", "type": "int", "min": 0,
         "max": 100, "hint": "Reported only."},
        {"path": "factory.quality.ui_base_styles", "label": "UI base styles", "type": "choice",
         "choices": ["auto", "off"], "hint": "A frontend with no styling of its own gets a neutral stylesheet."},
        {"path": "factory.quality.ui_library", "label": "UI library for new apps", "type": "choice",
         "choices": ["factory", "tailwind", "bootstrap", "shadcn"],
         "hint": "factory = the Factory UI design system; tailwind/bootstrap add that library on top; shadcn = "
                 "shadcn/ui + Tailwind (React only). Existing apps keep their own look."},
        {"path": "factory.quality.design_step", "label": "Design brief for frontends", "type": "bool",
         "hint": "One call after the plan writes the look, screens and layout; every frontend builder call follows it."},
        {"path": "factory.quality.review.rules", "label": "Rule checks (code standards)", "type": "bool",
         "hint": "Free checks from standards/rules.yaml on every passing attempt."},
        {"path": "factory.quality.review.ai", "label": "AI review", "type": "choice",
         "choices": ["off", "advisory", "blocking"], "hint": "One model review per task (~4K tokens)."},
        {"path": "factory.human_help.mode", "label": "Ask a person when stuck", "type": "choice",
         "choices": ["off", "on_stuck"], "hint": "Before a task ends partial/stuck, ask for a hint on this screen. "
         "Each answer counts as a human intervention."},
        {"path": "factory.human_help.wait_seconds", "label": "Wait for an answer (seconds)", "type": "int",
         "min": 30, "max": 900, "hint": "No answer in time: the factory carries on alone."},
        {"path": "factory.human_help.max_per_run", "label": "Questions per run (max)", "type": "int", "min": 1,
         "max": 5, "hint": "Limits interventions and waiting."},
        {"path": "factory.defaults.backend_stack", "label": "Default backend stack", "type": "choice",
         "choices": _ready_stacks("backend") or None, "hint": "New apps, when the problem does not say."},
        {"path": "factory.defaults.frontend_stack", "label": "Default frontend stack", "type": "choice",
         "choices": (_ready_stacks("frontend") or []) + ["none"], "hint": "New apps, when the problem does not say."},
        {"path": "factory.defaults.auth", "label": "Default sign-in", "type": "choice",
         "choices": ["mock", "oidc", "none"], "hint": "New apps, when the problem does not say."},
        {"path": "factory.defaults.push", "label": "Push by default", "type": "bool",
         "hint": "Preselects \"Push branch at the end\" on the start form. Off: runs push only when you choose it."},
        {"path": "factory.addons.issues", "label": "GitHub issues as change requests", "type": "bool",
         "hint": "Default for the start form's switch. On: every open issue on the run's GitHub repo becomes a change "
                 "request and gets a comment (needs a GitHub login)."},
        {"path": "factory.control.team_display", "label": "Team name", "type": "text", "min": 1, "max": 40,
         "hint": "Shown on the control screen and in the report."},
    ]
    for a in AGENTS:
        f += [
            {"path": f"agents.{a}.model_chain", "label": "Model chain", "type": "choice", "choices": _chains(),
             "hint": "Which models (config/models.yaml), tried in order.", "agent": a},
            {"path": f"agents.{a}.temperature", "label": "Temperature", "type": "float", "min": 0, "max": 1,
             "hint": "Lower = more predictable.", "agent": a},
            {"path": f"agents.{a}.max_retries", "label": "Retries on a bad answer", "type": "int", "min": 0, "max": 5,
             "hint": "When the reply is not valid JSON.", "agent": a},
        ]
    f += [
        {"path": "agents.builder.map_tokens", "label": "Repo map (new apps)", "type": "int", "min": 0, "max": 8192,
         "hint": "Tokens of code overview Aider sends.", "agent": "builder"},
        {"path": "agents.builder.map_tokens_existing", "label": "Repo map (existing repos)", "type": "int", "min": 0,
         "max": 8192, "hint": "Keep low on Groq's free 8K tokens a minute.", "agent": "builder"},
        {"path": "agents.builder.max_output_tokens", "label": "Max output tokens", "type": "int", "min": 500,
         "max": 8000, "hint": "Prompt + this must stay under the model's tokens per minute.", "agent": "builder"},
        {"path": "agents.builder.edit_format", "label": "Edit format", "type": "choice",
         "choices": ["diff", "whole", "udiff"], "hint": "How Aider writes edits.", "agent": "builder"},
    ]
    out = [x for x in f if x["path"].split(".")[1] in (base_config(x["path"].split(".")[0]) or {})]
    for x in out:                                  # the file's own value is always a valid choice
        if x["type"] == "choice" and x.get("choices") is not None:
            section, *rest = x["path"].split(".")
            base = _get(base_config(section), rest)
            if base not in (None, False) and str(base) not in x["choices"]:
                x["choices"] = [str(base)] + x["choices"]
    return out


def _get(d: dict, path: list[str]):
    for k in path:
        if not isinstance(d, dict) or k not in d:
            return None
        d = d[k]
    return d


def _load_over() -> dict:
    p = overrides_path()
    if not p.exists():
        return {}
    try:
        return yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return {}


def payload(run_live: bool = False) -> dict:
    over = _load_over()
    out = []
    for f in fields():
        section, *rest = f["path"].split(".")
        base = _get(base_config(section), rest)
        eff = _get(deep_merge(base_config(section), over.get(section) or {}), rest)
        if f["path"] == "factory.quality.review.ai":
            base = "off" if base in (False, None) else base
            eff = "off" if eff in (False, None) else eff
        out.append({**f, "value": eff, "default": base, "changed": _get(over.get(section) or {}, rest) is not None})
    return {"fields": out, "run_live": run_live, "changed": sum(1 for x in out if x["changed"])}


def _check(f: dict, v):
    """Return (value, error)."""
    t = f["type"]
    try:
        if t == "int":
            if isinstance(v, bool) or (isinstance(v, float) and not v.is_integer()):
                raise ValueError
            v = int(str(v).strip())
        elif t == "float":
            v = float(str(v).strip())
        elif t == "bool":
            if isinstance(v, str):
                if v.lower() not in ("true", "false", "on", "off", "yes", "no", "1", "0"):
                    raise ValueError
                v = v.lower() in ("true", "on", "yes", "1")
            v = bool(v)
        elif t == "choice":
            v = str(v)
            if f.get("choices") and v not in f["choices"]:
                return None, f"must be one of: {', '.join(f['choices'])}"
        elif t == "text":
            v = str(v).strip()
            if not (f.get("min", 0) <= len(v) <= f.get("max", 200)):
                return None, f"must be {f.get('min', 0)}-{f.get('max', 200)} characters"
            return v, None
    except (TypeError, ValueError):
        return None, f"must be a{'n integer' if t == 'int' else ' number' if t == 'float' else ' true/false'}"
    if t in ("int", "float") and not (f["min"] <= v <= f["max"]):
        return None, f"must be between {f['min']} and {f['max']}"
    return v, None


def _set(d: dict, path: list[str], v) -> None:
    for k in path[:-1]:
        d = d.setdefault(k, {})
    d[path[-1]] = v


def _unset(d: dict, path: list[str]) -> None:
    stack = []
    for k in path[:-1]:
        if k not in d:
            return
        stack.append((d, k))
        d = d[k]
    d.pop(path[-1], None)
    for parent, k in reversed(stack):                      # drop empty sections
        if not parent[k]:
            parent.pop(k)


def _write(over: dict) -> None:
    p = overrides_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    if not over:
        p.unlink(missing_ok=True)
    else:
        tmp = p.with_suffix(".yaml.tmp")
        tmp.write_text("# Written by the control screen's Settings (core/ui_settings.py). Safe to delete.\n"
                       + yaml.safe_dump(over, sort_keys=True, allow_unicode=True), encoding="utf-8")
        for i in range(30):                              # Windows: retry while another process has it open
            try:
                os.replace(tmp, p)
                break
            except PermissionError:
                if i == 29:
                    raise
                time.sleep(0.1)
    config.cache_clear()


def save(changes: dict) -> tuple[bool, dict]:
    """Validate every change; save all or nothing. Returns (ok, errors by path)."""
    by_path = {f["path"]: f for f in fields()}
    errors, clean = {}, {}
    for path, v in (changes or {}).items():
        f = by_path.get(path)
        if f is None:
            errors[path] = "not an editable setting"
            continue
        val, err = _check(f, v)
        if err:
            errors[path] = err
        else:
            clean[path] = val
    if errors:
        return False, errors
    over = _load_over()
    for path, v in clean.items():
        section, *rest = path.split(".")
        base = _get(base_config(section), rest)
        if path == "factory.quality.review.ai" and base in (False, None):
            base = "off"
        if v == base:
            _unset(over.setdefault(section, {}), rest)     # back to the file value: no override needed
            if not over[section]:
                over.pop(section)
        else:
            _set(over.setdefault(section, {}), rest, v)
    _write(over)
    return True, {}


def reset(path: str | None = None) -> None:
    over = _load_over()
    if path is None:
        over = {}
    else:
        section, *rest = path.split(".")
        if section in over:
            _unset(over[section], rest)
            if not over[section]:
                over.pop(section)
    _write(over)


def active_overrides() -> dict[str, object]:
    """{path: value} of every editable field that differs from its file value (for run_option events)."""
    return {f["path"]: f["value"] for f in payload()["fields"] if f["changed"]}


def snapshot() -> dict:
    """The effective value of every editable field (runs/<id>/settings_used.yaml)."""
    return {f["path"]: f["value"] for f in payload()["fields"]}

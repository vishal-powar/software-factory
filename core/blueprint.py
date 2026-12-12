"""The run blueprint: the per-run "dynamic config" the Architect fills from the problem statement.

Safety rules (see docs/handbook/03-configuration.md):
1. Choices, not free text: stacks must exist in stacks/catalog.yaml, app_type in standards/ui-patterns/.
2. Precedence: overrides > stated in spec > AI inference > defaults.
3. Every guess is recorded in `assumptions`.
4. Once written to runs/<id>/blueprint.yaml it is frozen; later phases only read it.
"""
from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, ValidationError, field_validator

from core.settings import config, path_setting


def catalog_ids() -> set[str]:
    cat = path_setting("stacks") / "catalog.yaml"
    if not cat.exists():
        return set()
    return {s["id"] for s in (yaml.safe_load(open(cat, encoding="utf-8")) or [])}


def ui_pattern_ids() -> set[str]:
    folder = path_setting("standards") / "ui-patterns"
    return {p.stem for p in folder.glob("*.md")} if folder.exists() else set()


class Part(BaseModel):
    role: Literal["backend", "frontend", "worker", "cli"]
    stack: str
    db: Literal["none", "sqlite", "postgres", "mysql", "mongodb"] = "none"

    @field_validator("stack")
    @classmethod
    def stack_must_exist(cls, v: str) -> str:
        ids = catalog_ids()
        if v == "existing":                 # existing-repo mode: the codebase is the stack (core/repo.py)
            return v
        if ids and v not in ids:
            raise ValueError(f"unknown stack '{v}'; choose one of {sorted(ids)}")
        return v


class Deploy(BaseModel):
    docker: bool = True
    compose: bool = True
    push_image: bool = False


class Budgets(BaseModel):
    minutes: int = 75
    max_attempts: int = 3


class Blueprint(BaseModel):
    app_name: str = Field(pattern=r"^[a-z][a-z0-9-]{1,40}$")
    mode: Literal["new", "feature"] = "new"
    app_type: str = "generic"
    parts: list[Part]
    auth: Literal["oidc", "mock", "none"] = "mock"
    deploy: Deploy = Field(default_factory=Deploy)
    budgets: Budgets = Field(default_factory=Budgets)
    assumptions: list[str] = Field(default_factory=list)

    @field_validator("app_type")
    @classmethod
    def app_type_known(cls, v: str) -> str:
        ids = ui_pattern_ids()
        return v if (not ids or v in ids or v == "generic") else "generic"


OPTION_KEYS = ("app_name", "backend", "frontend", "database", "auth", "minutes", "max_attempts")


def apply_options(ai: dict, options: dict | None) -> dict:
    """Apply run options chosen on the start form (or --option on the CLI) to the Architect's answer.

    Options are part of the INPUT (given together with the problem statement), so they are not counted
    as human interventions. "auto" or empty = let the Architect decide.
      backend / frontend: a catalog stack id, "none", or "auto"
      database: sqlite | postgres | mysql | mongodb | none | auto     (applies to the backend part)
      auth: oidc | mock | none | auto
      minutes, max_attempts: budgets (still capped by config/factory.yaml)
      app_name: lowercase-with-dashes
    """
    out = dict(ai or {})
    opts = {k: v for k, v in (options or {}).items() if v not in (None, "", "auto")}
    if not opts:
        return out
    parts = [dict(p) for p in out.get("parts", [])]
    for role in ("backend", "frontend"):
        if role in opts:
            parts = [p for p in parts if p.get("role") != role]
            if opts[role] != "none":
                parts.append({"role": role, "stack": opts[role]})
    if "database" in opts:
        for p in parts:
            if p.get("role") == "backend":
                p["db"] = opts["database"]
    parts.sort(key=lambda p: 0 if p.get("role") == "backend" else 1)
    out["parts"] = parts
    if "auth" in opts:
        out["auth"] = opts["auth"]
    if "app_name" in opts:
        out["app_name"] = opts["app_name"]
    budgets = dict(out.get("budgets") or {})
    if "minutes" in opts:
        budgets["minutes"] = int(opts["minutes"])
    if "max_attempts" in opts:
        budgets["max_attempts"] = int(opts["max_attempts"])
    if budgets:
        out["budgets"] = budgets
    shown = ", ".join(f"{k}={v}" for k, v in opts.items())
    out["assumptions"] = list(out.get("assumptions") or []) + [f"Chosen by the user at start: {shown}"]
    return out


def defaults(app_name: str = "app") -> dict:
    d = config("factory")["defaults"]
    return {
        "app_name": app_name,
        "parts": [{"role": "backend", "stack": d["backend_stack"], "db": "sqlite"}],
        "auth": d["auth"],
        "assumptions": ["Defaults used: the Architect gave no usable answer"],
    }


USER_MAX_MINUTES = 240


def user_minutes(opts: dict | None) -> int | None:
    """The Time budget the user gave at Start (options.json "minutes"), clamped to 10-240; None when not given.
    It REPLACES budgets.run_minutes for that run (higher or lower). Only the user may go above run_minutes."""
    v = str((opts or {}).get("minutes", "")).strip()
    return max(10, min(int(v), USER_MAX_MINUTES)) if v.isdigit() else None


def resolve(ai_answer: dict | None, overrides: dict | None, app_name: str,
            user_minutes: int | None = None) -> tuple[Blueprint, list[str]]:
    """Merge AI answer with overrides, validate, fall back to defaults. Returns (blueprint, problems)."""
    problems: list[str] = []
    merged = dict(ai_answer or {})
    for k, v in (overrides or {}).items():
        merged[k] = v                                    # overrides win
    merged.setdefault("app_name", app_name)
    try:
        bp = Blueprint.model_validate(merged)
    except ValidationError as e:
        problems.append(str(e))
        bp = Blueprint.model_validate({**defaults(app_name), **(overrides or {})})
    # budgets may be lowered by the blueprint but never raised above factory.yaml
    cap = config("factory")["budgets"]
    # the AI's budget may only lower the minutes; the user's Time budget replaces the cap (up to 240)
    given = ((ai_answer or {}).get("budgets") or {}) | ((overrides or {}).get("budgets") or {})
    # not given by the AI or the start form -> the factory's settings (budgets in factory.yaml / Settings screen)
    if "minutes" not in given:
        bp.budgets.minutes = cap["run_minutes"]
    if "max_attempts" not in given:
        bp.budgets.max_attempts = cap["task_attempts"]
    bp.budgets.minutes = user_minutes or min(bp.budgets.minutes, cap["run_minutes"])
    bp.budgets.max_attempts = min(bp.budgets.max_attempts, cap["task_attempts"])
    return bp, problems


def save(run_dir: Path, bp: Blueprint) -> None:
    with open(Path(run_dir) / "blueprint.yaml", "w", encoding="utf-8") as f:
        yaml.safe_dump(bp.model_dump(), f, sort_keys=False)


def load(run_dir: Path) -> Blueprint | None:
    p = Path(run_dir) / "blueprint.yaml"
    if not p.exists():
        return None
    return Blueprint.model_validate(yaml.safe_load(open(p, encoding="utf-8")))

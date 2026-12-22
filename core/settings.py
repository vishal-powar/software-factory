"""Loads .env and the config files once, and masks secrets in any text.

Everything that prints or logs (events, control screen, errors) passes text through
`mask()`, so an API key can never reach a log line or the screen.
"""
from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent

# Any env var whose name ends with one of these is treated as a secret.
SECRET_SUFFIXES = ("_KEY", "_SECRET", "_TOKEN", "_PASSWORD")


def load_env() -> None:
    """Read .env from the factory root (if present).

    A variable that is already set to a real value in the environment wins; one that is missing or
    EMPTY is filled from .env. (Bug fixed 10 Dec: a Control API started before the keys were added to
    .env had GROQ_API_KEY="" in its environment, passed it to every run it started, and the model
    calls went out as "Bearer " with no key.)
    """
    path = ROOT / ".env"
    if not path.exists():
        return
    for name, value in dotenv_values(path).items():
        if value and not os.environ.get(name):
            os.environ[name] = value


def project_env(extra: dict | None = None) -> dict:
    """Environment for the PROJECT's own commands (install, build, tests, its database): the factory's secrets left
    out. Project code and its tests are partly written by models; they must not be able to read (or log, or send)
    the factory's API keys and tokens. Names from the factory's .env and every *_KEY/_SECRET/_TOKEN/_PASSWORD are
    dropped; the project reads its own settings from its own .env files. Aider (agents/builder.py) keeps the keys."""
    drop = set(dotenv_values(ROOT / ".env")) if (ROOT / ".env").exists() else set()
    env = {k: v for k, v in os.environ.items() if k not in drop and not k.upper().endswith(SECRET_SUFFIXES)}
    env.update(extra or {})
    return env


def _secret_values() -> list[str]:
    values = []
    for name, value in os.environ.items():
        if name.upper().endswith(SECRET_SUFFIXES) and value and len(value) >= 6:
            values.append(value)
    # longest first, so a key that contains another key is masked whole
    return sorted(values, key=len, reverse=True)


def mask(text: Any) -> str:
    """Replace every secret value in `text` with ***."""
    s = str(text)
    for v in _secret_values():
        s = s.replace(v, "***")
    # Also catch Bearer tokens that did not come from env (e.g. SSO access tokens)
    s = re.sub(r"(Bearer\s+)[A-Za-z0-9._\-]{12,}", r"\1***", s)
    return s


OVERRIDABLE = ("factory", "agents")          # sections the control screen's Settings may override


def overrides_path() -> Path:
    """config/ui-overrides.yaml: what the control screen's Settings changed (FACTORY_UI_OVERRIDES for tests)."""
    return Path(os.environ.get("FACTORY_UI_OVERRIDES") or ROOT / "config" / "ui-overrides.yaml")


def deep_merge(base: dict, top: dict) -> dict:
    out = dict(base)
    for k, v in (top or {}).items():
        out[k] = deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def base_config(name: str) -> dict:
    """config/<name>.yaml exactly as in the file (no screen overrides)."""
    with open(ROOT / "config" / f"{name}.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


@lru_cache(maxsize=None)
def config(name: str) -> dict:
    """config/<name>.yaml, with the control screen's overrides (config/ui-overrides.yaml) merged on top for
    factory and agents. Cached; the control API calls config.cache_clear() after every save."""
    data = base_config(name)
    # contest day: the organizers' settings (models, budgets, agents) go in config/contest.yaml, merged ON TOP of
    # our files, which stay untouched (organizers/README.md)
    contest = ROOT / "config" / "contest.yaml"
    if name in ("factory", "agents", "models") and contest.exists():
        try:
            data = deep_merge(data, (yaml.safe_load(contest.read_text(encoding="utf-8")) or {}).get(name) or {})
        except (OSError, yaml.YAMLError):
            pass
    if name == "models":
        # providers, extra keys, models and chains added on the control screen: this machine only (core/local_models.py)
        local = Path(os.environ.get("FACTORY_LOCAL_CONFIG") or ROOT / "config" / "local.yaml")
        if local.exists():
            try:
                data = deep_merge(data, (yaml.safe_load(local.read_text(encoding="utf-8")) or {}).get("models") or {})
            except (OSError, yaml.YAMLError):
                pass
        from core.local_models import expand
        data = expand(data)
    if name in OVERRIDABLE and overrides_path().exists():
        try:
            over = yaml.safe_load(overrides_path().read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            over = {}
        data = deep_merge(data, over.get(name) or {})
    return data


def path_setting(key: str) -> Path:
    """Absolute path for a key under factory.yaml `paths`; FACTORY_<KEY>_DIR replaces it (tests: a temp folder)."""
    rel = os.environ.get(f"FACTORY_{key.upper()}_DIR") or config("factory")["paths"][key]
    p = Path(rel)
    return p if p.is_absolute() else ROOT / p


def env(name: str, default: str | None = None) -> str | None:
    return os.environ.get(name, default)


def mock_llm() -> bool:
    """True when the factory should use canned model replies (tests, offline demos)."""
    return env("FACTORY_MOCK_LLM", "0") == "1"

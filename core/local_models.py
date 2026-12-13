"""Providers, models, chains and API keys managed from the control screen, kept on this machine only.

- Keys go to the factory's `.env` (git-ignored), one variable per key. They are never returned by any function here:
  the screen gets the variable name, whether it is set, and its last 4 characters.
- Providers added on the screen, extra keys, models and chain edits go to `config/local.yaml` (git-ignored), merged
  on top of models.yaml and contest.yaml by core.settings.config("models").
- Extra keys of a provider become providers of their own ("groq4", key GROQ_API_KEY_4, `same_as: groq`): the same
  base URL, the same limits per model, and the same models placed right after the first key's in every chain. When one
  key is busy this minute the gateway and the builder move to the same model on the next key (as contest.yaml did by
  hand for three keys).
"""
from __future__ import annotations

import os
import re
import time
from pathlib import Path

import yaml

from core.settings import ROOT, config, env

BUILTIN = {
    "groq": {"label": "Groq", "base_url": "https://api.groq.com/openai/v1", "key_env": "GROQ_API_KEY",
             "signup": "https://console.groq.com/keys"},
    "openrouter": {"label": "OpenRouter", "base_url": "https://openrouter.ai/api/v1", "key_env": "OPENROUTER_API_KEY",
                   "signup": "https://openrouter.ai/settings/keys"},
}
NAME_RX = re.compile(r"^[a-z][a-z0-9_-]{1,23}$")
ENV_RX = re.compile(r"^[A-Z][A-Z0-9_]{2,63}$")


def local_path() -> Path:
    return Path(os.environ.get("FACTORY_LOCAL_CONFIG") or ROOT / "config" / "local.yaml")


def env_path() -> Path:
    return Path(os.environ.get("FACTORY_ENV_FILE") or ROOT / ".env")


# ---------------------------------------------------------------- files
def read_local() -> dict:
    p = local_path()
    try:
        return (yaml.safe_load(p.read_text(encoding="utf-8")) or {}) if p.exists() else {}
    except (OSError, yaml.YAMLError):
        return {}


def _replace_file(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    for i in range(30):                                  # Windows: retry while another process has it open
        try:
            os.replace(tmp, p)
            return
        except PermissionError:
            if i == 29:
                raise
            time.sleep(0.1)


def write_local(data: dict) -> None:
    models = data.get("models") or {}
    for k in [k for k, v in models.items() if not v]:
        models.pop(k)
    if not models:
        data.pop("models", None)
    _replace_file(local_path(), "# Written by the control screen (core/local_models.py): this machine only, never "
                                "committed. Keys are in .env.\n" + yaml.safe_dump(data, sort_keys=True))
    config.cache_clear()


def _env_lines() -> list[str]:
    p = env_path()
    return p.read_text(encoding="utf-8").splitlines() if p.exists() else []


def _env_value(name: str) -> str:
    for line in _env_lines():
        m = re.match(rf"^\s*(?:export\s+)?{re.escape(name)}\s*=\s*(.*)$", line)
        if m:
            return m.group(1).strip().strip('"').strip("'")
    return ""


def key_status(name: str) -> dict:
    """From the .env file only: it is what every run reads (a variable set in this process alone does not count)."""
    v = _env_value(name)
    return {"env": name, "set": bool(v), "last4": v[-4:] if len(v) >= 8 else ("" if not v else "…")}


def set_env(name: str, value: str) -> None:
    if not ENV_RX.match(name):
        raise ValueError("bad variable name")
    value = value.strip()
    if not value or any(c in value for c in "\r\n\"'") or len(value) > 400:
        raise ValueError("the key looks wrong (empty, too long, or has quotes or line breaks)")
    lines, done = _env_lines(), False
    for i, line in enumerate(lines):
        if re.match(rf"^\s*(?:export\s+)?{re.escape(name)}\s*=", line):
            lines[i], done = f"{name}={value}", True
    if not done:
        if lines and lines[-1].strip():
            lines.append("")
        lines.append(f"{name}={value}")
    _replace_file(env_path(), "\n".join(lines) + "\n")
    os.environ[name] = value                              # runs started from now on inherit it


def unset_env(name: str) -> None:
    lines = [ln for ln in _env_lines() if not re.match(rf"^\s*(?:export\s+)?{re.escape(name)}\s*=", ln)]
    _replace_file(env_path(), "\n".join(lines) + ("\n" if lines else ""))
    os.environ.pop(name, None)


# ---------------------------------------------------------------- providers and keys
def _providers() -> dict:
    return dict(config("models").get("providers") or {})


def family_of(name: str, p: dict) -> str:
    if p.get("same_as"):
        return p["same_as"]
    m = re.match(r"^([a-z][a-z_-]*?)(\d+)$", name)       # groq2, groq3 (contest.yaml) belong to groq
    return m.group(1) if m and m.group(1) in _providers() else name


def providers() -> list[dict]:
    """One entry per provider family, with its keys (never their values)."""
    provs, local = _providers(), (read_local().get("models") or {}).get("providers") or {}
    fams: dict[str, dict] = {}
    for name in list(BUILTIN) + [n for n in provs if n not in BUILTIN]:
        p = provs.get(name) or BUILTIN.get(name) or {}
        fam = family_of(name, p)
        if fam not in fams:
            root = provs.get(fam) or BUILTIN.get(fam) or p
            b = BUILTIN.get(fam, {})
            fams[fam] = {"name": fam, "label": root.get("label") or b.get("label") or fam.title(),
                         "base_url": root.get("base_url") or b.get("base_url", ""), "signup": b.get("signup", ""),
                         "builtin": fam in BUILTIN or (fam in provs and fam not in local), "keys": [], "members": []}
        if p.get("key_env"):
            fams[fam]["keys"].append(key_status(p["key_env"]))
            fams[fam]["members"].append(name)
        elif name in BUILTIN:
            fams[fam]["keys"].append(key_status(BUILTIN[name]["key_env"]))
            fams[fam]["members"].append(name)
    return list(fams.values())


def _family(name: str) -> dict:
    fam = next((f for f in providers() if f["name"] == name), None)
    if not fam:
        raise KeyError(f"unknown provider '{name}'")
    return fam


def _key_env_base(fam: dict) -> str:
    first = fam["keys"][0]["env"] if fam["keys"] else f"{fam['name'].upper().replace('-', '_')}_API_KEY"
    return re.sub(r"_\d+$", "", first)


def add_key(family: str, value: str) -> dict:
    """Save a key for a provider: the first empty slot, else a new extra key. Returns its status (no value)."""
    fam = _family(family)
    empty = next((k for k in fam["keys"] if not k["set"]), None)
    if empty:
        set_env(empty["env"], value)
        return key_status(empty["env"])
    data = read_local()
    lp = data.setdefault("models", {}).setdefault("providers", {})
    n = 2
    while f"{family}{n}" in _providers() or f"{family}{n}" in lp:
        n += 1
    name, var = f"{family}{n}", f"{_key_env_base(fam)}_{n}"
    set_env(var, value)
    lp[name] = {"same_as": family, "key_env": var}
    write_local(data)
    return key_status(var)


def delete_key(var: str) -> None:
    """Remove a key from .env; an extra key added on this screen also loses its provider entry."""
    owner = next((n for n, p in _providers().items() if p.get("key_env") == var), None)
    if not owner and var not in {b["key_env"] for b in BUILTIN.values()}:
        raise KeyError(f"no provider uses {var}")
    unset_env(var)
    data = read_local()
    lp = (data.get("models") or {}).get("providers") or {}
    if owner in lp and lp[owner].get("same_as"):
        lp.pop(owner)
        write_local(data)


def add_provider(name: str, base_url: str, label: str = "") -> dict:
    name = name.strip().lower()
    if not NAME_RX.match(name):
        raise ValueError("name: lower case letters, digits, - or _, 2-24 characters, starting with a letter")
    if name in _providers() or name in BUILTIN:
        raise ValueError(f"a provider named '{name}' already exists")
    if not re.match(r"^https?://[^\s]+$", base_url.strip()):
        raise ValueError("base URL must start with http:// or https://")
    data = read_local()
    data.setdefault("models", {}).setdefault("providers", {})[name] = {
        "base_url": base_url.strip().rstrip("/"), "key_env": f"{name.upper().replace('-', '_')}_API_KEY",
        "label": label.strip()[:40] or name.title()}
    write_local(data)
    return _family(name)


def delete_provider(name: str) -> None:
    """Only providers added on this screen; their keys leave .env and their models leave the local chains."""
    data = read_local()
    lp = (data.get("models") or {}).get("providers") or {}
    if name not in lp or lp[name].get("same_as"):
        raise ValueError("only a provider added on this screen can be removed")
    gone = [n for n, p in lp.items() if n == name or p.get("same_as") == name]
    for n in gone:
        if lp[n].get("key_env"):
            unset_env(lp[n]["key_env"])
        lp.pop(n)
    ch = (data.get("models") or {}).get("chains") or {}
    for c in list(ch):
        ch[c] = [e for e in ch[c] if e.split(":", 1)[0] not in gone]
        if not ch[c]:
            ch.pop(c)
    lim = (data.get("models") or {}).get("limits") or {}
    for k in [k for k in lim if k.split(":", 1)[0] in gone]:
        lim.pop(k)
    write_local(data)


def test_key(var: str) -> dict:
    """Ask the provider for its model list with this key (the key never leaves this process)."""
    import httpx
    owner = next((p for p in _providers().values() if p.get("key_env") == var), None) \
        or next((b for b in BUILTIN.values() if b["key_env"] == var), None)
    key = _env_value(var) or env(var)
    if not owner or not key:
        return {"ok": False, "detail": "no such key"}
    try:
        r = httpx.get(owner["base_url"].rstrip("/") + "/models", headers={"Authorization": f"Bearer {key}"},
                      timeout=10)
    except httpx.HTTPError as e:
        return {"ok": False, "detail": f"could not reach the provider ({type(e).__name__})"}
    if r.status_code == 200:
        try:
            n = len(r.json().get("data") or [])
        except ValueError:
            n = 0
        return {"ok": True, "detail": f"{n} models available" if n else "the provider accepted the key"}
    return {"ok": False, "detail": {401: "the provider rejected the key (401)", 403: "not allowed (403)"}.get(
        r.status_code, f"the provider answered {r.status_code}")}


# ---------------------------------------------------------------- models and chains
def known_models() -> list[str]:
    m = config("models")
    names = {e for c in (m.get("chains") or {}).values() for e in c} | set(m.get("limits") or {})
    names |= set((read_local().get("models") or {}).get("extra_models") or [])
    return sorted(names)


def set_chain(name: str, entries: list[str]) -> None:
    provs = _providers()
    clean = []
    for e in entries:
        e = str(e).strip()
        if ":" not in e or e.split(":", 1)[0] not in provs or not e.split(":", 1)[1]:
            raise ValueError(f"'{e}' is not provider:model with a known provider")
        if e not in clean:
            clean.append(e)
    if not clean:
        raise ValueError("a chain needs at least one model")
    data = read_local()
    data.setdefault("models", {}).setdefault("chains", {})[name] = clean
    write_local(data)


def reset_chain(name: str) -> None:
    data = read_local()
    (data.get("models") or {}).get("chains", {}).pop(name, None)
    write_local(data)


def add_model(provider: str, model: str, tpm: int = 0, tpd: int = 0, chain: str = "") -> str:
    if provider not in _providers():
        raise ValueError(f"unknown provider '{provider}'")
    model = model.strip()
    if not model or " " in model or len(model) > 120:
        raise ValueError("model id looks wrong")
    entry = f"{provider}:{model}"
    data = read_local()
    m = data.setdefault("models", {})
    if tpm or tpd:
        m.setdefault("limits", {})[entry] = {k: int(v) for k, v in (("tpm", tpm), ("tpd", tpd)) if v}
    extra = m.setdefault("extra_models", [])
    if entry not in extra:
        extra.append(entry)
    write_local(data)
    if chain:
        chains = config("models").get("chains") or {}
        if chain not in chains:
            raise ValueError(f"unknown chain '{chain}'")
        if entry not in chains[chain]:
            set_chain(chain, list(chains[chain]) + [entry])
    return entry


def payload() -> dict:
    m = config("models")
    local_chains = (read_local().get("models") or {}).get("chains") or {}
    return {"providers": [{k: v for k, v in f.items() if k != "members"} for f in providers()],
            "chains": m.get("chains") or {}, "chain_changed": {c: c in local_chains for c in (m.get("chains") or {})},
            "limits": m.get("limits") or {}, "models": known_models()}


def expand(models: dict) -> dict:
    """Extra keys (`same_as: <family>`): base URL, limits and chain places from the family. Used by config()."""
    provs = models.get("providers") or {}
    alias = {n: p["same_as"] for n, p in provs.items() if isinstance(p, dict) and p.get("same_as")}
    if not alias:
        return models
    for n, fam in alias.items():
        base = provs.get(fam) or BUILTIN.get(fam) or {}
        provs[n] = {**{k: v for k, v in base.items() if k in ("base_url", "base_url_env", "append_v1")}, **provs[n]}
    limits = models.setdefault("limits", {})
    for entry, lim in list(limits.items()):
        prov, model = entry.split(":", 1)
        for n, fam in alias.items():
            if fam == prov:
                limits.setdefault(f"{n}:{model}", dict(lim))
    for cname, chain in (models.get("chains") or {}).items():
        out: list[str] = []
        for e in chain:
            if e not in out:
                out.append(e)
            prov, model = e.split(":", 1) if ":" in e else (e, "")
            for n, fam in alias.items():
                if fam == prov and f"{n}:{model}" not in chain and f"{n}:{model}" not in out:
                    out.append(f"{n}:{model}")
        models["chains"][cname] = out
    return models

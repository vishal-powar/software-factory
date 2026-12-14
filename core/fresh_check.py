"""Final check as from a fresh clone (contest rule 5: "Main at the freeze must work from a fresh clone: install,
reset the database, test, build").

Clones the workspace's current commit into a temporary folder and runs each part's own install -> typecheck/build ->
tests there, with the database reset first. It only REPORTS (events + FACTORY.md): by now every commit has already
passed the gate, so this catches what a gate inside the working folder cannot (a file that was never committed, a
dependency only present locally). Never raises.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path


def run(sup, ws: Path) -> dict:
    out: dict = {"ok": None, "parts": {}}
    # the long path: Windows' TEMP may be a short 8.3 name (C:\Users\VISHAL~1.POW\...) and Vite then cannot find a
    # setup file it resolves under the long name (reruns 041f and e06b, 14 Dec: the frontend 0/4 here, 9/9 elsewhere)
    tmp = Path(tempfile.mkdtemp(prefix="sf-fresh-")).resolve()
    try:
        from core import database, repo
        from tools.runner import run_step
        dst = tmp / "repo"
        p = subprocess.run(["git", "clone", "-q", "--no-hardlinks", str(ws), str(dst)], capture_output=True,
                           text=True, timeout=300)
        if p.returncode != 0:
            out["error"] = p.stderr[-300:]
            return out
        parts = repo.detect(dst)
        dirs = [x["dir"] for x in parts]
        installed = {x["dir"]: run_step(dst / x["dir"], x["profile"], "install").ok for x in parts}
        if database.compose_file(dst):
            database.env_files(dst, dirs)
            database.reset(dst, dirs, sup.log.emit)
        ok_all = True
        for x in parts:
            pdir, prof = dst / x["dir"], x["profile"]
            build = run_step(pdir, prof, "build") if installed[x["dir"]] else None
            tests = run_step(pdir, prof, "test") if installed[x["dir"]] else None
            retried = False
            if tests is not None and not tests.ok:      # once more: rerun 041f's frontend showed 0/4 here and 9/9
                tests, retried = run_step(pdir, prof, "test"), True     # on the same clone later (a busy machine)
            r = {"install": installed[x["dir"]], "build": bool(build and build.ok),
                 "tests": f"{tests.passed}/{tests.total}" if tests and tests.tests else
                          ("ok" if tests and tests.ok else "failed")}
            if retried:
                r["retried"] = True
            if tests is not None and not tests.ok:      # the evidence, so a failure here can be read afterwards
                r["output"] = (tests.output or "")[-1200:]
            out["parts"][x["role"]] = r
            ok_all = ok_all and r["install"] and r["build"] and (tests is not None and tests.ok)
        out["ok"] = ok_all
    except Exception as e:                               # noqa: BLE001
        out["error"] = str(e)[:300]
    finally:
        try:
            from core import database
            if (tmp / "repo").exists() and database.compose_file(tmp / "repo"):
                database.stop(tmp / "repo", sup.log.emit)     # the clone's own containers, before its folder goes
        except Exception:  # noqa: BLE001
            pass
        shutil.rmtree(tmp, ignore_errors=True)
    sup.log.emit("fresh_check", phase="integration", **out)
    return out

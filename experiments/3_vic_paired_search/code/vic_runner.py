#!/usr/bin/env python3
"""Test A v2 — the REAL VIC runner shim (NOT executed by mock_smoke.py; used only by the real campaign).

Same subprocess call as v1 (run_A.py:38-62): calib_run.py reads the candidate from KDT_CALIB_PARAMS and the
split from KDT_CALIB_SPLIT, writes a metrics JSON, or nothing on failure (fail-closed; calib_run.py:797-808).
Native-unit dict in, metrics dict out ({} on any failure => the evaluator scores +inf and counts it).
"""
from __future__ import annotations
import json
import os
import subprocess
from pathlib import Path

from contract_domain import KI, CALIB_RUN

PY_RUNNER = "/usr/bin/python3"       # same interpreter v1 used for calib_run.py (its VIC/pandas env)
# Hang guard. v1 traces: median 198 s, p95 545 s, max 1033 s per eval. A subprocess that
# exceeds this is killed and scored as a FAILED eval ({} -> +inf), identically in BOTH arms.
VIC_TIMEOUT_S = 7200


def make_run_model(workdir: str, split: str):
    if split not in ("calibration", "holdout"):
        raise ValueError(split)
    wd = Path(workdir); wd.mkdir(parents=True, exist_ok=True)
    pfile, ofile = wd / f"params_{split}.json", wd / f"metrics_{split}.json"

    def run(native: dict) -> dict:
        pfile.write_text(json.dumps({k: float(v) for k, v in native.items()}))
        try:
            ofile.unlink()
        except FileNotFoundError:
            pass
        env = dict(os.environ)
        env["KDT_CALIB_PARAMS"] = str(pfile)
        env["KDT_CALIB_SPLIT"] = split
        try:
            r = subprocess.run([PY_RUNNER, str(CALIB_RUN), "--workdir", str(wd), "--out", str(ofile)],
                               cwd=str(KI), capture_output=True, text=True, env=env, timeout=VIC_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            with open(wd / f"runner_{split}.log", "a") as f:
                f.write(f"--- TIMEOUT after {VIC_TIMEOUT_S}s (killed; scored as failed eval)\n")
            return {}
        except Exception as e:
            with open(wd / f"runner_{split}.log", "a") as f:
                f.write(f"--- EXCEPTION {type(e).__name__}: {e}\n")
            return {}
        with open(wd / f"runner_{split}.log", "a") as f:
            f.write(f"--- rc={r.returncode}\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}\n")
        if r.returncode != 0 or not ofile.exists():
            return {}
        try:
            return json.loads(ofile.read_text())
        except Exception:
            return {}
    return run

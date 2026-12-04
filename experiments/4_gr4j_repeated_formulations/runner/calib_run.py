#!/usr/bin/env python
"""E1 runner-mode eval wrapper (SPEC #4 thin metrics wrapper).

Reads the candidate GR4J vector from KDT_CALIB_PARAMS (native X1..X4), runs the
KI's OWN airGR runner in SIMULATION mode (never --mode calibration), and returns
NSE/KGE of Qsim vs Qobs_mm over the run window. Runner-mode contract: echo
__kdt__.applied_params so the kit can diff requested-vs-applied (fail-closed).
"""
import argparse, json, os, subprocess, sys
from pathlib import Path
import numpy as np
import pandas as pd


def nse(sim, obs):
    return 1.0 - np.sum((sim - obs) ** 2) / np.sum((obs - obs.mean()) ** 2)


def kge(sim, obs):
    r = np.corrcoef(sim, obs)[0, 1]
    alpha = sim.std(ddof=0) / obs.std(ddof=0)
    beta = sim.mean() / obs.mean()
    return 1.0 - np.sqrt((r - 1) ** 2 + (alpha - 1) ** 2 + (beta - 1) ** 2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--forcing", required=True)
    ap.add_argument("--ki", required=True)
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--warmup", default="1")
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    # 1. candidate vector (native units) from the kit
    pf = os.environ.get("KDT_CALIB_PARAMS")
    if not pf or not Path(pf).exists():
        print("no KDT_CALIB_PARAMS", file=sys.stderr); sys.exit(2)
    p = json.loads(Path(pf).read_text())
    x1, x2, x3, x4 = float(p["X1"]), float(p["X2"]), float(p["X3"]), float(p["X4"])

    # 2. run the KI's airGR runner in SIMULATION mode
    eid = os.environ.get("KDT_CALIB_EVAL_ID", "0")
    qsim_csv = str(Path(a.workdir) / f"qsim_{eid}.csv")
    cmd = [sys.executable, str(Path(a.ki) / "tools" / "run_gr4j.py"),
           "--forcing", a.forcing, "--output", qsim_csv, "--mode", "simulation",
           "--x1", repr(x1), "--x2", repr(x2), "--x3", repr(x3), "--x4", repr(x4),
           "--start", a.start, "--end", a.end, "--warmup", a.warmup]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0 or not Path(qsim_csv).exists():
        print(r.stdout[-2000:], file=sys.stderr); print(r.stderr[-2000:], file=sys.stderr)
        sys.exit(3)

    # 3. align Qsim vs Qobs over the run window (warm-up already excluded: run_gr4j
    #    emits only Ind_Run = [start, end]); score the FULL window (airGR calibrated
    #    on the full 1990-1999 period, so E1's primary objective is the full window).
    sim = pd.read_csv(qsim_csv, parse_dates=["Date"])[["Date", "Qsim_mm"]]
    obs = pd.read_csv(a.forcing, parse_dates=["Date"])[["Date", "Qobs_mm"]]
    df = sim.merge(obs, on="Date", how="inner")
    df = df[(df["Date"] >= a.start) & (df["Date"] <= a.end)].dropna(
        subset=["Qsim_mm", "Qobs_mm"])
    s = df["Qsim_mm"].to_numpy(float); o = df["Qobs_mm"].to_numpy(float)

    out = {"nse": float(nse(s, o)), "kge": float(kge(s, o)), "n": int(len(df)),
           "__kdt__": {"applied_params": {"X1": x1, "X2": x2, "X3": x3, "X4": x4}}}
    Path(a.out).write_text(json.dumps(out))
    print(f"[calib_run] n={len(df)} nse={out['nse']:.4f} kge={out['kge']:.4f}")


if __name__ == "__main__":
    main()

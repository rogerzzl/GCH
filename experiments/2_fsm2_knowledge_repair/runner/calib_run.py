#!/usr/bin/env python
"""FSM2 sealed test — runner-mode eval wrapper (thin metrics wrapper, same role as E1/Test C's calib_run.py).

Reads the candidate vector from KDT_CALIB_PARAMS (JSON {name: value}), writes every entry VERBATIM into
the FSM2 `&params` namelist (name = value; FSM2's Fortran namelist decides whether the name exists — an
unknown name is a runtime error, which is the model's own verdict on a hallucinated parameter), runs the
FSM2 binary compiled for this test (bin/FSM2, default compil.sh physics), takes the hour-0 `snw` value
per day (same daily sampling as the KI's validation), and scores it against the SNOTEL 652 daily SWE.

Split (KDT_CALIB_SPLIT, set by the kit): calibration = WY2016-2018 (2015-10-01..2018-09-30),
holdout = WY2019-2020 (2018-10-01..2020-09-30), unset = full 5-year window. The model is always run
over the full window (cold start 2015-10-01, snow-free); only the SCORED days change.

IO: each eval runs in a private /dev/shm scratch dir (FSM2 writes ~15 MB of hourly output per run; 15 parallel
searches on disk1 were IO-bound at ~10 s/eval in the first attempt). After scoring, the model output is deleted;
only the namelist (kdt_params record) is kept under <workdir>/eval_<id>.nlst.txt.

Emitted metrics: nse, kge, r (pattern metrics the kit can use as determining metric), plus rmse_mm,
nrmse, bias_mm, pbias_pct, n as information (non-activating key names, mirroring Test C where only
nse/kge were emitted so the objective is exactly the authored pattern metric). No unit conversion of any
kind is applied: the contract's value IS the namelist value.
"""
import argparse, json, os, subprocess, sys
from pathlib import Path
import shutil, tempfile
import numpy as np

HERE = Path(__file__).resolve().parent
BIN = HERE / "bin" / "FSM2"
MET = HERE / "data" / "met_MtRose.txt"
OBS = HERE / "data" / "obs_swe_mm_daily.csv"
LAT = 39.32
SPLITS = {"calibration": ("2015-10-01", "2018-09-30"),
          "holdout": ("2018-10-01", "2020-09-30"),
          "full": ("2015-10-01", "2020-09-30")}


def nse(sim, obs):
    return 1.0 - np.sum((sim - obs) ** 2) / np.sum((obs - obs.mean()) ** 2)


def kge(sim, obs):
    r = np.corrcoef(sim, obs)[0, 1]
    alpha = sim.std(ddof=0) / obs.std(ddof=0)
    beta = sim.mean() / obs.mean()
    return 1.0 - np.sqrt((r - 1) ** 2 + (alpha - 1) ** 2 + (beta - 1) ** 2)


_OBS_CACHE = None


def _load_obs():
    """obs_swe_mm_daily.csv -> (YYYYMMDD int keys, SWE mm) with numpy only (no pandas import per eval)."""
    global _OBS_CACHE
    if _OBS_CACHE is None:
        keys, vals = [], []
        with open(OBS) as f:
            next(f)
            for line in f:
                d, v = line.strip().split(",")
                keys.append(int(d.replace("-", "")))
                vals.append(float(v) if v else np.nan)
        _OBS_CACHE = (np.asarray(keys, dtype=np.int64), np.asarray(vals, dtype=float))
    return _OBS_CACHE


def fmt(v):
    if isinstance(v, bool):
        return ".true." if v else ".false."
    if isinstance(v, int):
        return str(v)
    return repr(float(v))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--params-json", default=None, help="override KDT_CALIB_PARAMS (for the reference run)")
    a = ap.parse_args()

    pf = a.params_json or os.environ.get("KDT_CALIB_PARAMS")
    if not pf or not Path(pf).exists():
        print("no KDT_CALIB_PARAMS", file=sys.stderr); sys.exit(2)
    p = json.loads(Path(pf).read_text())

    eid = os.environ.get("KDT_CALIB_EVAL_ID", "0")
    Path(a.workdir).mkdir(parents=True, exist_ok=True)
    shm = Path("/dev/shm") if Path("/dev/shm").is_dir() else Path(tempfile.gettempdir())
    rd = Path(tempfile.mkdtemp(prefix=f"fsm2s_{eid}_", dir=shm))
    # 70-char namelist string limit: keep the met file as a short relative name in the run dir
    os.symlink(MET, rd / "met.txt")
    lines = ["&params"] + [f"  {k} = {fmt(v)}" for k, v in p.items()] + ["/"]
    nlst = "\n".join(lines) + f"""
&gridpnts
  Npnts = 1
/
&gridlevs
/
&drive
  met_file = 'met.txt'
  dt = 3600
  lat = {LAT}
  zT = 2
  zU = 10
/
&veg
  alb0 = 0.15
  vegh = 0.00
  VAI  = 0.00
/
&initial
  Tprf = 271.15, 272.15, 273.15, 274.15
/
&outputs
  runid = 'run_'
/
"""
    (rd / "nlst.txt").write_text(nlst)
    (Path(a.workdir) / f"eval_{eid}.nlst.txt").write_text(nlst)      # the small record kept on disk
    try:
        with open(rd / "nlst.txt") as fin:
            r = subprocess.run([str(BIN)], stdin=fin, cwd=rd, capture_output=True, text=True)
        stat = rd / "run_stat.txt"
        if r.returncode != 0 or not stat.exists() or stat.stat().st_size == 0:
            (Path(a.workdir) / f"eval_{eid}.fsm2_error.txt").write_text(r.stdout[-4000:] + "\n--- stderr ---\n" + r.stderr[-4000:])
            print(f"FSM2 failed rc={r.returncode}: {r.stderr[-800:]}", file=sys.stderr)
            sys.exit(3)
        # parse stat.txt: year month day hour snd snw svg Tsoil(4) Tsrf Tveg
        arr = np.loadtxt(stat, usecols=(0, 1, 2, 3, 5))
    finally:
        shutil.rmtree(rd, ignore_errors=True)
    if arr.ndim != 2 or arr.shape[0] < 24:
        print("stat.txt too short", file=sys.stderr); sys.exit(3)
    arr = arr[arr[:, 3] == 0.0]                     # hour-0 value per day (same sampling as the KI validation)
    sim_key = (arr[:, 0] * 10000 + arr[:, 1] * 100 + arr[:, 2]).astype(np.int64)
    sim_val = arr[:, 4]
    obs_key, obs_val = _load_obs()
    split = os.environ.get("KDT_CALIB_SPLIT") or "full"
    lo, hi = SPLITS.get(split, SPLITS["full"])
    lo_k, hi_k = int(lo.replace("-", "")), int(hi.replace("-", ""))
    common, ia, ib = np.intersect1d(sim_key, obs_key, return_indices=True)
    sel = (common >= lo_k) & (common <= hi_k)
    s = sim_val[ia][sel]; o = obs_val[ib][sel]
    ok = np.isfinite(o)
    s, o = s[ok], o[ok]
    n_days = int(len(s))
    if n_days < 30 or not np.all(np.isfinite(s)):
        print("no finite simulated SWE", file=sys.stderr); sys.exit(3)
    rmse = float(np.sqrt(np.mean((s - o) ** 2)))
    out = {"nse": float(nse(s, o)), "kge": float(kge(s, o)), "r": float(np.corrcoef(s, o)[0, 1]),
           "rmse_mm": rmse, "nrmse": rmse / float(o.std(ddof=0)), "bias_mm": float(np.mean(s - o)),
           "pbias_pct": float(100.0 * np.sum(s - o) / np.sum(o)), "n": n_days, "split": split,
           "peak_swe_obs_mm": float(o.max()), "peak_swe_sim_mm": float(s.max()),
           "__kdt__": {"applied_params": {k: (float(v) if not isinstance(v, bool) else v) for k, v in p.items()}}}
    Path(a.out).write_text(json.dumps(out))
    print(f"[calib_run] split={split} n={n_days} nse={out['nse']:.4f} kge={out['kge']:.4f} r={out['r']:.4f} pbias={out['pbias_pct']:.1f}%")


if __name__ == "__main__":
    main()

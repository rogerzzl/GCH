#!/usr/bin/env python3
"""MODFLOW 6 -- Sagehen Creek MULTI-VARIABLE calibration runner (programmatic, NOT an agent).

    python3 tools/calib_run.py --workdir <fresh_dir> --out <metrics.json>

TARGET CASE (pinned; this runner scores THIS watershed + gauge and no other)
---------------------------------------------------------------------------
  case_id   USGS:10343500
  model     ex-gwf-sagehen -- MODFLOW 6's own documented Sagehen Creek example
            (Niswonger / Markstrom Sagehen watershed, Sierra Nevada, CA): a
            1-layer 73x81 90 m GWF grid coupled to a 213-reach SFR stream
            network, UZF infiltration forcing (399 daily stress periods), MVR
            routing rejected infiltration + GW discharge to SFR, DRN + CHD
            boundaries. The SFR outlet reach (rno 213) is the stream leaving
            the watershed at the USGS gauge.
  gauge     USGS 10343500 "SAGEHEN C NR TRUCKEE CA" (39.43155 N, -120.23795 W),
            drainage area 10.5 sq mi (~27.2 km2). Daily mean streamflow
            (NWIS dv, parameter 00060), full record 1953-10-01..2026-08-22,
            26624 days. Baseflow separated by the Lyne-Hollick recursive
            digital filter (alpha 0.925, 3 passes), BFI 0.598.

MULTI-VARIABLE TARGETS (two REAL observed variables from the same gauge that
jointly constrain the groundwater / surface-water system):
  * streamflow -- total daily flow at the gauge.
  * baseflow   -- the Lyne-Hollick baseflow component = the integrated
                  groundwater-discharge signature (the head-flux observable).
Both are compared as FLOW-DURATION CURVES (magnitude/distribution), which is
PHASE-INDEPENDENT: the ex-gwf-sagehen forcing sequence is a representative
annual cycle, NOT aligned to specific NWIS calendar dates, so a date-by-date
hydrograph comparison would be meaningless. The FDC comparison scores whether
the model reproduces the observed flow + baseflow REGIME (magnitude + shape).

HEAD NOTE (honest): USGS NWIS carries NO groundwater water-level (head) records
in or near the Sagehen watershed -- the legacy gwlevels service is
decommissioned and every NWIS GW site in/around the basin is water-quality-only
(verified). A real-observation HEAD calibration is therefore not possible from
NWIS for this watershed. The runner still SAMPLES the simulated water table at
the near-stream active cells and reports it as a DIAGNOSTIC in
__kdt__.head_diagnostic (the head-sampling machinery is in place and would score
a head objective the moment a head dataset is supplied), but head is NOT a
scored target here. The two scored targets are streamflow + baseflow.

CALIBRATED PARAMETERS -- the K / recharge / streambed levers the groundwater
head-flux literature calibrates:
  k_low_mult   multiplier on the low-K (upland/bedrock) NPF zones (K<=0.05 m/d)
  k_high_mult  multiplier on the high-K (valley/alluvial) NPF zones (K>=0.1 m/d)
  rch_mult     multiplier on UZF infiltration (recharge) in every stress period
  sfr_kmult    multiplier on SFR streambed hydraulic conductivity (stream-aquifer
               conductance)

INJECTION MODE: runner. The kit writes the candidate vector to a JSON file and
sets KDT_CALIB_PARAMS to its path; THIS script applies it by TEXT SURGERY on a
fresh copy of the byte-pinned pristine model, then READS every applied value
BACK OUT of the written MF6 input files (via flopy) and asserts each lever
actually moved by the requested multiplier before mf6 is allowed to run. mf6 is
the real USGS binary; nothing about the forward model is reimplemented.

FAIL-CLOSED: any failure -- altered staged input, unknown/non-finite parameter,
a lever that does not read back at the requested multiplier, an mf6 error, a
truncated run, a non-finite metric, or an observation file whose sha256 does not
match the pinned contract -- exits NONZERO with NO metrics file written (a
missing metrics file is scored +inf by the kit; a fake pass is impossible).

ENV
    KDT_CALIB_PARAMS  path to {"name": value, ...} (runner mode)
    KDT_CALIB_SPLIT   "calibration" | "holdout" | unset(full record)
"""
from __future__ import annotations
import argparse, hashlib, json, math, os, re, shutil, subprocess, sys
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
KI = HERE.parent
MODEL_SRC = KI / "model"                      # pristine, byte-pinned mf6 inputs
OBS_DIR = KI / "obs"
MF6 = "<model_server>/models/MODFLOW6/bin/mf6"
SIM_NAME = "ex-gwf-sagehen"

# ---- pinned target case ----
CASE_ID = "USGS:10343500"
GAUGE = "10343500"
GAUGE_NAME = "SAGEHEN C NR TRUCKEE CA"
GAUGE_LAT, GAUGE_LON = 39.43155, -120.23795
OUTLET_REACH = 213                            # SFR rno leaving the watershed
SPINUP_DAYS = 30                              # unscored model warm-up
NPER = 399

# ---- observed FDC contract (recomputed from the raw CSVs each eval; the CSVs
#      are sha256-pinned so a changed/replaced series cannot be scored) ----
DV_CSV = OBS_DIR / "sagehen_10343500_dv_00060.csv"
BF_CSV = OBS_DIR / "sagehen_baseflow.csv"
DV_SHA256 = "98dfa47e50c74022578826f1041eefaab26efdb1ccc940d4d36b3f0aa45ea5e0"
BF_SHA256 = "f66ef7f3447d8ae4a59ac3169348ad80965dd7ee13af6feb5fe29bf9ac797ef8"
REC_FIRST, REC_LAST, REC_N = "1953-10-01", "2026-08-22", 26624
SPLIT_MID = "1990-03-13"                      # midpoint of the record (blocked temporal split)
PCT = [1, 2, 5, 10, 15, 20, 25, 30, 40, 50, 60, 70, 75, 80, 85, 90, 95, 98, 99]

# ---- parameter pool (must match calibration.yaml) ----
PARAM_NAMES = ["k_low_mult", "k_high_mult", "rch_mult", "sfr_kmult"]
DEFAULTS = {"k_low_mult": 1.0, "k_high_mult": 1.0, "rch_mult": 1.0, "sfr_kmult": 1.0}
RANGES = {"k_low_mult": (0.2, 5.0), "k_high_mult": (0.2, 5.0),
          "rch_mult": (0.4, 1.5), "sfr_kmult": (0.1, 10.0)}
K_THRESH = 0.05                               # low-K zone if base K <= this
READBACK_RTOL = 1e-4


class Fail(Exception):
    pass


# --------------------------------------------------------------------------- #
def sha256_file(p):
    h = hashlib.sha256(); h.update(Path(p).read_bytes()); return h.hexdigest()


def load_requested():
    pf = os.environ.get("KDT_CALIB_PARAMS")
    if not pf:
        return dict(DEFAULTS), False
    p = Path(pf)
    if not p.is_file():
        raise Fail(f"KDT_CALIB_PARAMS points at a missing file: {pf}")
    raw = json.loads(p.read_text())
    if not isinstance(raw, dict):
        raise Fail("KDT_CALIB_PARAMS JSON must be an object {name: value}")
    unknown = sorted(set(raw) - set(PARAM_NAMES))
    if unknown:
        raise Fail(f"unknown calibration parameter(s): {unknown}; known {PARAM_NAMES}")
    vec = dict(DEFAULTS)
    for k, v in raw.items():
        fv = float(v)
        if not math.isfinite(fv):
            raise Fail(f"parameter {k!r} not finite: {v!r}")
        lo, hi = RANGES[k]
        if not (lo - 1e-9 <= fv <= hi + 1e-9):
            raise Fail(f"parameter {k}={fv} outside declared range [{lo},{hi}]")
        vec[k] = fv
    return vec, True


# --------------------------------------------------------------------------- #
# text-surgery injection (fast; ~11 s vs ~106 s for a full flopy rewrite)
# --------------------------------------------------------------------------- #
def _fmt(v):
    return repr(float(v))


def _all_num(toks):
    try:
        [float(t) for t in toks]; return True
    except ValueError:
        return False


def _scale_npf_k(path, k_low, k_high, thresh=K_THRESH):
    lines = Path(path).read_text().split("\n")
    out = []; i = 0
    while i < len(lines):
        s = lines[i].strip()
        out.append(lines[i])
        if s in ("k", "k33"):
            i += 1; out.append(lines[i])          # INTERNAL/CONSTANT header line
            i += 1
            while i < len(lines):
                toks = lines[i].split()
                if not toks or not _all_num(toks):
                    break
                nv = []
                for t in toks:
                    v = float(t)
                    if v <= 0:
                        nv.append(t)
                    else:
                        nv.append(_fmt(v * (k_low if v <= thresh else k_high)))
                indent = lines[i][:len(lines[i]) - len(lines[i].lstrip())]
                out.append(indent + "  ".join(nv))
                i += 1
            continue
        i += 1
    Path(path).write_text("\n".join(out))


def _scale_sfr_rhk(path, mult):
    lines = Path(path).read_text().split("\n"); out = []; inpd = False
    for ln in lines:
        s = ln.strip()
        if s.startswith("BEGIN packagedata"):
            inpd = True; out.append(ln); continue
        if s.startswith("END packagedata"):
            inpd = False; out.append(ln); continue
        toks = s.split()
        if inpd and s:
            try:
                [float(x) for x in toks[:11]]
            except (ValueError, IndexError):
                out.append(ln); continue
            toks[9] = _fmt(float(toks[9]) * mult)          # rhk column
            indent = ln[:len(ln) - len(ln.lstrip())]
            out.append(indent + "  ".join(toks))
        else:
            out.append(ln)
    Path(path).write_text("\n".join(out))


def _scale_uzf_finf(path, mult):
    lines = Path(path).read_text().split("\n"); out = []; inper = False
    for ln in lines:
        s = ln.strip()
        if re.match(r"BEGIN period", s):
            inper = True; out.append(ln); continue
        if re.match(r"END period", s):
            inper = False; out.append(ln); continue
        if inper and s and _all_num(s.split()):
            t = s.split()
            t[1] = _fmt(float(t[1]) * mult)                # finf column
            indent = ln[:len(ln) - len(ln.lstrip())]
            out.append(indent + " ".join(t))
        else:
            out.append(ln)
    Path(path).write_text("\n".join(out))


def apply_and_readback(model_dir, vec):
    """Apply the 4 multipliers by text surgery, then read the written MF6 inputs
    back with flopy and ASSERT each lever moved by the requested multiplier."""
    import flopy
    _scale_npf_k(f"{model_dir}/{SIM_NAME}.npf", vec["k_low_mult"], vec["k_high_mult"])
    _scale_sfr_rhk(f"{model_dir}/{SIM_NAME}.sfr", vec["sfr_kmult"])
    _scale_uzf_finf(f"{model_dir}/{SIM_NAME}.uzf", vec["rch_mult"])

    # baseline (pristine) values to compare the ratio against
    base = flopy.mf6.MFSimulation.load(sim_ws=str(MODEL_SRC), verbosity_level=0).get_model()
    cur = flopy.mf6.MFSimulation.load(sim_ws=str(model_dir), verbosity_level=0).get_model()

    bk = np.asarray(base.npf.k.array); ck = np.asarray(cur.npf.k.array)
    low = (bk > 0) & (bk <= K_THRESH); high = bk >= 0.1
    r_low = float(np.median(ck[low] / bk[low]))
    r_high = float(np.median(ck[high] / bk[high]))
    r_rhk = float(np.median(cur.sfr.packagedata.array['rhk'] / base.sfr.packagedata.array['rhk']))
    bfin = base.uzf.perioddata.get_data()[1]['finf'].astype(float)
    cfin = cur.uzf.perioddata.get_data()[1]['finf'].astype(float)
    nz = bfin > 0
    r_finf = float(np.median(cfin[nz] / bfin[nz]))

    applied = {"k_low_mult": r_low, "k_high_mult": r_high,
               "rch_mult": r_finf, "sfr_kmult": r_rhk}
    for name, got in applied.items():
        want = vec[name]
        if not math.isclose(got, want, rel_tol=READBACK_RTOL, abs_tol=1e-6):
            raise Fail(f"read-back FAILED for {name}: requested x{want} but the written "
                       f"MF6 inputs carry x{got} -- injection did not reach the model")
    # richer provenance: what K actually became
    applied["_k_zone_values_m_per_d"] = sorted(round(float(x), 6) for x in np.unique(ck[ck > 0]))
    return applied


# --------------------------------------------------------------------------- #
def run_mf6(model_dir):
    p = subprocess.run([MF6], cwd=model_dir, capture_output=True, text=True)
    lst = Path(model_dir) / "mfsim.lst"
    txt = lst.read_text(errors="replace") if lst.exists() else ""
    if p.returncode != 0 or "Normal termination" not in txt:
        raise Fail(f"mf6 did not terminate normally (rc={p.returncode}).\n"
                   f"stdout tail:\n{p.stdout[-1500:]}")
    return txt


def check_run_health(model_dir, lst_txt):
    health = {"normal_termination": "Normal termination" in lst_txt}
    nconv = lst_txt.count("FAILED TO CONVERGE")
    health["convergence_failures"] = nconv
    if nconv > 0:
        raise Fail(f"run-health: {nconv} convergence failures")
    hds = Path(model_dir) / f"{SIM_NAME}.hds"
    sfrb = Path(model_dir) / f"{SIM_NAME}.sfr.bud"
    for f in (hds, sfrb):
        if not f.exists() or f.stat().st_size == 0:
            raise Fail(f"run-health: mf6 wrote no/empty {f.name}")
    health["hds_bytes"] = hds.stat().st_size
    health["sfr_bud_bytes"] = sfrb.stat().st_size
    return health


# --------------------------------------------------------------------------- #
def sim_outlet_q(model_dir):
    """Simulated total streamflow leaving the SFR network (m3/s), per period."""
    import flopy.utils.binaryfile as bf
    sfr = bf.CellBudgetFile(f"{model_dir}/{SIM_NAME}.sfr.bud")
    eo = sfr.get_data(text='EXT-OUTFLOW')
    q = np.array([sum(abs(float(r['q'])) for r in eo[t]) for t in range(len(eo))]) / 86400.0
    if len(q) != NPER:
        raise Fail(f"expected {NPER} periods of SFR outflow, got {len(q)}")
    return q


def lyne_hollick(flow, alpha=0.925, passes=3):
    """Identical filter used to separate the OBSERVED baseflow (alpha 0.925, 3 passes)."""
    q = np.asarray(flow, float).copy(); n = len(q); b = q.copy()
    for p in range(passes):
        prev = b.copy(); qff = np.zeros(n)
        if p % 2 == 0:
            for i in range(1, n):
                qff[i] = alpha * qff[i - 1] + (1 + alpha) / 2.0 * (prev[i] - prev[i - 1])
                b[i] = max(min(prev[i] - qff[i], prev[i]), 0.0)
            b[0] = prev[0]
        else:
            for i in range(n - 2, -1, -1):
                qff[i] = alpha * qff[i + 1] + (1 + alpha) / 2.0 * (prev[i] - prev[i + 1])
                b[i] = max(min(prev[i] - qff[i], prev[i]), 0.0)
            b[n - 1] = prev[n - 1]
    return b


def fdc(v, pct=PCT):
    v = np.asarray(v, float); v = v[v >= 0]
    return np.array([np.percentile(v, 100 - p) for p in pct])


def head_diagnostic(model_dir):
    """Simulated water table at the near-stream active cells (NOT scored -- no NWIS
    head obs exist for Sagehen; reported so the head-sampling machinery is visible)."""
    try:
        import flopy, flopy.utils.binaryfile as bf
        gwf = flopy.mf6.MFSimulation.load(sim_ws=str(model_dir), verbosity_level=0).get_model()
        top = np.asarray(gwf.dis.top.array)
        hds = bf.HeadFile(f"{model_dir}/{SIM_NAME}.hds")
        h = hds.get_data(totim=hds.get_times()[-1])[0]      # layer 0
        # SFR reach cells
        pd = gwf.sfr.packagedata.array
        cells = [(int(r['cellid'][1]), int(r['cellid'][2])) for r in pd]
        dtw = []
        for (rr, cc) in cells:
            hv = h[rr, cc]
            if hv < 1e29:
                dtw.append(float(top[rr, cc] - hv))
        dtw = np.array(dtw)
        active = h[h < 1e29]
        return {"n_stream_cells": len(dtw),
                "depth_to_water_near_stream_m": {
                    "mean": round(float(dtw.mean()), 3), "min": round(float(dtw.min()), 3),
                    "max": round(float(dtw.max()), 3)},
                "water_table_elev_m": {"min": round(float(active.min()), 2),
                                       "max": round(float(active.max()), 2)},
                "note": "diagnostic only; no NWIS head obs exist for Sagehen"}
    except Exception as e:
        return {"error": str(e)}


# --------------------------------------------------------------------------- #
def load_obs_fdc(split):
    """Recompute the observed streamflow + baseflow FDCs from the sha256-pinned
    CSVs for the requested split window."""
    import pandas as pd
    if sha256_file(DV_CSV) != DV_SHA256:
        raise Fail("obs dv CSV sha256 mismatch -- the streamflow series changed/was replaced")
    if sha256_file(BF_CSV) != BF_SHA256:
        raise Fail("obs baseflow CSV sha256 mismatch -- the baseflow series changed/was replaced")
    df = pd.read_csv(BF_CSV, parse_dates=['date']).sort_values('date').reset_index(drop=True)
    if len(df) != REC_N:
        raise Fail(f"obs baseflow rows {len(df)} != declared {REC_N}")
    if str(df['date'].min().date()) != REC_FIRST or str(df['date'].max().date()) != REC_LAST:
        raise Fail("obs record span != declared")
    mid = np.datetime64(SPLIT_MID)
    if split == "calibration":
        d = df[df['date'].values < mid]
    elif split == "holdout":
        d = df[df['date'].values >= mid]
    elif split == "":
        d = df
    else:
        raise Fail(f"unrecognised KDT_CALIB_SPLIT={split!r}")
    return (fdc(d['total_m3s']), fdc(d['baseflow_lyne_hollick_m3s']), len(d),
            float(d['total_m3s'].mean()), float(d['baseflow_lyne_hollick_m3s'].mean()))


def metrics_pair(obs, sim):
    o = np.asarray(obs, float); s = np.asarray(sim, float)
    nse = 1 - np.sum((o - s) ** 2) / np.sum((o - o.mean()) ** 2)
    pbias = 100 * np.sum(s - o) / np.sum(o)
    r = float(np.corrcoef(o, s)[0, 1])
    kge = 1 - math.sqrt((r - 1) ** 2 + (s.std() / o.std() - 1) ** 2 + (s.mean() / o.mean() - 1) ** 2)
    # log-space NSE (low-flow sensitive)
    lo = np.log10(np.clip(o, 1e-4, None)); ls = np.log10(np.clip(s, 1e-4, None))
    lognse = 1 - np.sum((lo - ls) ** 2) / np.sum((lo - lo.mean()) ** 2)
    out = {"nse": float(nse), "pbias": float(pbias), "kge": float(kge),
           "r": r, "lognse": float(lognse)}
    for k, v in out.items():
        if not math.isfinite(v):
            raise Fail(f"non-finite metric {k}={v}")
    return out


# --------------------------------------------------------------------------- #
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    wd = Path(args.workdir).resolve(); wd.mkdir(parents=True, exist_ok=True)
    out_path = Path(args.out).resolve()
    if out_path.exists():
        out_path.unlink()                          # never leave a stale pass behind

    vec, injected = load_requested()
    split = (os.environ.get("KDT_CALIB_SPLIT") or "").strip().lower()

    # fresh model copy per candidate
    model_dir = wd / "model"
    if model_dir.exists():
        shutil.rmtree(model_dir)
    shutil.copytree(MODEL_SRC, model_dir)

    applied = apply_and_readback(model_dir, vec)
    lst_txt = run_mf6(model_dir)
    health = check_run_health(model_dir, lst_txt)

    # simulated flow + baseflow FDCs (drop spin-up)
    q = sim_outlet_q(model_dir)[SPINUP_DAYS:]
    qb = lyne_hollick(q)
    sim_sf, sim_bf = fdc(q), fdc(qb)

    obs_sf, obs_bf, n_obs, obs_mean_tot, obs_mean_bf = load_obs_fdc(split)
    m_sf = metrics_pair(obs_sf, sim_sf)
    m_bf = metrics_pair(obs_bf, sim_bf)

    scored_split = split if split else "full"
    scored_obs = (f"USGS:{GAUGE} ({GAUGE_NAME}, {GAUGE_LAT},{GAUGE_LON}) | "
                  f"streamflow+baseflow flow-duration curves ({len(PCT)} exceedance %) | "
                  f"split={scored_split} n_obs_days={n_obs} | "
                  f"obs mean total {obs_mean_tot:.4f} baseflow {obs_mean_bf:.4f} m3/s | "
                  f"NWIS dv 00060 + Lyne-Hollick BFI")

    metrics = {
        "streamflow": {"nse": m_sf["nse"], "pbias": m_sf["pbias"], "kge": m_sf["kge"],
                       "r": m_sf["r"], "lognse": m_sf["lognse"],
                       "sim_mean_m3s": round(float(q.mean()), 5)},
        "baseflow": {"nse": m_bf["nse"], "pbias": m_bf["pbias"], "kge": m_bf["kge"],
                     "r": m_bf["r"], "lognse": m_bf["lognse"],
                     "sim_mean_m3s": round(float(qb.mean()), 5)},
        "scored_split": scored_split,
        "n_obs_days": n_obs,
        "run_health": health,
        "__kdt__": {
            "applied_params": {k: applied[k] for k in PARAM_NAMES},
            "applied_detail": {"k_zone_values_m_per_d": applied["_k_zone_values_m_per_d"]},
            "case_id": CASE_ID,
            "scored_obs": scored_obs,
            "injection_mode": "runner",
            "params_injected_from_env": injected,
            "target_vars": ["streamflow", "baseflow"],
            "obs_shape_by_var": {"streamflow": "flow_duration_curve",
                                 "baseflow": "flow_duration_curve"},
            "head_diagnostic": head_diagnostic(model_dir),
            "sim_streamflow_fdc": [round(float(x), 5) for x in sim_sf],
            "sim_baseflow_fdc": [round(float(x), 5) for x in sim_bf],
            "obs_streamflow_fdc": [round(float(x), 5) for x in obs_sf],
            "obs_baseflow_fdc": [round(float(x), 5) for x in obs_bf],
        },
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(out_path.suffix + f".tmp.{os.getpid()}")
    tmp.write_text(json.dumps(metrics, ensure_ascii=False, indent=1))
    os.replace(tmp, out_path)
    print(json.dumps({"streamflow": metrics["streamflow"], "baseflow": metrics["baseflow"],
                      "split": scored_split, "applied": {k: round(applied[k], 4) for k in PARAM_NAMES}},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Fail as e:
        print(f"CALIB_RUN FAILED: {e}", file=sys.stderr)
        sys.exit(1)
    except Exception:
        import traceback; traceback.print_exc()
        sys.exit(2)

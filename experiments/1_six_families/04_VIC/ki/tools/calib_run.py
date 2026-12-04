#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MULTI-VARIABLE run+score of ONE VIC calibration candidate — Xixian (upper Huai).  NOT an agent.

    python tools/calib_run.py --workdir <wd> --out <metrics.json>

This is the tangnaihai runner (injection.mode: runner, calibration_kit v2) generalised to
score TWO targets at once:

  * OUT_DISCHARGE : Lohmann-routed daily discharge at 息县 / Xixian (CNGF station 50225601),
                    scored vs the china_water_level 淮河 daily txt.
  * OUT_EVAP      : VIC basin-mean MONTHLY actual ET (mm/day) over the 28 domain cells,
                    scored vs GLEAM 4.2a monthly actual evaporation (calib/gleam_xixian_monthly.csv,
                    basin-mean of the same 28 cells, mm/month -> monthly-mean mm/day).

WHY Xixian (temperate, non-reference).  Upper Huai mainstem headwater (~10,190 km2), monsoon
lowland, snow-free, CMFD-forced — a deliberately DIFFERENT regime from the data-sparse Tibetan
plateau case (SITE:tangnaihai).  It is NOT a VIC guardrail/reference basin: the guardrails are
Bengbu 51080 (Huai outlet) and Wangjiaba 51030 (structurally broken); Xixian 50225601 is a
distinct upstream gauge.  The scientific question this MV case answers: is VIC's over-evaporation
(+78% ET bias at Tangnaihai, an irreducible discharge/ET conflict) plateau/forcing-specific, or a
general VIC structural bias that also shows up in a temperate CMFD-forced basin?

CONTRACT (unchanged from the tangnaihai runner except the two-target metrics block)
-----------------------------------------------------------------------------------
The kit hands a candidate vector at env KDT_CALIB_PARAMS ({"name": value, ...}); we
INJECT each value into a PRIVATE per-eval copy of the artifact the binary opens (VIC soil
table, veg param file, veg library, a CONSTANTS file), READ every value BACK (write/read
disagreement => exit nonzero, NO metrics file), run the REAL binaries (vic_classic.exe then
route_1.0/src/rout) over the KI-prepared Xixian domain/forcing/routing, and score.

The prepared, read-only artifacts (grid / soil / veg / CMFD forcing / routing network) live under
outputs/xixian_2005_2010_025deg/ and are produced ONCE by the KI's s1..s5 stage tools; this script
never rebuilds inputs per eval (see run_and_score_xixian.py for the one-time prepare driver).

Metrics emitted (VAR-SCOPED, plus a FLAT discharge mirror for module certification):
    {
      "nse":.., "kge":.., "pbias":.., "r":.., "rmse":..,           # FLAT = OUT_DISCHARGE (headline)
      "OUT_DISCHARGE": {"nse":.., "kge":.., "pbias":.., "r":.., "rmse":..},
      "OUT_EVAP":      {"nse":.., "kge":.., "pbias":.., "r":.., "rmse":..},
      "__kdt__": {"applied_params":{..echo ALL handed keys..}, "case_id":"SITE:xixian",
                  "scored_obs": "<gauge> :: <GLEAM>", "run_health":{...}, ...}
    }
objectives.py reads metrics[var][metric_key]; certify_runner reads the flat headline nse and
__kdt__.case_id; the kit's runner-gate reads __kdt__.applied_params.  KDT_CALIB_SPLIT is honored
for BOTH variables (same score window).

Any failure at any stage: write nothing, exit nonzero (kit scores +inf, never a fake pass).
--out is deleted before any work; the final write is atomic (tmp + os.replace).

Splits (env KDT_CALIB_SPLIT).  Simulation is ALWAYS 2005-01-01..2010-12-31 (the full CMFD
forcing on disk), spinup 2005-2006; only the SCORE window changes:
    calibration : score 2007-01-01..2008-12-31   (discharge daily + ET 24 months)
    holdout     : score 2009-01-01..2010-12-31   (discharge daily + ET 24 months)
    (unset)     : score 2007-01-01..2010-12-31   (discharge daily + ET 48 months)
GLEAM monthly ET covers exactly 2007-2010 on disk, so the ET score window == the discharge one.
"""
from __future__ import annotations

import argparse
import errno
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, "<toolkit>/auto_dissect_multi_agent")
from ki_tools_common.metrics import all_metrics          # noqa: E402

# ---------------------------------------------------------------------------
# Prepared, read-only artifacts of the validated Xixian real_case run (one-time prepare;
# NONE rebuilt here).  Mirrors the tangnaihai runner, repointed at the Xixian domain.
# ---------------------------------------------------------------------------
BASE = "<model_server>"
BASIN, STA = "xixian", "XX"
DOM = "xixian_2005_2010_025deg"
BDIR = f"{BASE}/outputs/{DOM}"

SOIL_SRC = f"{BDIR}/vic_temp/soil/SOIL_PARAM_COMPLETE.txt"
VEG_SRC = f"{BDIR}/vic_temp/veg/vic_veg_param_final.txt"
VEGLIB_SRC = f"{BASE}/data/vic_param/veglib.LDAS"
GP_SRC = f"{BDIR}/vic_temp/global_param_{DOM}.txt"
FORCING_SRC = f"{BDIR}/vic_temp/forcing/forcing_final"
FORCING_PREFIX = f"{BASIN}_0.25deg_"
ROUT_SRC = f"{BDIR}/routing_param"

# GLEAM basin-mean monthly ET (mm/day), shipped in the KI (calib/gleam_xixian_monthly.csv).
KI_ROOT = Path(__file__).resolve().parent.parent
GLEAM_CSV = str(KI_ROOT / "calib" / "gleam_xixian_monthly.csv")

# Keyed unit-hydrograph + forcing caches, Xixian-scoped (never clash with tangnaihai).
UH_CACHE_DIR = os.environ.get("KDT_VIC_UH_CACHE", "/dev/shm/kdt_vic_xixian_calib/uh_s")
FORCING_CACHE = "/dev/shm/kdt_vic_xixian_calib/forcing_final"

VIC_EXE = f"{BASE}/model/VIC-5.1.0/vic/drivers/classic/vic_classic.exe"
ROUT_EXE = f"{BASE}/model/route_1.0/src/rout"

# ---------------------------------------------------------------------------
# TARGET CASE — pinned, not configurable.  load_obs() re-derives station identity FROM THE
# FILE and refuses to score anything else; __kdt__.case_id/scored_obs are built from it.
# ---------------------------------------------------------------------------
OBS_FILE = "<data_store>/china_water_level/淮河txt/息县.txt"

TARGET_CASE = {
    "case_id": "SITE:xixian",
    "dataset": "CNGF (china_water_level) 淮河txt",
    "obs_file": OBS_FILE,
    "station_code": 50225601,
    "station_name": "息县",
    "variable": "Q",
    "units": "m3 s-1",
    "missing_sentinel": -99.0,
    "gauge_lon": 114.73,
    "gauge_lat": 32.34,
    "routed_station_id": STA,
}
CASE_BY_STATION = {50225601: "SITE:xixian"}

# Values derived from the restricted gauge record are withheld in the public archive (None).
# Declared discharge obs envelope per split (fingerprints computed from the 息县 txt; Q is a
# float column so sum/mean carry the identity, min/max/day-count corroborate).
OBS_ENVELOPE = {
    "calibration": {"n_days": 731,  "q_min": None, "q_max": None,
                    "q_sum": None, "q_mean": None},
    "holdout":     {"n_days": 730,  "q_min": None, "q_max": None,
                    "q_sum": None,  "q_mean": None},
    "_both":       {"n_days": 1461, "q_min": None, "q_max": None,
                    "q_sum": None, "q_mean": None},
}
# Declared GLEAM ET obs envelope per split — month count only (GLEAM is a fixed shipped CSV).
ET_ENVELOPE = {"calibration": 24, "holdout": 24, "_both": 48}

SPINUP_YEAR = 2005
# Simulation ALWAYS spans the full CMFD forcing on disk (2005-2010); only the score window moves.
SPLITS = {
    "calibration": {"sim": (2005, 2010), "score": ("2007-01-01", "2008-12-31")},
    "holdout":     {"sim": (2005, 2010), "score": ("2009-01-01", "2010-12-31")},
    "_both":       {"sim": (2005, 2010), "score": ("2007-01-01", "2010-12-31")},
}

# 0-indexed columns of the VIC 5 classic 3-layer soil parameter table (53 columns).
C_BINFILT, C_DS, C_DSMAX, C_WS = 4, 5, 6, 7
C_EXPT = [9, 10, 11]
C_INIT_MOIST = [18, 19, 20]
C_DEPTH = [22, 23, 24]
C_DP = 26

DEFAULTS = {
    "binfilt": 0.3, "expt_scale": 1.0,
    "Ds": 0.02, "Dsmax": 10.0, "Ws": 0.7,
    "depth1": 0.1, "depth2": 0.3, "depth3": 1.5,
    "lai_scale": 1.0, "rmin_scale": 1.0,
    "new_snow_albedo": 0.85, "snow_alb_accum_a": 0.94, "snow_alb_thaw_a": 0.82,
    "rout_velocity": 1.5, "rout_diffusivity": 800.0,
}
SNOW_KEYS = {"new_snow_albedo": "SNOW_NEW_SNOW_ALB",
             "snow_alb_accum_a": "SNOW_ALB_ACCUM_A",
             "snow_alb_thaw_a": "SNOW_ALB_THAW_A"}

RTOL = 1e-9
FMT = "%.12g"


class Fail(Exception):
    """Anything that must produce NO metrics file."""


def die(msg: str, code: int = 1):
    print(f"[calib_run] FAIL: {msg}", file=sys.stderr, flush=True)
    sys.exit(code)


def _close(a: float, b: float) -> bool:
    return math.isclose(float(a), float(b), rel_tol=RTOL, abs_tol=1e-12)


# ---------------------------------------------------------------------------
# one-time prepare steps, shared by every eval
# ---------------------------------------------------------------------------
def stage_forcing() -> str:
    if os.environ.get("KDT_VIC_FORCING_CACHE", "1") != "1":
        return f"{FORCING_SRC}/{FORCING_PREFIX}"
    done = Path(FORCING_CACHE + ".complete")

    def _stale() -> bool:
        n_src = len(list(Path(FORCING_SRC).glob(f"{FORCING_PREFIX}*")))
        n_cache = len(list(Path(FORCING_CACHE).glob(f"{FORCING_PREFIX}*")))
        return n_src != n_cache

    try:
        if done.exists():
            if _stale():
                print("[calib_run] forcing cache cell count != source; rebuilding", flush=True)
                done.unlink(missing_ok=True)
                shutil.rmtree(FORCING_CACHE, ignore_errors=True)
            else:
                return f"{FORCING_CACHE}/{FORCING_PREFIX}"
        lock = Path(FORCING_CACHE + ".lock")
        lock.parent.mkdir(parents=True, exist_ok=True)
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
        except OSError as e:
            if e.errno != errno.EEXIST:
                raise
            for _ in range(600):
                if done.exists():
                    return f"{FORCING_CACHE}/{FORCING_PREFIX}"
                time.sleep(1)
            return f"{FORCING_SRC}/{FORCING_PREFIX}"
        try:
            tmp = FORCING_CACHE + ".partial"
            shutil.rmtree(tmp, ignore_errors=True)
            shutil.rmtree(FORCING_CACHE, ignore_errors=True)
            shutil.copytree(FORCING_SRC, tmp)
            os.replace(tmp, FORCING_CACHE)
            done.write_text("ok\n")
        finally:
            lock.unlink(missing_ok=True)
        return f"{FORCING_CACHE}/{FORCING_PREFIX}"
    except Exception as e:
        print(f"[calib_run] forcing staging skipped ({e}); using {FORCING_SRC}", flush=True)
        return f"{FORCING_SRC}/{FORCING_PREFIX}"


def uh_cache_path(v_txt: str, d_txt: str) -> str:
    return f"{UH_CACHE_DIR}/uh_v{v_txt}_d{d_txt}.uh_s"


def cached_uh_s(v_txt: str, d_txt: str) -> str | None:
    p = uh_cache_path(v_txt, d_txt)
    return p if os.path.exists(p) else None


def publish_uh_s(rdir: str, v_txt: str, d_txt: str):
    dst = uh_cache_path(v_txt, d_txt)
    if os.path.exists(dst):
        return
    built = sorted(Path(rdir).glob("*.uh_s"))
    if not built:
        return
    try:
        os.makedirs(UH_CACHE_DIR, exist_ok=True)
        tmp = f"{dst}.partial.{os.getpid()}"
        shutil.copy(built[0], tmp)
        os.replace(tmp, dst)
        print(f"[calib_run] published unit-hydrograph cache -> {dst!r}", flush=True)
    except OSError as e:
        print(f"[calib_run] could not publish uh_s cache ({e}); next eval will rebuild",
              flush=True)


def check_prepared():
    missing = [p for p in (SOIL_SRC, VEG_SRC, VEGLIB_SRC, GP_SRC, FORCING_SRC,
                           ROUT_SRC, VIC_EXE, ROUT_EXE, OBS_FILE, GLEAM_CSV)
               if not os.path.exists(p)]
    if missing:
        raise Fail(f"prepared artifact(s) absent: {missing}. Rebuild them once with the "
                   f"KI's s1_grid/s2_forcing/s3_soil/s4_veg/s5_routing stage tools "
                   f"(one-time prepare); calib_run.py never rebuilds inputs per eval.")


# ---------------------------------------------------------------------------
# injection + read-back (identical semantics to the tangnaihai runner)
# ---------------------------------------------------------------------------
def inject_soil(p: dict, dst: str) -> dict:
    with open(SOIL_SRC, "r") as fh:
        src = np.loadtxt(fh)
    if src.ndim != 2 or src.shape[1] != 53:
        raise Fail(f"unexpected soil table shape {src.shape}; expected (ncell, 53)")
    a = src.copy()

    a[:, C_BINFILT] = p["binfilt"]
    a[:, C_DS] = p["Ds"]
    a[:, C_DSMAX] = p["Dsmax"]
    a[:, C_WS] = p["Ws"]
    for c in C_EXPT:
        a[:, c] = src[:, c] * p["expt_scale"]

    for k, (cd, cm) in enumerate(zip(C_DEPTH, C_INIT_MOIST), start=1):
        new = float(p[f"depth{k}"])
        a[:, cm] = src[:, cm] * (new / src[:, cd])
        a[:, cd] = new

    tot = sum(float(p[f"depth{k}"]) for k in (1, 2, 3))
    if tot >= float(src[:, C_DP].min()):
        raise Fail(f"soil column {tot:.3f} m reaches the thermal damping depth "
                   f"{src[:, C_DP].min():.3f} m — infeasible (constraint should have caught it)")
    if (a[:, C_EXPT] <= 3.0).any():
        raise Fail(f"expt_scale {p['expt_scale']} drives expt <= 3.0, outside VIC's valid range")

    np.savetxt(dst, a, fmt=FMT, delimiter=" ")

    b = np.loadtxt(dst)
    if b.shape != src.shape:
        raise Fail("soil table changed shape on write")
    applied = {
        "binfilt": float(b[0, C_BINFILT]), "Ds": float(b[0, C_DS]),
        "Dsmax": float(b[0, C_DSMAX]), "Ws": float(b[0, C_WS]),
        "depth1": float(b[0, C_DEPTH[0]]), "depth2": float(b[0, C_DEPTH[1]]),
        "depth3": float(b[0, C_DEPTH[2]]),
    }
    for c in (C_BINFILT, C_DS, C_DSMAX, C_WS, *C_DEPTH):
        if not np.allclose(b[:, c], b[0, c], rtol=RTOL, atol=1e-12):
            raise Fail(f"soil column {c} is not uniform after write (tie soil_uniform broken)")
    ratios = b[:, C_EXPT] / src[:, C_EXPT]
    if float(ratios.max() - ratios.min()) > RTOL * max(1.0, float(ratios.max())):
        raise Fail("expt scale is not uniform after write")
    applied["expt_scale"] = float(np.median(ratios))
    return applied


def inject_veg(p: dict, dst: str) -> dict:
    s = float(p["lai_scale"])
    src_vals, out = [], []
    with open(VEG_SRC, "r") as fh:
        veg_lines = fh.readlines()
    for line in veg_lines:
        f = line.split()
        if len(f) == 12:
            v = [float(x) for x in f]
            src_vals.extend(v)
            out.append("  \t \t " + "\t".join(FMT % (x * s) for x in v) + "\n")
        else:
            out.append(line)
    if not src_vals:
        raise Fail("no 12-field monthly-LAI line found in the veg parameter file")
    Path(dst).write_text("".join(out))

    back = []
    for line in open(dst):
        f = line.split()
        if len(f) == 12:
            back.extend(float(x) for x in f)
    if len(back) != len(src_vals):
        raise Fail("veg LAI line count changed on write")
    src_a, back_a = np.asarray(src_vals), np.asarray(back)
    nz = src_a > 0
    if not nz.any():
        raise Fail("all LAI values are zero; lai_scale is unobservable")
    r = back_a[nz] / src_a[nz]
    if float(r.max() - r.min()) > RTOL * max(1.0, float(r.max())):
        raise Fail("LAI scale is not uniform after write")
    return {"lai_scale": float(np.median(r))}


def inject_veglib(p: dict, dst: str) -> dict:
    s = float(p["rmin_scale"])
    src_vals, back_vals, out = [], [], []
    with open(VEGLIB_SRC, "r") as fh:
        veglib_lines = fh.readlines()
    for line in veglib_lines:
        if line.lstrip().startswith("#") or not line.strip():
            out.append(line)
            continue
        f = line.rstrip("\n").split("\t")
        if len(f) < 4:
            raise Fail(f"veglib row has {len(f)} tab fields, expected >= 4")
        v = float(f[3])
        src_vals.append(v)
        f[3] = FMT % (v * s)
        back_vals.append(float(f[3]))
        out.append("\t".join(f) + "\n")
    if not src_vals:
        raise Fail("no class rows found in the veg library")
    Path(dst).write_text("".join(out))

    chk = []
    for line in open(dst):
        if line.lstrip().startswith("#") or not line.strip():
            continue
        chk.append(float(line.rstrip("\n").split("\t")[3]))
    if chk != back_vals:
        raise Fail("veglib Rmin did not round-trip")
    r = np.asarray(chk) / np.asarray(src_vals)
    if float(r.max() - r.min()) > RTOL * max(1.0, float(r.max())):
        raise Fail("Rmin scale is not uniform after write")
    return {"rmin_scale": float(np.median(r))}


def inject_constants(p: dict, dst: str) -> dict:
    Path(dst).write_text("".join(f"{key} {FMT % float(p[name])}\n"
                                 for name, key in SNOW_KEYS.items()))
    txt = Path(dst).read_text()
    applied = {}
    for name, key in SNOW_KEYS.items():
        m = re.search(rf"^{key}\s+(\S+)", txt, re.M)
        if not m:
            raise Fail(f"{key} not found in the constants file after write")
        applied[name] = float(m.group(1))
    return applied


def _rout_value_slots(lines: list[str]) -> dict:
    slots, i = {}, 3
    for key in ("velocity", "diffusion"):
        if i + 2 >= len(lines):
            raise Fail(f"rout_global.txt truncated before the {key} block")
        flag = lines[i + 1].strip().lower()
        if flag.startswith(".t"):
            raise Fail(f"rout_global.txt supplies a per-cell {key} GRID (flag {flag!r}); "
                       f"the scalar rout_{'velocity' if key == 'velocity' else 'diffusivity'} "
                       f"lever cannot address it")
        if not flag.startswith(".f"):
            raise Fail(f"expected a .true./.false. {key}-file flag at rout_global.txt "
                       f"line {i + 2}, found {lines[i + 1]!r}")
        slots[key] = i + 2
        i += 3
    return slots


def inject_rout_global(p: dict, dst: str, y0: int, y1: int) -> tuple[dict, str, str]:
    v, d = float(p["rout_velocity"]), float(p["rout_diffusivity"])
    if not (v > 0.0):
        raise Fail(f"rout_velocity {v} must be > 0 (MAKE_UHM emits a zero kernel otherwise)")
    if not (d > 0.0):
        raise Fail(f"rout_diffusivity {d} must be > 0 (MAKE_UHM divides by it)")
    v_txt, d_txt = FMT % v, FMT % d

    lines = Path(f"{ROUT_SRC}/rout_global.txt").read_text().splitlines()
    slots = _rout_value_slots(lines)
    lines[slots["velocity"]] = v_txt
    lines[slots["diffusion"]] = d_txt
    lines = [re.sub(r"^\s*\d{4}\s+\d{2}\s+\d{4}\s+\d{2}\s*$", f"{y0} 01 {y1} 12", l)
             for l in lines]
    Path(dst).write_text("\n".join(lines) + "\n")

    back = Path(dst).read_text().splitlines()
    bslots = _rout_value_slots(back)
    applied = {"rout_velocity": float(back[bslots["velocity"]]),
               "rout_diffusivity": float(back[bslots["diffusion"]])}
    for name, want in (("rout_velocity", v), ("rout_diffusivity", d)):
        if not _close(applied[name], want):
            raise Fail(f"{name} did not round-trip through rout_global.txt")
    return applied, v_txt, d_txt


def write_global_param(dst: str, soil: str, veg: str, veglib: str, constants: str,
                       result_dir: str, forcing_prefix: str, y0: int, y1: int):
    subs = {"SOIL": soil, "VEGPARAM": veg, "VEGLIB": veglib,
            "RESULT_DIR": result_dir.rstrip("/") + "/", "FORCING1": forcing_prefix,
            "STARTYEAR": str(y0), "ENDYEAR": str(y1)}
    seen, out = set(), []
    with open(GP_SRC, "r") as fh:
        gp_lines = fh.readlines()
    for line in gp_lines:
        k = line.split()[0] if line.split() else ""
        if k in subs and not line.lstrip().startswith("#"):
            out.append(f"{k}\t\t\t{subs[k]}\n")
            seen.add(k)
        else:
            out.append(line)
    if seen != set(subs):
        raise Fail(f"global param template lacks key(s) {sorted(set(subs) - seen)}")
    if any(l.split() and l.split()[0] == "CONSTANTS" for l in out):
        raise Fail("global param template already has a CONSTANTS line; refusing to shadow it")
    out.append(f"\nCONSTANTS\t\t{constants}\n")
    Path(dst).write_text("".join(out))


# ---------------------------------------------------------------------------
# run the real binaries
# ---------------------------------------------------------------------------
def run_vic(gp: str, result_dir: str, log: str, n_expected: int) -> int:
    with open(log, "w") as fh:
        r = subprocess.run([VIC_EXE, "-g", gp], stdout=fh, stderr=subprocess.STDOUT)
    if r.returncode != 0:
        raise Fail(f"vic_classic.exe rc={r.returncode}; see {log}")
    n = len(list(Path(result_dir).glob(f"{BASIN}_fluxes_*.txt")))
    if n != n_expected:
        raise Fail(f"vic_classic.exe wrote {n} flux files, expected {n_expected} "
                   f"(one per soil-table row); see {log}")
    return n


def flux_to_vic_in(result_dir: str, vic_in: str, n_days: int) -> tuple[int, list[str]]:
    """rout input `year month day prec evap runoff baseflow`.  Also returns the flux file list
    so the caller can compute basin-mean ET from the SAME flux this eval wrote."""
    files = sorted(Path(result_dir).glob(f"{BASIN}_fluxes_*.txt"))
    if not files:
        raise Fail("no flux files to feed the routing model")
    with files[0].open("r") as fh:
        hdr = fh.readlines()[2].split()
    try:
        cols = [hdr.index(c) for c in ("YEAR", "MONTH", "DAY", "OUT_PREC",
                                       "OUT_EVAP", "OUT_RUNOFF", "OUT_BASEFLOW")]
    except ValueError as e:
        raise Fail(f"flux header missing a column rout needs: {e}")
    os.makedirs(vic_in, exist_ok=True)
    for f in files:
        with f.open("r") as fh:
            a = np.loadtxt(fh, skiprows=3, usecols=cols)
        if a.ndim != 2 or a.shape[0] != n_days:
            raise Fail(f"flux file {f.name} has {0 if a.ndim != 2 else a.shape[0]} daily "
                       f"records, expected {n_days} — truncated VIC output")
        if not np.isfinite(a).all():
            raise Fail(f"flux file {f.name} contains non-finite values")
        np.savetxt(f"{vic_in}/{f.name.replace(BASIN + '_', '').replace('.txt', '')}",
                   a, fmt=["%d", "%d", "%d", "%.4f", "%.4f", "%.4f", "%.4f"], delimiter="\t")
    return n_days, [str(f) for f in files]


def basin_mean_et_monthly(flux_files: list[str], s0: str, s1: str) -> pd.Series:
    """VIC basin-mean MONTHLY actual ET (mm/day) over the domain cells, from the flux this eval
    wrote.  OUT_EVAP is daily mm/day per cell; average across cells (equal-area 0.25deg), then
    monthly-mean, restricted to the score window.  Index = mid-month (YYYY-MM-15) to align with
    the GLEAM CSV.  Fail-closed on truncated/non-finite ET."""
    acc = None
    for fn in flux_files:
        df = pd.read_csv(fn, sep=r"\s+", skiprows=2)
        for c in ("YEAR", "MONTH", "DAY", "OUT_EVAP"):
            if c not in df.columns:
                raise Fail(f"flux file {fn} lacks column {c!r} for ET scoring")
        df["date"] = pd.to_datetime(df[["YEAR", "MONTH", "DAY"]].rename(
            columns={"YEAR": "year", "MONTH": "month", "DAY": "day"}))
        s = df.set_index("date")["OUT_EVAP"].astype(float)
        acc = s if acc is None else acc.add(s, fill_value=0.0)
    if acc is None:
        raise Fail("no flux files for ET scoring")
    daily = acc / float(len(flux_files))                 # basin-mean daily ET mm/day
    if not np.isfinite(daily.to_numpy()).all():
        raise Fail("basin-mean ET contains non-finite values")
    mon = daily.loc[s0:s1].resample("MS").mean()         # monthly-mean mm/day
    mon.index = pd.to_datetime([f"{d.year}-{d.month:02d}-15" for d in mon.index])
    return mon


def load_gleam(split: str, s0: str, s1: str) -> tuple[pd.Series, dict]:
    """GLEAM 4.2a basin-mean monthly ET (mm/day) for the score window, from the shipped CSV.
    Asserts the declared month count for the split; index = mid-month (YYYY-MM-15)."""
    want = ET_ENVELOPE.get(split)
    if want is None:
        raise Fail(f"no declared ET envelope for split {split!r}")
    with open(GLEAM_CSV, "r") as fh:
        g = pd.read_csv(fh)
    for col in ("date", "gleam_et_mm_day", "year", "month"):
        if col not in g.columns:
            raise Fail(f"GLEAM CSV {GLEAM_CSV!r} lacks column {col!r} (has {list(g.columns)})")
    g["date"] = pd.to_datetime(g["date"])
    g = g.set_index("date").sort_index()
    e = g.loc[s0:s1, "gleam_et_mm_day"].astype(float)
    e.index = pd.to_datetime([f"{d.year}-{d.month:02d}-15" for d in e.index])
    if len(e) != want:
        raise Fail(f"GLEAM ET envelope violated on split {split}: {len(e)} months in "
                   f"{s0}..{s1}, declared {want}")
    if not np.isfinite(e.to_numpy()).all():
        raise Fail("GLEAM ET series contains non-finite values")
    resolved = {"dataset": "GLEAM v4.2a monthly actual evaporation (basin-mean, mm/day)",
                "source_csv": GLEAM_CSV, "variable": "OUT_EVAP", "units": "mm day-1",
                "n_months": int(len(e)), "et_mean_mm_day": float(e.mean())}
    return e, resolved


def run_rout(rdir: str, uh_s: str | None, v_txt: str, d_txt: str) -> tuple[pd.Series, dict]:
    for f in Path(ROUT_SRC).glob(f"{STA}_*.txt"):
        shutil.copy(f, rdir)
    shutil.copy(f"{ROUT_SRC}/UH.all", rdir)
    if not Path(f"{rdir}/rout_global.txt").exists():
        raise Fail("rout_global.txt was not injected into the eval workdir")

    sta = Path(f"{ROUT_SRC}/{STA}_staloc.txt").read_text().splitlines()
    sfields = sta[0].split()
    if len(sfields) < 4 or sfields[1] != STA:
        raise Fail(f"staloc line {sta[0]!r} does not name the target routed station {STA!r}")
    routed = {"routed_station_id": sfields[1],
              "routed_cell_col": int(sfields[2]), "routed_cell_row": int(sfields[3])}
    if uh_s:
        shutil.copy(uh_s, f"{rdir}/{STA}.uh_s")
        Path(f"{rdir}/{STA}_staloc.txt").write_text(f"{sta[0]}\n./{STA}.uh_s\n")
    else:
        print(f"[calib_run] no cached unit hydrograph for (v={v_txt}, D={d_txt}); "
              f"rout will build one", flush=True)
        Path(f"{rdir}/{STA}_staloc.txt").write_text(f"{sta[0]}\nNONE\n")

    os.makedirs(f"{rdir}/rout_out", exist_ok=True)

    r = subprocess.run([ROUT_EXE, "rout_global.txt"], cwd=rdir,
                       capture_output=True, text=True, timeout=3600)
    if r.returncode != 0:
        raise Fail(f"route_1.0/rout rc={r.returncode}; {(r.stdout or '')[-400:]}")
    day = sorted(Path(f"{rdir}/rout_out").glob("*.day"))
    if not day:
        raise Fail(f"route_1.0/rout produced no .day output (rc={r.returncode}); "
                   f"{(r.stdout or '')[-400:]}")
    if not uh_s:
        publish_uh_s(rdir, v_txt, d_txt)
    if len(day) != 1:
        raise Fail(f"route_1.0/rout wrote {len(day)} .day files; expected exactly one "
                   f"({[p.name for p in day]})")
    if day[0].name.split(".")[0].strip() != STA:
        raise Fail(f"routed output {day[0].name!r} is not station {STA!r}")
    with day[0].open("r") as fh:
        rd = pd.read_csv(fh, sep=r"\s+", header=None, names=["year", "month", "day", "Q"])
    rd["date"] = pd.to_datetime(rd[["year", "month", "day"]])
    s = rd.set_index("date")["Q"]
    routed["routed_days"] = int(len(s))
    routed["routed_first"] = str(s.index.min().date())
    routed["routed_last"] = str(s.index.max().date())
    if s.isna().any() or not np.isfinite(s.to_numpy()).all():
        raise Fail("routed hydrograph contains non-finite discharge")
    return s, routed


def load_obs(split: str, s0: str, s1: str) -> tuple[pd.Series, dict]:
    """Load + FULLY VALIDATE the scored 息县 discharge series, resolve its identity."""
    want = OBS_ENVELOPE.get(split)
    if want is None:
        raise Fail(f"no declared obs envelope for split {split!r}")

    with open(OBS_FILE, "r") as fh:
        o = pd.read_csv(fh, sep="\t")

    for col in ("stcd", "dates", "Q", "name"):
        if col not in o.columns:
            raise Fail(f"obs file {OBS_FILE!r} lacks declared column {col!r} "
                       f"(has {list(o.columns)})")

    codes = sorted({int(c) for c in pd.unique(o["stcd"])})
    names = sorted({str(n) for n in pd.unique(o["name"])})
    if codes != [TARGET_CASE["station_code"]]:
        raise Fail(f"obs file carries station code(s) {codes}, expected exactly "
                   f"[{TARGET_CASE['station_code']}] ({TARGET_CASE['station_name']}) — "
                   f"refusing to score a different gauge")
    if names != [TARGET_CASE["station_name"]]:
        raise Fail(f"obs file carries station name(s) {names}, expected exactly "
                   f"[{TARGET_CASE['station_name']}]")
    station_code, station_name = codes[0], names[0]
    if station_code not in CASE_BY_STATION:
        raise Fail(f"station {station_code} maps to no known case_id")
    case_id = CASE_BY_STATION[station_code]
    if case_id != TARGET_CASE["case_id"]:
        raise Fail(f"resolved case {case_id!r} != target {TARGET_CASE['case_id']!r}")

    o["date"] = pd.to_datetime(o["dates"], format="mixed")
    o = o.set_index("date")
    q = pd.to_numeric(o["Q"], errors="coerce")
    if not (q <= TARGET_CASE["missing_sentinel"] + 1e-9).any():
        raise Fail(f"declared missing sentinel {TARGET_CASE['missing_sentinel']} never "
                   f"occurs in the Q column — this is not the declared series")
    s = q[q > -90.0]
    s = s.loc[s0:s1]

    if len(s) != want["n_days"]:
        raise Fail(f"obs envelope violated on split {split}: {len(s)} valid days in "
                   f"{s0}..{s1}, declared {want['n_days']}")
    if s.index.min() != pd.Timestamp(s0) or s.index.max() != pd.Timestamp(s1):
        raise Fail(f"obs envelope violated: split {split} spans "
                   f"{s.index.min().date()}..{s.index.max().date()}, declared {s0}..{s1}")
    if len(s) != (s.index.max() - s.index.min()).days + 1 or s.index.has_duplicates:
        raise Fail(f"obs series on split {split} is not a contiguous daily record")
    for field, got, tol in (("q_min", float(s.min()), 1e-6),
                            ("q_max", float(s.max()), 1e-6),
                            ("q_sum", float(s.sum()), 1e-3),
                            ("q_mean", float(s.mean()), 1e-6)):
        if not math.isclose(got, want[field], rel_tol=1e-6, abs_tol=tol):
            raise Fail(f"obs envelope violated on split {split}: {field} = {got!r}, "
                       f"declared {want[field]!r} — the observed series changed")

    resolved = {
        "case_id": case_id,
        "station_code": station_code,
        "station_name": station_name,
        "obs_file": OBS_FILE,
        "dataset": TARGET_CASE["dataset"],
        "variable": TARGET_CASE["variable"],
        "units": TARGET_CASE["units"],
        "gauge_lon": TARGET_CASE["gauge_lon"],
        "gauge_lat": TARGET_CASE["gauge_lat"],
        "split": split,
        "score_period": [s0, s1],
        "n_obs_days": int(len(s)),
        "obs_sum": float(s.sum()),
    }
    return s, resolved


def _metric_block(obs: np.ndarray, sim: np.ndarray) -> dict:
    m = {k.lower(): float(v) for k, v in all_metrics(obs, sim).items()}
    return {"nse": m["nse"], "kge": m["kge"], "pbias": m["pbias"],
            "r": m["r"], "rmse": m["rmse"]}


# ---------------------------------------------------------------------------
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    out_path = Path(args.out)
    try:
        out_path.unlink()
        print(f"[calib_run] removed stale metrics file {args.out!r}", flush=True)
    except FileNotFoundError:
        pass
    except OSError as e:
        raise Fail(f"cannot remove stale metrics file {args.out!r}: {e}")

    check_prepared()

    # ---- 1. candidate vector -----------------------------------------------
    pf = os.environ.get("KDT_CALIB_PARAMS")
    handed: dict = {}
    if pf:
        if not os.path.exists(pf):
            raise Fail(f"KDT_CALIB_PARAMS={pf!r} does not exist")
        handed = json.loads(Path(pf).read_text())
        if not isinstance(handed, dict):
            raise Fail("KDT_CALIB_PARAMS must contain a JSON object")
        unknown = set(handed) - set(DEFAULTS)
        if unknown:
            raise Fail(f"handed unknown parameter(s) {sorted(unknown)}")
    p = dict(DEFAULTS)
    p.update({k: float(v) for k, v in handed.items()})

    split = os.environ.get("KDT_CALIB_SPLIT") or "_both"
    if split not in SPLITS:
        raise Fail(f"unknown KDT_CALIB_SPLIT {split!r}")
    (y0, y1), (s0, s1) = SPLITS[split]["sim"], SPLITS[split]["score"]

    # ---- 2. private eval workdir -------------------------------------------
    wd = Path(args.workdir).resolve() / "run"
    shutil.rmtree(wd, ignore_errors=True)
    (wd / "vic_result").mkdir(parents=True)
    (wd / "routing").mkdir()

    forcing_prefix = stage_forcing()

    # ---- 3. inject + read back ---------------------------------------------
    applied: dict = {}
    applied.update(inject_soil(p, str(wd / "soil.txt")))
    applied.update(inject_veg(p, str(wd / "veg.txt")))
    applied.update(inject_veglib(p, str(wd / "veglib.txt")))
    applied.update(inject_constants(p, str(wd / "vic_constants.txt")))
    rout_applied, v_txt, d_txt = inject_rout_global(
        p, str(wd / "routing" / "rout_global.txt"), y0, y1)
    applied.update(rout_applied)
    uh_s = cached_uh_s(v_txt, d_txt)

    for name, want in p.items():
        if name not in applied:
            raise Fail(f"{name} was never read back from an effective artifact")
        if not _close(applied[name], want):
            raise Fail(f"{name}: wrote {want!r}, read back {applied[name]!r}")

    write_global_param(str(wd / "global_param.txt"), str(wd / "soil.txt"),
                       str(wd / "veg.txt"), str(wd / "veglib.txt"),
                       str(wd / "vic_constants.txt"), str(wd / "vic_result"),
                       forcing_prefix, y0, y1)

    # ---- 4. real binaries ---------------------------------------------------
    n_expected = int(np.loadtxt(str(wd / "soil.txt")).shape[0])
    sim_days = int((pd.Timestamp(f"{y1}-12-31") - pd.Timestamp(f"{y0}-01-01")).days) + 1

    t0 = time.time()
    ncell = run_vic(str(wd / "global_param.txt"), str(wd / "vic_result"),
                    str(wd / "vic.log"), n_expected)
    flux_records, flux_files = flux_to_vic_in(str(wd / "vic_result"),
                                              str(wd / "routing" / "vic_in"), sim_days)
    sim, routed = run_rout(str(wd / "routing"), uh_s, v_txt, d_txt)
    if routed["routed_days"] != sim_days:
        raise Fail(f"routed hydrograph has {routed['routed_days']} days, expected "
                   f"{sim_days} ({y0}-01-01..{y1}-12-31)")

    # ---- 5a. score OUT_DISCHARGE -------------------------------------------
    obs, resolved = load_obs(split, s0, s1)
    paired = pd.concat([obs.rename("obs"), sim.rename("sim")], axis=1, sort=False).dropna().loc[s0:s1]
    if len(paired) != resolved["n_obs_days"]:
        raise Fail(f"paired obs/sim days {len(paired)} != the {resolved['n_obs_days']} "
                   f"observed days declared for split {split} — the simulation does not "
                   f"cover the scored window")
    q_metrics = _metric_block(paired["obs"].to_numpy(), paired["sim"].to_numpy())
    if not math.isfinite(q_metrics["nse"]):
        raise Fail(f"non-finite discharge NSE on split {split}")

    # ---- 5b. score OUT_EVAP (VIC basin-mean monthly ET vs GLEAM) -----------
    vic_et = basin_mean_et_monthly(flux_files, s0, s1)
    gleam_et, et_resolved = load_gleam(split, s0, s1)
    et_pair = pd.concat([gleam_et.rename("obs"), vic_et.rename("sim")], axis=1, sort=False).dropna()
    if len(et_pair) != et_resolved["n_months"]:
        raise Fail(f"paired ET months {len(et_pair)} != the {et_resolved['n_months']} GLEAM "
                   f"months declared for split {split} — VIC ET does not cover the window")
    et_metrics = _metric_block(et_pair["obs"].to_numpy(), et_pair["sim"].to_numpy())
    if not math.isfinite(et_metrics["nse"]):
        raise Fail(f"non-finite ET NSE on split {split}")

    # ---- 6. assemble metrics (var-scoped + flat discharge mirror) ----------
    scored_obs = (
        f"OUT_DISCHARGE: {resolved['dataset']} station {resolved['station_code']} "
        f"{resolved['station_name']} ({resolved['variable']}, {resolved['units']}) "
        f"@ {resolved['obs_file']} :: routed station {routed['routed_station_id']} "
        f"cell(col={routed['routed_cell_col']},row={routed['routed_cell_row']}) "
        f"@ {resolved['gauge_lon']}E,{resolved['gauge_lat']}N | "
        f"OUT_EVAP: {et_resolved['dataset']} @ {et_resolved['source_csv']} "
        f"({et_resolved['n_months']} months) :: split={split} {s0}..{s1} "
        f"n_q={len(paired)} n_et={len(et_pair)}")

    out = {
        # FLAT MIRROR = OUT_DISCHARGE headline (module certification + flat-metric consumers)
        "nse": q_metrics["nse"], "kge": q_metrics["kge"], "pbias": q_metrics["pbias"],
        "r": q_metrics["r"], "rmse": q_metrics["rmse"],
        # VAR-SCOPED targets
        "OUT_DISCHARGE": q_metrics,
        "OUT_EVAP": et_metrics,
        "__kdt__": {
            "applied_params": {k: applied[k] for k in (handed or p)},
            "case_id": resolved["case_id"],
            "scored_obs": scored_obs,
            "obs_resolved": resolved,
            "et_resolved": et_resolved,
            "split": split, "score_period": [s0, s1],
            "sim_period": [f"{y0}-01-01", f"{y1}-12-31"],
            "n_paired_days": int(len(paired)),
            "n_et_months": int(len(et_pair)),
            "n_cells": int(ncell),
            "run_health": {
                "n_cells": int(ncell), "n_cells_expected": n_expected,
                "flux_records": int(flux_records), "flux_records_expected": sim_days,
                "routed_days": int(routed["routed_days"]), "routed_days_expected": sim_days,
                "paired_days": int(len(paired)),
                "paired_days_expected": int(resolved["n_obs_days"]),
                "et_months": int(len(et_pair)), "et_months_expected": et_resolved["n_months"],
                "routed_station_id": routed["routed_station_id"],
                "obs_envelope_verified": True, "et_envelope_verified": True,
            },
            "wallclock_s": round(time.time() - t0, 1),
        },
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = out_path.with_suffix(out_path.suffix + f".partial.{os.getpid()}")
    tmp_out.write_text(json.dumps(out, indent=2))
    os.replace(tmp_out, out_path)
    print(f"[calib_run] case={resolved['case_id']} q_obs={resolved['station_code']}"
          f"/{resolved['station_name']} et_obs=GLEAM4.2a", flush=True)
    print(f"[calib_run] split={split} nq={len(paired)} net={len(et_pair)} "
          f"| Q: nse={q_metrics['nse']:.4f} kge={q_metrics['kge']:.4f} "
          f"pbias={q_metrics['pbias']:+.2f}% "
          f"| ET: nse={et_metrics['nse']:.4f} r={et_metrics['r']:.4f} "
          f"pbias={et_metrics['pbias']:+.2f}% ({out['__kdt__']['wallclock_s']}s)", flush=True)

    if os.environ.get("KDT_VIC_KEEP_WORKDIR", "0") != "1":
        shutil.rmtree(wd, ignore_errors=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Fail as e:
        die(str(e))
    except Exception as e:
        die(f"{type(e).__name__}: {e}", code=2)

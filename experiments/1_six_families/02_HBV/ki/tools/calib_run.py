#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Programmatic run+score of ONE HBV calibration candidate.  NOT an agent.

    python tools/calib_run.py --workdir <wd> --out <metrics.json>

COMMISSIONED CASES (all fully pinned — this file scores ONLY these gauges)
------------------------------------------------------------------------------
    LOC:九江          九江 Jiujiang, Yangtze mainstem (长江), stcd 60113400
                      <data_store>/china_water_level/长江txt/九江.txt
                      provenance HBV_20260714T115331Z (real_case nse 0.7123 full /
                      0.7227 cal / 0.6790 val, pbias -5.11%, FAO-56 PM PET)
    GEO:32.43,115.61  王家坝 Wangjiaba, 淮河 (Huai) — EXECUTED obs CNGF:51030
                      <model_server>/data/obs/WJB/HUAIH-51030-wangjiaba.txt
                      (GBK-encoded, stcd column 51030; the same gauge's series as
                      淮河txt/王家坝.txt stcd 50101100 — verified bit-identical over
                      the scored 1981-1990 window, 3287 paired days, max |dQ| = 0)
                      provenance HBV_20260719T082145Z_781535 (real_case nse 0.7410
                      full / 0.7423 cal / 0.7324 val, pbias -17.60%, WB PASS;
                      executed_obs recorded as CNGF:51030 — this block scores and
                      echoes THAT observation, not the alternate 50101100 label)
    GEO:38.85,114.2   china_gaugeflux 阜平 Fuping, Sha River (沙河), Daqinghe
                      system, Haihe basin, stcd 30833200
                      <data_store>/china_water_level/海河txt/阜平.txt
                      provenance HBV_20260721T154252Z_545749 (real_case nse 0.3713
                      full 2006-2015 / 0.6245 cal / 0.2593 val, pbias +21.11%)

CASE SELECTION (env ``KDT_CALIB_CASE_TAG``) — why this driver dispatches
------------------------------------------------------------------------------
The calibration kit keys BOTH its workdir (models/calib_HBV) and this KI's single
contract slot on the MODEL alone, but ``auto_dissect_multi_agent/calibrate.py``
exports ``KDT_CALIB_CASE_TAG=<case_id>`` (calibrate.py:196) before every eval it
spawns.  On 2026-08-15 two calibrate kits for THIS model ran CONCURRENTLY
(``--case GEO:38.85,114.2`` and ``--case GEO:32.43,115.61``, same launcher): with a
single-case driver, whichever case's file was on disk made the OTHER kit's every
eval fail — the sibling kit archived/replaced tools/calib_run.py mid-screen, the
in-flight screen's runs found no driver, recorded no metrics, and a perfectly
functional driver was triaged ``screen_failed``.  Later the same day the THIRD
matrix case (``--case LOC:九江``) started and archived the two-case driver at ITS
startup — the same collision class.  This driver therefore carries ALL THREE
commissioned cases, fully pinned, and the tag SELECTS which one an eval scores:

  * tag == a commissioned case_id  -> that case's pinned artifacts are used;
  * tag unset/empty                -> the case the on-disk calibration.yaml pins
                                      (GEO:32.43,115.61 — for manual runs);
  * any other value                -> exit nonzero, NO metrics file (fail closed).

The tag is NOT a free redirect.  It can only pick one of the three commissioned
blocks below — every path, stcd, sidecar, template and split in a block is a
module constant, exactly as in the single-case drivers this file supersedes.
Within the selected case the declaration still cannot diverge from what is
scored: for the GEO cases the ``__kdt__.case_id`` echo is DERIVED from the
lat/lon in the basin sidecar actually used (the same file whose area converts the
observations) and asserted against the block's pinned id; for the LOC case it is
DERIVED from the station name column of the obs series actually scored (whose
stcd is independently asserted) while the basin-geometry sidecar's snapped outlet
is cross-checked against the pinned gauge coordinates.  A sidecar describing a
different basin, or an obs file carrying a different station, aborts with no
metrics.  And the invoking kit independently re-checks the echoed case_id against
its own ``expected_case_id`` (the calibration_kit wrong-gauge guard), so even a
wrongly-set tag is caught kit-side as ``runner_wrong_case`` — never silently
scored.

Concurrency (env ``KDT_CALIB_LOCK_TIMEOUT_S``)
----------------------------------------------
Distinct ``--workdir``s are fully isolated (each eval lives in its own
``<workdir>/run/``).  But the kit workdir is model-keyed, so concurrent kit
processes (same case retried, or the cases above) hand their evals the SAME
``--workdir`` — and each eval begins by rmtree-ing ``<workdir>/run/``, so an
unguarded peer deletes the other's config and bmi_out mid-run.  The loser is
whichever eval is in flight — including a kit's DEFAULT-params baseline probe,
which then reports baseline ``{}`` and a bogus ``screen_failed`` against a
perfectly good driver (observed live 2026-08-14).  Evals sharing a workdir are
therefore serialized under an exclusive flock on ``<workdir>/.kdt_calib.lock``
that WAITS (polled LOCK_NB to a bounded deadline, default 7200 s, env-overridable)
instead of failing: a busy peer is a scheduling collision, not a corrupt run, and
the kit applies no subprocess timeout of its own.  Mutual exclusion is preserved;
a timed-out wait exits nonzero with ``--out`` already cleared, so nothing stale is
left behind.  (Two kit processes sharing a workdir also share ``--out``; the eval
is serialized under the lock through the metrics write, which shrinks any clobber
to the fail-closed +inf path, never a wrong score.)

Contract (calibration_kit/CALIBRATION_YAML_SCHEMA.md, injection.mode: runner)
------------------------------------------------------------------------------
HBV-bmi does NOT read its nine parameters from stable, individually-addressable
files: they are packed into a SINGLE comma-separated string, config.json
["parameters"] = "Imax,Ce,Sumax,Beta,Pmax,Tlag,Kf,Ks,FM", and the KI regenerates
that config.json from a template on every run (tools/build_hbv_config.py, KDT
copy-first rule).  A value the kit wrote into config.json before the run would be
silently overwritten by the regeneration, and no generic address kind cleanly
points at one field inside a CSV-in-JSON string.  => runner mode.  The kit does
NOT touch the inputs; this script:

  1. reads the candidate vector from the JSON at env ``KDT_CALIB_PARAMS``;
  2. INJECTS it the model's own way — assembles the 9-value CSV in HBV_bmi's
     parameter order and writes config.json via the KI's build_hbv_config.build()
     (the same tool the validated real_case runs used);
  3. READS every value BACK out of the config.json the BMI driver actually opens;
     any write/read disagreement => exit nonzero with NO metrics file;
  4. runs the REAL model — HBV-bmi via the KI's run_hbv.py — over the selected
     case's basin, forcing and gauge (the ones its validated real_case run scored);
  5. parses Q with the KI's parse_hbv_output.py and scores against the case's
     gauge with ki_tools_common.metrics.all_metrics (the scorer the dag gates on);
  6. emits ``{"nse":..,"kge":..,"pbias":..,"r":..,"rmse":..,"__kdt__":{...}}``,
     echoing EVERY key it was handed (staged-frozen ones included).

Any failure at any stage: write nothing, exit nonzero.  A missing metrics file is
scored +inf by the kit — never a fake pass.  ``--out`` is deleted before any work
begins, so a failed candidate can never be read as a stale success, and the final
write is atomic (tmp + os.replace) so a kill cannot leave a truncated JSON object.

Splits (env ``KDT_CALIB_SPLIT``)
--------------------------------
HBV is deterministic given a parameter vector and CHEAP (~1-2 s for 11-17 yr
daily), so every split simulates the SAME full forcing window (per case, spin-up
first) and differs ONLY in which dates are scored:

  LOC:九江          — simulate 2008-2024, spin-up 2008-2009:
    calibration 2010-2016 | holdout 2017-2023 | (unset) 2010-2023
  GEO:32.43,115.61 — simulate 1980-1990, spin-up 1980:
    calibration 1981-1985 | holdout 1986-1990 | (unset) 1981-1990
  GEO:38.85,114.2  — simulate 2005-2015, spin-up 2005 (obs starts 2006):
    calibration 2006-2010 | holdout 2011-2015 | (unset) 2006-2015

Because the model runs the whole record every time, the calibration-split score is
NOT confounded by a shorter warm-up, and each held-out block is a true
out-of-sample CONTIGUOUS window (no event's recession limb leaks across the
split).  Periods are inherited verbatim from each case's validated real_case run.

Cost
----
~1-2 s wall per eval (pure-Python NumPy core, single lumped cell, daily steps).
The basin-mean forcing.nc and the tiny config are read fresh each eval; there is
nothing heavy to cache, so no per-eval setup step is repeated.  Basin
delineation, CMFD basin-mean forcing generation and obs cleaning are one-time
PREPARE steps done by each case's real_case run — this script never rebuilds them.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import math
import os
import shutil
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

os.environ.setdefault("HDF5_USE_FILE_LOCKING", "FALSE")

# ---------------------------------------------------------------------------
# Interpreter + import paths.
#   * The KI's OWN tools live next to this file (tools/); we reuse them verbatim,
#     never reimplementing the bucket model (KDT guardrail).
#   * ki_tools_common.metrics.all_metrics is the SAME scorer the dag gates on.
# insert(0), NOT append: the PyPI `validators` package installed in ~/.local would
# otherwise shadow the KDT packages living under auto_dissect_multi_agent.
# This file MUST run under the canonical HBV interpreter
# (<model_server>/python_env/bin/python), the only one with the HBV
# package importable — the calibration.yaml runner command pins it.
# ---------------------------------------------------------------------------
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, "<toolkit>/auto_dissect_multi_agent")

from build_hbv_config import build as build_config, HBV_PARAM_NAMES  # noqa: E402
from run_hbv import run as run_hbv                                    # noqa: E402
from parse_hbv_output import assemble as assemble_output             # noqa: E402
from ki_tools_common.metrics import all_metrics                      # noqa: E402

# ---------------------------------------------------------------------------
# COMMISSIONED CASES — every value below is a pinned constant carried over
# VERBATIM from the single-case driver commissioned for that case (Jiujiang
# 2026-07-18, Wangjiaba 2026-07-20, Fuping 2026-08-14).  Nothing here is read
# from the environment; KDT_CALIB_CASE_TAG only selects WHICH block applies (see
# module docstring).
#
# defaults: name -> value.  MUST stay in sync with the `parameters:` block of the
# case's calibration.yaml: a name present there and absent here (or vice-versa)
# makes EVERY eval — the default vector included — die in the unknown-parameter
# guard below, which the kit reads as a screen with no finite losses at all.
# Defaults ARE each case's validated calibrated optimum (<basin>/final*/config.json
# == real_case best_params), so a staged round that freezes a parameter holds it at
# a physical, in-range value and the calibrator starts from a known-good point and
# can only improve.
#
# meta_kind selects the basin-geometry sidecar schema the case's prepare step
# wrote (and therefore HOW the __kdt__ declaration is derived):
#   * "basin_points_meta": basin_points.csv.meta.json with gauge{lat,lon},
#     snap_ok, area_km2_for_conversion — case_id is derived from the gauge
#     coordinates in the sidecar (GEO:<lat>,<lon>).
#   * "basin_geometry": basin_geometry.json with snapped_lat/lon + area_km2 —
#     the snapped outlet is cross-checked against the pinned gauge coordinates,
#     and case_id is derived from the station NAME read out of the obs series
#     actually scored (LOC:<name>), whose stcd is independently asserted.
# ---------------------------------------------------------------------------
_CASES = {
    "LOC:九江": {                          # 九江 Jiujiang, 长江/Yangtze mainstem
        "target_stcd": 60113400,
        "obs_file": Path("<data_store>/china_water_level/长江txt/九江.txt"),
        "basin_dir": Path("<model_server>/models/HBV/jiujiang"),
        "forcing_rel": ("forcing", "forcing.nc"),
        # Any valid HBV config.json works as the build template (build_hbv_config
        # copies it then overwrites all five mutable fields); each case uses its
        # validated run's own config so the key order / dict layout matches what
        # the ewatercycle-hbv wrapper produces.
        "template_rel": ("final", "config.json"),
        "meta_rel": ("basin_geometry.json",),
        "meta_kind": "basin_geometry",
        "gauge_latlon": (29.73, 116.0),    # 九江 gauge; sidecar snapped 29.7425,115.9958
        "defaults": {
            "Imax":  0.9033505518669336,
            "Ce":    0.5033944788140495,
            "Sumax": 219.51863032892712,
            "Beta":  2.267307554457888,
            "Pmax":  2.12608805732954,
            "Tlag":  2.0,
            "Kf":    0.1388187804111813,
            "Ks":    0.0375813619471173,
            "FM":    2.129854824064246,
        },
        # Inherited verbatim from the validated real_case run (spin-up 2008-2009).
        "splits": {
            "calibration": ("2010-01-01", "2016-12-31"),
            "holdout":     ("2017-01-01", "2023-12-31"),
            "_both":       ("2010-01-01", "2023-12-31"),
        },
    },
    "GEO:32.43,115.61": {                  # 王家坝 Wangjiaba, 淮河/Huai
        # AUTHORITY: the validated run's executed_obs is CNGF:51030, so this block
        # scores the registered CNGF 51030 file (dataset key wangjiaba_51030) and the
        # scored_obs echo is derived from ITS stcd column — not the alternate
        # china_gaugeflux stcd-50101100 label of the same gauge.  The two files carry
        # the identical Q series over the entire scored window (checked 2026-08-15:
        # 3287 paired days 1981-1990, max |dQ| = 0), so the commissioned baseline
        # metrics are unchanged bit-for-bit.
        "target_stcd": 51030,
        "obs_file": Path("<model_server>/data/obs/WJB/HUAIH-51030-wangjiaba.txt"),
        "obs_encoding": "gbk",             # name column is GBK (王家坝); utf-8 read raises
        "obs_label_prefix": "CNGF",        # echo the executed obs id scheme verbatim
        "basin_dir": Path("<model_server>/models/HBV/wangjiaba"),
        "forcing_rel": ("forcing", "forcing_1980_1990.nc"),
        "template_rel": ("final_cgf", "config.json"),
        "meta_rel": ("basin_points.csv.meta.json",),
        "meta_kind": "basin_points_meta",
        "gauge_latlon": None,              # sidecar carries the gauge; derived, not pinned
        "defaults": {
            "Imax":  4.123397169827574,
            "Ce":    0.1350197386967934,
            "Sumax": 484.21589229895466,
            "Beta":  0.9151593842091766,
            "Pmax":  2.713177811166584,
            "Tlag":  4.0,
            "Kf":    0.2146747474059192,
            "Ks":    0.0001576325783589,
            "FM":    0.236921169087993,
        },
        # Inherited verbatim from run_and_score_wangjiaba_cgf.py (SPINUP 1980).
        "splits": {
            "calibration": ("1981-01-01", "1985-12-31"),
            "holdout":     ("1986-01-01", "1990-12-31"),
            "_both":       ("1981-01-01", "1990-12-31"),
        },
    },
    "GEO:38.85,114.2": {                   # 阜平 Fuping, 沙河/Haihe
        "target_stcd": 30833200,
        "obs_file": Path("<data_store>/china_water_level/海河txt/阜平.txt"),
        "basin_dir": Path("<model_server>/models/HBV/fuping"),
        "forcing_rel": ("forcing", "forcing_2005_2015.nc"),
        "template_rel": ("final", "config.json"),
        "meta_rel": ("basin_points.csv.meta.json",),
        "meta_kind": "basin_points_meta",
        "gauge_latlon": None,
        "defaults": {
            "Imax":  1.6109987143474789,
            "Ce":    0.1929905719376425,
            "Sumax": 513.8541317063164,
            "Beta":  2.0813488312979214,
            "Pmax":  1.083950557591156,
            "Tlag":  4.0,
            "Kf":    0.347483120889422,
            "Ks":    0.0236428121449819,
            "FM":    2.6958414617849886,
        },
        # Inherited verbatim from run_and_score_fuping.py (SPINUP 2005).
        "splits": {
            "calibration": ("2006-01-01", "2010-12-31"),
            "holdout":     ("2011-01-01", "2015-12-31"),
            "_both":       ("2006-01-01", "2015-12-31"),
        },
    },
}
# Manual runs (tag unset) score the case the on-disk calibration.yaml pins.
_DEFAULT_CASE = "GEO:32.43,115.61"

INITIAL_STORAGE = "0,100,0,5,0"        # Si,Su,Sf,Ss,Sp — all validated runs' states

# Set by _apply_case() before any work; every function below reads these globals,
# exactly as the single-case drivers read their module constants.
TARGET_CASE_ID = None
TARGET_STCD = None
TARGET_OBS_ID = None
OBS_FILE = None
OBS_ENCODING = None
BASIN_DIR = None
FORCING = None
BASIN_META = None
META_KIND = None
GAUGE_LATLON = None
TEMPLATE_CONFIG = None
DEFAULTS = None
SPLITS = None

RTOL = 1e-9         # our own write->read agreement; the kit re-checks at 1e-6


class Fail(Exception):
    """Anything that must produce NO metrics file."""


def die(msg: str, code: int = 1):
    print(f"[calib_run] FAIL: {msg}", file=sys.stderr, flush=True)
    sys.exit(code)


def _close(a: float, b: float) -> bool:
    return math.isclose(float(a), float(b), rel_tol=RTOL, abs_tol=1e-12)


def _apply_case(tag: str):
    """Bind the module constants to ONE commissioned case.  Fail closed on a tag
    that names no commissioned case — never guess a gauge."""
    global TARGET_CASE_ID, TARGET_STCD, TARGET_OBS_ID, OBS_FILE, OBS_ENCODING
    global BASIN_DIR, FORCING, BASIN_META
    global META_KIND, GAUGE_LATLON, TEMPLATE_CONFIG, DEFAULTS, SPLITS
    if tag not in _CASES:
        raise Fail(f"KDT_CALIB_CASE_TAG={tag!r} names no commissioned case "
                   f"(have {sorted(_CASES)}); refusing to guess a gauge")
    c = _CASES[tag]
    TARGET_CASE_ID = tag
    TARGET_STCD = c["target_stcd"]
    TARGET_OBS_ID = c.get("obs_label_prefix", "china_gaugeflux")
    OBS_FILE = c["obs_file"]
    OBS_ENCODING = c.get("obs_encoding", "utf-8")
    BASIN_DIR = c["basin_dir"]
    FORCING = BASIN_DIR.joinpath(*c["forcing_rel"])
    BASIN_META = BASIN_DIR.joinpath(*c["meta_rel"])
    META_KIND = c["meta_kind"]
    GAUGE_LATLON = c["gauge_latlon"]
    TEMPLATE_CONFIG = BASIN_DIR.joinpath(*c["template_rel"])
    DEFAULTS = dict(c["defaults"])
    SPLITS = dict(c["splits"])
    if set(DEFAULTS) != set(HBV_PARAM_NAMES):
        raise Fail(f"case {tag}: defaults keys != HBV_PARAM_NAMES")


_LOCK_FH = None            # module-global: the flock must live until process exit


def acquire_workdir_lock(workdir: Path):
    """Serialize evals that share a --workdir (the kit keys its workdir on the MODEL
    only, so concurrent kit processes hand their evals the same one).

    WAITS for a busy peer — polled LOCK_NB against a bounded deadline — rather than
    failing: raising here turned a scheduling collision into a bogus baseline-{}
    `screen_failed` when the loser was the kit's default-params probe.  The deadline
    (env KDT_CALIB_LOCK_TIMEOUT_S, default 7200 s vs a ~2 s eval) only guards
    against a dead peer holding the lock forever; on timeout we exit nonzero with
    --out already cleared, so nothing stale survives.  The lock is held through the
    metrics write and released by the OS at process exit.
    """
    global _LOCK_FH
    workdir.mkdir(parents=True, exist_ok=True)
    lock_path = workdir / ".kdt_calib.lock"
    _LOCK_FH = open(lock_path, "a")            # append: never truncate a peer's open fd
    try:
        timeout_s = float(os.environ.get("KDT_CALIB_LOCK_TIMEOUT_S", "7200"))
    except ValueError:
        timeout_s = 7200.0
    deadline = time.monotonic() + timeout_s
    waited = False
    while True:
        try:
            fcntl.flock(_LOCK_FH.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            if waited:
                print(f"[calib_run] acquired {lock_path} after waiting", flush=True)
            return
        except BlockingIOError:
            if not waited:
                print(f"[calib_run] workdir busy (a concurrent eval holds "
                      f"{lock_path}); waiting up to {timeout_s:g}s", flush=True)
                waited = True
            if time.monotonic() >= deadline:
                raise Fail(f"timed out after {timeout_s:g}s waiting for {lock_path}; "
                           f"a peer eval appears wedged — no metrics written")
            time.sleep(0.5)


def check_prepared():
    missing = [str(p) for p in (FORCING, TEMPLATE_CONFIG, OBS_FILE, BASIN_META)
               if not p.exists()]
    if missing:
        raise Fail(
            f"prepared artifact(s) absent: {missing}.  Rebuild them once with the KI's "
            f"prepare steps (build_basin_points -> convert_forcing_to_hbv -> "
            f"build_hbv_config); calib_run.py never rebuilds inputs per eval."
        )


def resolve_case() -> tuple[str | None, float]:
    """Read the basin geometry THIS eval actually uses out of the case's sidecar,
    verify it describes the target case's gauge, and return the drainage area that
    converts the observations (m3/s -> mm/day).

    meta_kind "basin_points_meta" (GEO cases): the sidecar's ``gauge`` lat/lon is
    the snap target and ``area_km2_for_conversion`` the MERIT upa area — the
    case_id is DERIVED from those coordinates, so a wrong basin cannot be paired
    with a right-looking label.

    meta_kind "basin_geometry" (LOC case): the older sidecar schema carries the
    SNAPPED outlet (snapped_lat/lon) + ``area_km2``; the outlet is cross-checked
    against the pinned gauge coordinates (snap radius 15 px on 0.1deg MERIT upa,
    so a ~0.1deg tolerance separates 九江 from any other Yangtze gauge in the
    dataset) and the case_id is derived LATER from the station name read out of
    the obs series actually scored (load_obs) — again from a scored artifact,
    never a free label.
    """
    meta = json.loads(BASIN_META.read_text())
    if META_KIND == "basin_points_meta":
        if not meta.get("snap_ok"):
            raise Fail(f"{BASIN_META} has snap_ok=false; the drainage area is unverified "
                       f"and every observed mm/day would be silently rescaled")
        lat = float(meta["gauge"]["lat"])
        lon = float(meta["gauge"]["lon"])
        case_id = f"GEO:{lat:g},{lon:g}"
        if case_id != TARGET_CASE_ID:
            raise Fail(f"basin geometry at {BASIN_META} describes {case_id}, not the "
                       f"target case {TARGET_CASE_ID}; refusing to score a different gauge")
        area_km2 = float(meta["area_km2_for_conversion"])
    elif META_KIND == "basin_geometry":
        lat = float(meta["snapped_lat"])
        lon = float(meta["snapped_lon"])
        glat, glon = GAUGE_LATLON
        if abs(lat - glat) > 0.1 or abs(lon - glon) > 0.1:
            raise Fail(f"basin geometry at {BASIN_META} snapped to ({lat:.4f},{lon:.4f}), "
                       f"not the {TARGET_CASE_ID} gauge ({glat},{glon}); refusing to "
                       f"score a different basin")
        disagree = float(meta.get("area_disagreement_pct", 0.0))
        if not (0.0 <= disagree < 10.0):
            raise Fail(f"{BASIN_META} area_disagreement_pct={disagree!r}; the delineated "
                       f"area is unverified against HydroBASINS")
        case_id = None            # finalized from the scored obs' station name in main()
        area_km2 = float(meta["area_km2"])
    else:
        raise Fail(f"unknown meta_kind {META_KIND!r} for case {TARGET_CASE_ID}")
    if not (area_km2 > 0 and math.isfinite(area_km2)):
        raise Fail(f"non-physical drainage area {area_km2!r} in {BASIN_META}")
    return case_id, area_km2


def inject_config(p: dict, dst: str) -> dict:
    """Write config.json via the KI's build_hbv_config.build(), then read the nine
    parameters BACK out of the file the BMI driver actually opens.

    build_hbv_config writes our CSV tokens back verbatim (whitespace-stripped only),
    and we pass ``str(float(...))`` (Python repr, which round-trips a float exactly),
    so the read-back below is the value HBV_bmi.set_pars will parse — never an echo of
    our own request.  Values outside the plausible ranges only WARN (build_hbv_config
    does not clamp), so a Morris screen sampling near a bound runs rather than crashing.
    """
    params_csv = ",".join(str(float(p[name])) for name in HBV_PARAM_NAMES)
    build_config(
        forcing=str(FORCING),
        params=params_csv,
        storage=INITIAL_STORAGE,
        out_path=dst,
        template=str(TEMPLATE_CONFIG),
    )
    with open(dst) as f:
        cfg = json.load(f)
    back = [float(x) for x in str(cfg["parameters"]).split(",")]
    if len(back) != len(HBV_PARAM_NAMES):
        raise Fail(f"config.json holds {len(back)} parameters, expected {len(HBV_PARAM_NAMES)}")
    applied = {name: back[i] for i, name in enumerate(HBV_PARAM_NAMES)}
    # verify the effective artifact still points at THIS case's forcing
    for k in ("precipitation_file", "potential_evaporation_file", "mean_temperature_file"):
        if os.path.abspath(cfg[k]) != os.path.abspath(str(FORCING)):
            raise Fail(f"config.json {k} is {cfg[k]!r}, not the prepared forcing {FORCING}")
    return applied


def load_obs(area_km2: float) -> tuple[pd.Series, str, list[str]]:
    """Gauge file (china_gaugeflux layout), tab-separated: stcd  dates  z  Q  name.
    Q is m3/s, -99 / negatives = missing, dates unpadded (e.g. 1952-5-30); the file
    encoding is a per-case constant (the CNGF:51030 王家坝 file is GBK).  Convert to
    mm/day with the basin area so it is directly comparable to HBV's mm/day Q — the
    same conversion validate_hbv._load_obs applies with --area_km2, and the one the
    selected case's validated real_case run scored with.

    Returns the series, a scored_obs label built from what was actually read (path +
    the distinct stcd values surviving the filter), and the distinct station NAMES —
    all derived from the scored data rather than asserted, so the ``__kdt__``
    declaration cannot diverge from it.  A file whose stcd is not the selected
    case's gauge aborts.
    """
    o = pd.read_csv(OBS_FILE, sep="\t", encoding=OBS_ENCODING)
    for col in ("dates", "Q", "stcd"):
        if col not in o.columns:
            raise Fail(f"obs file {OBS_FILE} lacks a {col!r} column (have {list(o.columns)})")
    o["date"] = pd.to_datetime(o["dates"], format="mixed", errors="coerce")
    o["Q"] = pd.to_numeric(o["Q"], errors="coerce")
    o = o[(o["Q"] >= 0.0) & o["date"].notna()].copy()   # -99 / negatives are no-data
    if o.empty:
        raise Fail(f"obs file {OBS_FILE} yielded no valid discharge records")

    stcds = sorted({int(s) for s in pd.to_numeric(o["stcd"], errors="coerce").dropna()})
    if stcds != [TARGET_STCD]:
        raise Fail(f"obs file {OBS_FILE} carries station code(s) {stcds}, not the target "
                   f"gauge {TARGET_STCD}; refusing to score a different station")
    names = sorted(set(o["name"].astype(str))) if "name" in o.columns else []
    label = (f"{TARGET_OBS_ID}:{stcds[0]}"
             + (f" ({'/'.join(names)})" if names else "")
             + f" @ {OBS_FILE}")

    o["obs"] = o["Q"] * 86400.0 / (area_km2 * 1e3)      # m3/s -> mm/day
    return o.set_index("date")["obs"].sort_index(), label, names


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    # ---- 0. STALE-OUTPUT SAFETY --------------------------------------------
    out_path = Path(args.out)
    try:
        out_path.unlink()
        print(f"[calib_run] removed stale metrics file {args.out!r}", flush=True)
    except FileNotFoundError:
        pass
    except OSError as e:
        raise Fail(f"cannot remove stale metrics file {args.out!r}: {e}")

    # ---- 0b. bind to the invoking kit's commissioned case -------------------
    tag = (os.environ.get("KDT_CALIB_CASE_TAG") or "").strip() or _DEFAULT_CASE
    _apply_case(tag)

    # ---- 0c. serialize evals sharing this --workdir (kit workdir = model-keyed) ----
    acquire_workdir_lock(Path(args.workdir).resolve())

    check_prepared()
    case_id, area_km2 = resolve_case()

    # ---- 1. the candidate vector -------------------------------------------
    pf = os.environ.get("KDT_CALIB_PARAMS")
    handed: dict = {}
    if pf:
        if not os.path.exists(pf):
            raise Fail(f"KDT_CALIB_PARAMS={pf!r} does not exist")
        handed = json.loads(Path(pf).read_text())
        if not isinstance(handed, dict):
            raise Fail("KDT_CALIB_PARAMS must contain a JSON object")
        unknown = set(handed) - set(DEFAULTS)
        if unknown:                                    # fail closed on a param we can't inject
            raise Fail(f"handed unknown parameter(s) {sorted(unknown)}")
    p = dict(DEFAULTS)
    p.update({k: float(v) for k, v in handed.items()})

    split = os.environ.get("KDT_CALIB_SPLIT") or "_both"
    if split not in SPLITS:
        raise Fail(f"unknown KDT_CALIB_SPLIT {split!r}")
    s0, s1 = SPLITS[split]

    # ---- 2. private eval workdir -------------------------------------------
    wd = Path(args.workdir).resolve() / "run"
    shutil.rmtree(wd, ignore_errors=True)
    wd.mkdir(parents=True)
    cfg_path = wd / "config.json"
    out_dir = wd / "bmi_out"

    # ---- 3. inject + read back ---------------------------------------------
    applied = inject_config(p, str(cfg_path))
    for name, want in p.items():                       # write->read agreement, every param
        if name not in applied:
            raise Fail(f"{name} was never read back from config.json")
        if not _close(applied[name], want):
            raise Fail(f"{name}: wrote {want!r}, read back {applied[name]!r}")

    # ---- 4. the real model --------------------------------------------------
    t0 = time.time()
    # collect_all=False: we score Q only, and a q_only run makes parse_hbv_output skip
    # the water-balance / AET>PET blocks (they need the flux/storage columns) — exactly
    # the aet_pet_tol=None scoring path calibrate_hbv uses so a non-physical trial is
    # SCORED, not crashed.  copy_to_workspace=False runs in our private wd (the config's
    # forcing paths are absolute), avoiding a per-eval copy of the forcing.
    run_hbv(str(cfg_path), str(out_dir), collect_all=False, copy_to_workspace=False)
    df = assemble_output(str(out_dir), str(cfg_path), aet_pet_tol=None)
    df["date"] = pd.to_datetime(df["date"])
    sim = df.set_index("date")["Q"].sort_index()

    # ---- 5. score -----------------------------------------------------------
    obs, scored_obs, names = load_obs(area_km2)
    if case_id is None:
        # LOC case: the id is the station name of the series actually scored.
        if len(names) != 1:
            raise Fail(f"obs file {OBS_FILE} carries station name(s) {names}; cannot "
                       f"derive an unambiguous LOC case id")
        case_id = f"LOC:{names[0]}"
        if case_id != TARGET_CASE_ID:
            raise Fail(f"obs series is station {case_id!r}, not the target case "
                       f"{TARGET_CASE_ID!r}; refusing to score a different gauge")
    paired = pd.concat([obs.rename("obs"), sim.rename("sim")], axis=1).dropna().loc[s0:s1]
    if len(paired) < 2:
        raise Fail(f"no obs/sim overlap on split {split} ({s0}..{s1})")
    m = {k.lower(): float(v) for k, v in
         all_metrics(paired["obs"].to_numpy(), paired["sim"].to_numpy()).items()}
    if not math.isfinite(m["nse"]):
        raise Fail(f"non-finite NSE on split {split}")

    out = {
        "nse": m["nse"], "kge": m["kge"], "pbias": m["pbias"],
        "r": m.get("r"), "rmse": m.get("rmse"),
        "__kdt__": {
            # EVERY key handed is echoed (staged-frozen params included); with no
            # KDT_CALIB_PARAMS the full default vector is echoed.
            "applied_params": {k: applied[k] for k in (handed or p)},
            # Both DERIVED above from the artifacts actually used: case_id from the
            # basin sidecar gauge (GEO cases) or the scored obs' station name (LOC
            # case, stcd independently asserted), scored_obs from the obs file path
            # + the stcd read out of it.
            "case_id": case_id,
            "scored_obs": scored_obs,
            "area_km2": area_km2,
            "split": split, "score_period": [s0, s1],
            "n_paired_days": int(len(paired)),
            "wallclock_s": round(time.time() - t0, 2),
        },
    }
    # Atomic write: a kill mid-write must not leave a truncated JSON the kit could
    # parse as a (bad but finite) result.
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = out_path.with_suffix(out_path.suffix + f".partial.{os.getpid()}")
    tmp_out.write_text(json.dumps(out, indent=2, ensure_ascii=False))
    os.replace(tmp_out, out_path)
    print(f"[calib_run] case={case_id} split={split} n={len(paired)} "
          f"nse={m['nse']:.4f} kge={m['kge']:.4f} pbias={m['pbias']:+.2f}% "
          f"({out['__kdt__']['wallclock_s']}s)", flush=True)

    if os.environ.get("KDT_HBV_KEEP_WORKDIR", "0") != "1":
        shutil.rmtree(wd, ignore_errors=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Fail as e:
        die(str(e))
    except Exception as e:                             # never leave a half-written metrics file
        die(f"{type(e).__name__}: {e}", code=2)

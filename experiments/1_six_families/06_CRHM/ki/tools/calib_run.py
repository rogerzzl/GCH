#!/usr/bin/env python3
"""
Knowledge Infrastructure -- Calibration Runner (programmatic, NOT an agent)
==========================================================================
Tool ID:      calib_run  (CRHM multi-variable: discharge + SWE, Blue River 08LB038)
Stage:        calibration

TARGET CASE (PINNED -- this runner scores THIS gauge + THIS pillow and no other)
-------------------------------------------------------------------------------
  case_id      OBS:hydat
  site         Blue River near Blue River, North Thompson, BC, Canada
               (52.117 N, -119.302 W); deck basin_area 272 km2; 3 elevation
               HRUs (Alpine 1923 / Forest 1546 / Valley 1070 m; hru_area
               91/91/90 km2). gwwhereto = 3 3 0 (HRU1/2 gw cascades into HRU3).
  gauge / obs  HYDAT 08LB038 (Canada National Water Data Archive), daily
               discharge m3/s, staged at
               outputs/crhm_08lb038_blueriver/obs_08LB038.csv (2005-2015, 4017
               days, no gaps).
  quantity 1   discharge -- dag var `basinflow_s`, obs_shape point_time_series,
               determining_metric NSE.
  quantity 2   SWE       -- dag var `SWE`, obs_shape point_time_series, vs the
               CanSWE snow-pillow BCE-1E02P "MOUNT COOK - PILLOW" (52.1821 N,
               -119.3227 W, 1570 m, ~7.4 km from the gauge, INSIDE the basin
               elevation band; 2622 daily obs 2005-2015). Sim SWE = elevation
               interpolation between the Alpine (SWE(1),1923 m) and Forest
               (SWE(2),1546 m) HRUs at the 1570 m pillow elevation.

WHY THIS CASE (poor uncalibrated baseline, unlike Dore)
-------------------------------------------------------
At the honest UNCALIBRATED state -- raw NASA POWER forcing with NO orographic
precipitation correction (ClimChng_precip = 1.0) -- CRHM here scores FULL
2006-2015 discharge NSE ~0.44, KGE ~0.31, PBIAS ~-46% (a large volume deficit:
NASA POWER under-catches this windward Cariboo/Monashee basin's precipitation),
and correspondingly UNDER-accumulates SWE. This is a genuinely poor baseline
with real headroom (the basin's best hand-tuned deck reaches only ~0.64), so a
joint discharge+SWE calibration has a fair chance to improve BOTH -- the
opposite of the Dore case (baseline NSE 0.71, calibration only over-fits).

INJECTION MODE: runner. This runner rewrites the parameter value rows of a
byte-pinned COPY of the staged Blue River deck (blue.prj), preserving each
row's per-HRU RATIO while placing the calibrated scalar exactly at the deck's
read index, validates every written value against the deck's own declared
`<lo to hi>` window (CRHM hard-errors rather than clamps), reads every value
BACK out of the generated .prj, then runs the real CRHM binary via the KI
tools. FAIL-CLOSED: any contract/injection/run failure exits nonzero with NO
metrics file (scored +inf by the kit).

USAGE   python3 calib_run.py --workdir <fresh_dir> --out <metrics.json>
ENV     KDT_CALIB_PARAMS  path to {"name": value, ...} (runner mode)
        KDT_CALIB_SPLIT   "calibration" | "holdout"  (unset -> full 2006-2015)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

# ki_tools_common must win over any same-named PyPI package (insert(0)).
sys.path.insert(0, "<model_server>/models/ki_tools_common")

# --------------------------------------------------------------------------- #
# PINNED PATHS
# --------------------------------------------------------------------------- #
KI = Path("<model_server>/models/CRHM/knowledge_infrastructure")   # real CRHM tools
TOOLS = KI / "tools"
SWE_OBS_CSV = Path(__file__).resolve().parent.parent / "calib" / "swe_obs_BCE-1E02P.csv"
SWE_PILLOW_ELEV = 1570.0        # CanSWE BCE-1E02P "MOUNT COOK - PILLOW"
HRU_ELEV = [1923.0, 1546.0, 1070.0]   # SWE(1)=Alpine, SWE(2)=Forest, SWE(3)=Valley
STAGE = Path("<model_server>/outputs/crhm_08lb038_blueriver")
TEMPLATE_PRJ = STAGE / "crhm" / "blue.prj"              # staged Blue River deck
OBS_FORC = STAGE / "crhm" / "blue.obs"                  # 11-yr hourly NASA POWER
OBS_CSV = STAGE / "obs_08LB038.csv"                     # HYDAT daily discharge
CRHM_EXE = Path("<model_server>/model/crhmcode/crhmcode/build/crhm")

TEMPLATE_SHA256 = "b8352378c5c77acb252792c968148963a4986d342a9fee768deb0f1d15c2a044"
FORCING_SHA256 = "e5caef10c938632220940a108dd7669ebc00a0f2fbce5ed5b457ef9b1809df4f"

# --------------------------------------------------------------------------- #
# PINNED TARGET CASE
# --------------------------------------------------------------------------- #
CASE_ID = "OBS:hydat"
OBS_NETWORK = "hydat"
OBS_STATION = "08LB038"
OBS_SITE_NAME = "Blue River near Blue River"
OBS_UNIT = "m3/s"
GAUGE_LAT, GAUGE_LON = 52.117, -119.302
GAUGE_AREA_KM2 = 272.0
DECK_AREA_KM2 = 272.0
AREA_TOL_PCT = 5.0

SIM_START = (2005, 1, 1)
SIM_END = (2015, 12, 31)
CAL_WINDOW = ("2006-01-01", "2010-12-31")
VAL_WINDOW = ("2011-01-01", "2015-12-31")
FULL_WINDOW = ("2006-01-01", "2015-12-31")

# --------------------------------------------------------------------------- #
# OBS CONTRACT (discharge) -- read + asserted before scoring
# --------------------------------------------------------------------------- #
OBS_CONTRACT = {
    "columns": ["date", "Q_m3s"],
    "file_sha256": "858f7db00909450a174146ff5da0d08e5818a81a98b106db5171b769096033ab",
    "date_format": "%Y-%m-%d",
    "unit": OBS_UNIT,
    "record": {"first": "2005-01-01", "last": "2015-12-31", "n_rows": 4017,
               "calendar_gaps": 0, "duplicates": 0, "nan": 0, "negative": 0},
    "splits": {
        "calibration": {
            "window": CAL_WINDOW, "n_valid_days": 1826,
            "first_valid": "2006-01-01", "last_valid": "2010-12-31",
            "min": 1.2100000381469729, "max": 80.0999984741211,
            "mean": 9.608773258403515, "missing_dates": [],
            "series_sha256": "02f09d0df2bdd3819664fb844b3952086e56e0a686dffee67738795b70a4bafb",
        },
        "holdout": {
            "window": VAL_WINDOW, "n_valid_days": 1826,
            "first_valid": "2011-01-01", "last_valid": "2015-12-31",
            "min": 0.8669999837875366, "max": 99.5,
            "mean": 11.494231641064077, "missing_dates": [],
            "series_sha256": "c0cb6ab1a1c288a11c5ef7f49fedce055a2007559ff32a175ce1b04a5d6750bd",
        },
        "full": {
            "window": FULL_WINDOW, "n_valid_days": 3652,
            "first_valid": "2006-01-01", "last_valid": "2015-12-31",
            "min": 0.8669999837875366, "max": 99.5,
            "mean": 10.551502449733796, "missing_dates": [],
            "series_sha256": "e4000b9832cea639ea012b5521b31ffd443ff3cafc9e6aea4fd814d33cd9c35e",
        },
    },
}
_STAT_RTOL = 1e-8

NHRU = 3

DECK_IDENTITY = {
    "Shared basin_area": [DECK_AREA_KM2],
    "Shared hru_area": [91.0, 91.0, 90.0],
    "Shared hru_elev": [1923.0, 1546.0, 1070.0],
    "Shared hru_lat": [GAUGE_LAT] * 3,
    "Netroute gwwhereto": [3.0, 3.0, 0.0],
    "Netroute whereto": [3.0, 3.0, 0.0],
}

# --------------------------------------------------------------------------- #
# PARAMETER SPEC. Every key exists in the staged Blue River deck.
#   shape "all"     -> obs_elev 3x3 block, one scalar to every value.
#         "uniform" -> the same scalar on all 3 HRUs.
#         "profile" -> preserve the TEMPLATE row's per-HRU RATIO; the calibrated
#                      scalar is placed EXACTLY at read_idx, the other HRUs are
#                      scaled by scalar/template[read_idx] (a zero entry stays
#                      zero). This adapts to Blue River's own profiles with no
#                      hardcoded ratios.
#   read_idx : which value on the .prj row carries the calibrated scalar.
# --------------------------------------------------------------------------- #
PARAM_SPEC = {
    # forcing translation
    "obs_elev":                {"key": "obs obs_elev",            "shape": "all",     "read_idx": 0},
    "lapse_rate":              {"key": "obs lapse_rate",          "shape": "uniform", "read_idx": 0},
    "ClimChng_precip":         {"key": "obs ClimChng_precip",     "shape": "uniform", "read_idx": 0},
    "precip_elev_adj":         {"key": "obs precip_elev_adj",     "shape": "profile", "read_idx": 0},
    "tmax_allrain":            {"key": "obs tmax_allrain",        "shape": "uniform", "read_idx": 0},
    "tmax_allsnow":            {"key": "obs tmax_allsnow",        "shape": "uniform", "read_idx": 0},
    "snow_rain_determination": {"key": "obs snow_rain_determination", "shape": "uniform",
                                "read_idx": 0, "integer": True},
    # snowmelt energy
    "Albedo_snow":             {"key": "albedo Albedo_snow",      "shape": "profile", "read_idx": 0},
    # blowing snow (kept for the dag wind edge; Morris will demote if inert)
    "pbsm_fetch":              {"key": "pbsm fetch",              "shape": "profile", "read_idx": 2},
    # frozen-soil infiltration
    "crack_fallstat":          {"key": "crack fallstat",          "shape": "profile", "read_idx": 2},
    "crack_Major":             {"key": "crack Major",             "shape": "uniform", "read_idx": 0},
    # evaporation
    "evap_F_Qg":               {"key": "evap F_Qg",               "shape": "uniform", "read_idx": 0},
    # soil / groundwater stores
    "Sdmax":                   {"key": "Shared Sdmax",            "shape": "profile", "read_idx": 2},
    "soil_moist_max":          {"key": "Soil soil_moist_max",     "shape": "profile", "read_idx": 2},
    "soil_rechr_max":          {"key": "Shared soil_rechr_max",   "shape": "profile", "read_idx": 2},
    "rechr_ssr_K":             {"key": "Soil rechr_ssr_K",        "shape": "uniform", "read_idx": 0},
    "lower_ssr_K":             {"key": "Soil lower_ssr_K",        "shape": "uniform", "read_idx": 0},
    "soil_gw_K":               {"key": "Soil soil_gw_K",          "shape": "uniform", "read_idx": 0},
    "gw_max":                  {"key": "Soil gw_max",             "shape": "profile", "read_idx": 1},
    "gw_K":                    {"key": "Soil gw_K",               "shape": "uniform", "read_idx": 0},
    # routing storage
    "Kstorage":                {"key": "Netroute Kstorage",       "shape": "profile", "read_idx": 1},
    "Lag":                     {"key": "Netroute Lag",            "shape": "profile", "read_idx": 1},
    "runKstorage":             {"key": "Netroute runKstorage",    "shape": "uniform", "read_idx": 0},
    "ssrKstorage":             {"key": "Netroute ssrKstorage",    "shape": "uniform", "read_idx": 0},
    "gwKstorage":              {"key": "Netroute gwKstorage",     "shape": "uniform", "read_idx": 0},
    "gwLag":                   {"key": "Netroute gwLag",          "shape": "uniform", "read_idx": 0},
}

# DEFAULTS = the staged Blue River base deck (blue.prj) values EXCEPT
# ClimChng_precip = 1.0 -> the honest UNCALIBRATED state (raw NASA POWER, no
# orographic correction) whose FULL 2006-2015 discharge NSE is ~0.44.
PARAM_DEFAULTS = {
    "obs_elev": 1800.0,
    "lapse_rate": 0.75,
    "ClimChng_precip": 1.0,      # <-- uncorrected forcing = poor baseline
    "precip_elev_adj": 0.0005,
    "tmax_allrain": 2.0,
    "tmax_allsnow": 0.0,
    "snow_rain_determination": 0,
    "Albedo_snow": 0.85,
    "pbsm_fetch": 2000.0,
    "crack_fallstat": 50.0,
    "crack_Major": 5.0,
    "evap_F_Qg": 0.05,
    "Sdmax": 20.0,
    "soil_moist_max": 250.0,
    "soil_rechr_max": 80.0,
    "rechr_ssr_K": 0.01,
    "lower_ssr_K": 0.001,
    "soil_gw_K": 6.0,
    "gw_max": 1500.0,
    "gw_K": 1.0,
    "Kstorage": 24.0,
    "Lag": 72.0,
    "runKstorage": 0.0,
    "ssrKstorage": 0.0,
    "gwKstorage": 50.0,
    "gwLag": 500.0,
}

GW_INIT_FRACTION = 0.5
READBACK_RTOL = 1e-9


class Fail(Exception):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def run_tool(script: Path, args, label=None):
    cmd = [sys.executable, str(script)] + [str(a) for a in args]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise Fail(f"{label or script.name} rc={p.returncode}\n"
                   f"STDOUT:\n{p.stdout[-3000:]}\nSTDERR:\n{p.stderr[-3000:]}")
    return p.stdout + "\n" + p.stderr


def load_requested():
    pf = os.environ.get("KDT_CALIB_PARAMS")
    if not pf:
        return dict(PARAM_DEFAULTS), False
    p = Path(pf)
    if not p.is_file():
        raise Fail(f"KDT_CALIB_PARAMS points at a missing file: {pf}")
    with open(p, "r") as fh:
        raw = json.load(fh)
    if not isinstance(raw, dict):
        raise Fail("KDT_CALIB_PARAMS JSON must be an object {name: value}")
    unknown = sorted(set(raw) - set(PARAM_SPEC))
    if unknown:
        raise Fail(f"unknown calibration parameter(s): {unknown}")
    vec = dict(PARAM_DEFAULTS)
    for k, v in raw.items():
        try:
            fv = float(v)
        except (TypeError, ValueError):
            raise Fail(f"parameter {k!r} is not numeric: {v!r}")
        if not math.isfinite(fv):
            raise Fail(f"parameter {k!r} is not finite: {v!r}")
        vec[k] = int(round(fv)) if PARAM_SPEC[k].get("integer") else fv
    return vec, True


def _fmt_num(v: float) -> str:
    if float(v) == int(v) and abs(v) < 1e15:
        return str(int(v))
    return repr(float(v))


_DECL_RANGE = re.compile(r"^(\S+)\s+(\S+)\s+<([^>]*)>\s*$")


def _parse_decl_range(spec_text: str):
    m = re.match(r"\s*(\S+)\s+to\s+(\S+)\s*$", spec_text)
    if not m:
        raise Fail(f"unparseable declared range <{spec_text}>")
    return float(m.group(1)), float(m.group(2))


def _is_numeric_row(line: str) -> bool:
    toks = line.split()
    if not toks:
        return False
    try:
        [float(t) for t in toks]
        return True
    except ValueError:
        return False


def parse_deck(text: str):
    lines = text.split("\n")
    table = {}
    in_block = False
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if s == "Parameters:":
            in_block = True
            i += 1
            continue
        if in_block and (s.startswith("Initial_State") or s.startswith("Final_State")):
            break
        if in_block:
            m = _DECL_RANGE.match(s)
            if m:
                key = f"{m.group(1)} {m.group(2)}"
                lo, hi = _parse_decl_range(m.group(3))
                rows = []
                j = i + 1
                while j < len(lines) and _is_numeric_row(lines[j].strip()):
                    rows.append(j)
                    j += 1
                table[key] = {"lo": lo, "hi": hi, "rows": rows}
                i = j
                continue
        i += 1
    return table, lines


def deck_values(text: str, key: str):
    table, lines = parse_deck(text)
    if key not in table:
        raise Fail(f"deck has no parameter '{key}'")
    out = []
    for j in table[key]["rows"]:
        out.extend(float(t) for t in lines[j].split())
    return out


def _template_first_row(table, lines, key):
    """The FIRST value row of `key` (the per-HRU profile carrier)."""
    if key not in table:
        raise Fail(f"deck has no parameter '{key}'")
    rows = table[key]["rows"]
    if not rows:
        raise Fail(f"deck parameter '{key}' has no value rows")
    return [float(t) for t in lines[rows[0]].split()]


def assert_template_identity(text: str):
    for key, want in DECK_IDENTITY.items():
        got = deck_values(text, key)
        if len(got) != len(want) or any(
                not math.isclose(g, w, rel_tol=1e-9, abs_tol=1e-9)
                for g, w in zip(got, want)):
            raise Fail(f"template deck identity mismatch on '{key}': "
                       f"{got} != expected {want} -- wrong/rebuilt domain")
    if "blue.obs" not in text:
        raise Fail("template deck does not reference blue.obs")
    for token in ("2005 1 1", "2015 12 31"):
        if token not in text:
            raise Fail(f"template deck lost its simulation window ({token})")
    area = deck_values(text, "Shared basin_area")[0]
    err = 100.0 * (area - GAUGE_AREA_KM2) / GAUGE_AREA_KM2
    if abs(err) > AREA_TOL_PCT:
        raise Fail(f"deck area {area} km2 is {err:+.1f}% off HYDAT {OBS_STATION}")


def hru_values(name: str, scalar, template_row) -> list:
    """One calibrated scalar -> per-HRU value list, preserving template ratios."""
    spec = PARAM_SPEC[name]
    shape = spec["shape"]
    ridx = spec["read_idx"]
    if spec.get("integer"):
        scalar = int(round(scalar))
    if shape in ("all", "uniform"):
        return [scalar] * NHRU
    # profile: scale the template row to hit `scalar` at read_idx, keep ratios
    base = float(template_row[ridx]) if ridx < len(template_row) else 0.0
    vals = list(template_row[:NHRU]) if len(template_row) >= NHRU else list(template_row)
    if len(vals) != NHRU:
        raise Fail(f"{name}: template row {template_row} not {NHRU}-wide")
    if base == 0.0:
        # cannot scale by ratio from a zero carrier -> uniform fallback
        return [float(scalar)] * NHRU
    factor = float(scalar) / base
    out = [round(float(v) * factor, 6) for v in vals]
    out[ridx] = float(scalar)     # exact at the read index
    return out


def inject(text: str, vec) -> str:
    table, lines = parse_deck(text)
    writes = {}
    for name, spec in PARAM_SPEC.items():
        trow = _template_first_row(table, lines, spec["key"])
        writes[spec["key"]] = hru_values(name, vec[name], trow)
    # derived: gw_init = GW_INIT_FRACTION x per-HRU gw_max
    writes["Soil gw_init"] = [round(GW_INIT_FRACTION * v, 6)
                              for v in writes["Soil gw_max"]]
    for key, vals in writes.items():
        if key not in table:
            raise Fail(f"deck has no parameter '{key}' to inject")
        ent = table[key]
        if not ent["rows"]:
            raise Fail(f"deck parameter '{key}' has no value rows")
        for v in vals:
            if not (ent["lo"] <= float(v) <= ent["hi"]):
                raise Fail(f"{key}={v} outside declared window "
                           f"<{ent['lo']} to {ent['hi']}>")
        row_txt = " ".join(_fmt_num(v) for v in vals)
        for j in ent["rows"]:
            lines[j] = row_txt
    return "\n".join(lines)


def read_back(prj_path: Path, vec):
    text = prj_path.read_text()
    applied, problems = {}, []
    for name, spec in PARAM_SPEC.items():
        try:
            vals = deck_values(text, spec["key"])
        except Fail as e:
            problems.append(str(e))
            continue
        idx = spec["read_idx"]
        if idx >= len(vals):
            problems.append(f"{name}: '{spec['key']}' has {len(vals)} values")
            continue
        got = vals[idx]
        want = float(int(round(vec[name])) if spec.get("integer") else vec[name])
        if spec.get("integer"):
            got_cmp, ok = int(round(got)), int(round(got)) == int(round(want))
        else:
            got_cmp = got
            ok = math.isclose(got, want, rel_tol=READBACK_RTOL, abs_tol=1e-12)
        if not ok:
            problems.append(f"{name}: requested {want!r} but .prj carries {got!r}")
        applied[name] = got_cmp
    gw_max_vals = deck_values(text, "Soil gw_max")
    gw_init_vals = deck_values(text, "Soil gw_init")
    for gm, gi in zip(gw_max_vals, gw_init_vals):
        if not math.isclose(gi, round(GW_INIT_FRACTION * gm, 6),
                            rel_tol=1e-9, abs_tol=1e-9):
            problems.append(f"derived gw_init {gi} != {GW_INIT_FRACTION} x gw_max {gm}")
    if problems:
        raise Fail("parameter read-back FAILED:\n  " + "\n  ".join(problems))
    return applied


def load_obs():
    if not OBS_CSV.is_file():
        raise Fail(f"observation file missing: {OBS_CSV}")
    digest = sha256_file(OBS_CSV)
    if digest != OBS_CONTRACT["file_sha256"]:
        raise Fail(f"obs file sha256 {digest} != declared -- series changed")
    m = re.match(r"^obs_(\w+)\.csv$", OBS_CSV.name)
    if not m or m.group(1) != OBS_STATION:
        raise Fail(f"obs file {OBS_CSV.name} does not carry station {OBS_STATION}")
    station_id = m.group(1)
    with open(OBS_CSV, "r") as fh:
        df = pd.read_csv(fh, dtype=str)
    if list(df.columns) != OBS_CONTRACT["columns"]:
        raise Fail(f"obs columns {list(df.columns)} != {OBS_CONTRACT['columns']}")
    dt = pd.to_datetime(df["date"], format=OBS_CONTRACT["date_format"], errors="coerce")
    if int(dt.isna().sum()):
        raise Fail(f"{int(dt.isna().sum())} unparseable dates in {OBS_CSV}")
    q = pd.to_numeric(df["Q_m3s"], errors="coerce")
    s = pd.Series(q.to_numpy(dtype=float), index=pd.DatetimeIndex(dt)).sort_index()

    rec = OBS_CONTRACT["record"]
    if len(s) != rec["n_rows"]:
        raise Fail(f"obs rows {len(s)} != {rec['n_rows']}")
    if int(s.index.duplicated().sum()) != rec["duplicates"]:
        raise Fail("obs carries duplicated dates")
    if int(s.isna().sum()) != rec["nan"]:
        raise Fail("obs carries NaN discharge values")
    if int((s < 0).sum()) != rec["negative"]:
        raise Fail("obs carries negative discharge values")
    if str(s.index.min().date()) != rec["first"] or str(s.index.max().date()) != rec["last"]:
        raise Fail("obs record span mismatch")
    gaps = pd.date_range(rec["first"], rec["last"], freq="D").difference(s.index)
    if len(gaps) != rec["calendar_gaps"]:
        raise Fail(f"obs has {len(gaps)} missing calendar days")

    for split, dec in OBS_CONTRACT["splits"].items():
        a, b = dec["window"]
        w = s[(s.index >= pd.Timestamp(a)) & (s.index <= pd.Timestamp(b))].dropna()
        if len(w) != dec["n_valid_days"]:
            raise Fail(f"obs split {split}: {len(w)} valid days != {dec['n_valid_days']}")
        if str(w.index.min().date()) != dec["first_valid"] or \
                str(w.index.max().date()) != dec["last_valid"]:
            raise Fail(f"obs split {split}: window edge mismatch")
        for stat, got in (("min", float(w.min())), ("max", float(w.max())),
                          ("mean", float(w.mean()))):
            if not math.isclose(got, float(dec[stat]), rel_tol=_STAT_RTOL, abs_tol=1e-9):
                raise Fail(f"obs split {split}: {stat} {got!r} != {dec[stat]!r}")
        digest = hashlib.sha256(
            "|".join(f"{d.date()}:{v:.6f}" for d, v in w.items()).encode()).hexdigest()
        if digest != dec["series_sha256"]:
            raise Fail(f"obs split {split}: series sha256 mismatch")

    identity = {
        "network": OBS_NETWORK, "station_id": station_id,
        "station_name": OBS_SITE_NAME, "lat": GAUGE_LAT, "lon": GAUGE_LON,
        "drainage_area_km2": GAUGE_AREA_KM2, "unit": OBS_UNIT, "file": str(OBS_CSV),
    }
    return s, identity


def check_run_health(tool_log, out_txt, df):
    health = {}
    if tool_log is None:
        raise Fail("run-health: no captured log")
    bad = [l for l in tool_log.splitlines() if "[ERROR]" in l]
    health["crhm_error_lines"] = len(bad)
    if bad:
        raise Fail("run-health: CRHM reported errors:\n  " + "\n  ".join(bad[:10]))
    if not out_txt.is_file() or out_txt.stat().st_size == 0:
        raise Fail("run-health: CRHM produced no output file")
    health["output_bytes"] = int(out_txt.stat().st_size)
    need = ["basinflow(1)", "basingw(1)"] \
        + [f"SWE({i})" for i in range(1, NHRU + 1)] \
        + [f"soil_moist({i})" for i in range(1, NHRU + 1)] \
        + [f"hru_actet({i})" for i in range(1, NHRU + 1)]
    missing = [c for c in need if c not in df.columns]
    if missing:
        raise Fail(f"run-health: parsed output missing {missing}")
    first, last = df.index.min(), df.index.max()
    health["sim_first"], health["sim_last"] = str(first), str(last)
    if first > pd.Timestamp(*SIM_START) + pd.Timedelta(hours=1):
        raise Fail(f"run-health: simulation starts {first}")
    if last < pd.Timestamp(*SIM_END):
        raise Fail(f"run-health: simulation ends {last} -- TRUNCATED")
    per_day = df.resample("D").size()
    interior = pd.date_range(FULL_WINDOW[0], FULL_WINDOW[1], freq="D")[:-1]
    short = per_day.reindex(interior)
    n_bad = int((short != 24).sum() + short.isna().sum())
    health["incomplete_days"] = n_bad
    if n_bad:
        raise Fail(f"run-health: {n_bad} incomplete day(s)")
    q = df.loc[FULL_WINDOW[0]:FULL_WINDOW[1], "basinflow(1)"]
    n_nf = int((~np.isfinite(q.to_numpy(dtype=float))).sum())
    health["nonfinite_basinflow_steps"] = n_nf
    if n_nf:
        raise Fail(f"run-health: {n_nf} non-finite basinflow steps")
    return health


def sim_daily_q(df):
    return df["basinflow(1)"].resample("D").sum() / 86400.0


def score(obs_s, sim_s, window, label):
    from ki_tools_common.metrics import all_metrics
    a, b = pd.Timestamp(window[0]), pd.Timestamp(window[1])
    o = obs_s[(obs_s.index >= a) & (obs_s.index <= b)]
    s = sim_s[(sim_s.index >= a) & (sim_s.index <= b)]
    j = pd.concat([o.rename("obs"), s.rename("sim")], axis=1).dropna()
    if len(j) < 2:
        raise Fail(f"no paired obs/sim in {label} {window}")
    m = all_metrics(j["obs"], j["sim"], dates=j.index, label=label,
                    meta={"unit": OBS_UNIT, "obs_source": str(OBS_CSV)})
    out = {"nse": float(m["NSE"]), "kge": float(m["KGE"]), "pbias": float(m["PBIAS"]),
           "rmse": float(m["RMSE"]), "r": float(m["r"]), "n_paired": int(len(j))}
    for k, v in out.items():
        if isinstance(v, float) and not math.isfinite(v):
            raise Fail(f"{label}: metric {k} not finite ({v})")
    return out


def sim_daily_swe(df):
    # pillow 1570 m sits between SWE(2)=Forest(1546) and SWE(1)=Alpine(1923)
    w = (SWE_PILLOW_ELEV - HRU_ELEV[1]) / (HRU_ELEV[0] - HRU_ELEV[1])   # 0=Forest .. 1=Alpine
    sim = (1.0 - w) * df["SWE(2)"] + w * df["SWE(1)"]
    return sim.resample("D").mean()


def load_swe_obs():
    if not SWE_OBS_CSV.is_file():
        raise Fail(f"SWE obs file missing: {SWE_OBS_CSV}")
    d = pd.read_csv(SWE_OBS_CSV)
    if list(d.columns) != ["date", "swe_mm"]:
        raise Fail(f"SWE obs columns {list(d.columns)} != ['date','swe_mm']")
    idx = pd.to_datetime(d["date"], errors="coerce")
    if int(idx.isna().sum()):
        raise Fail("unparseable dates in SWE obs")
    s = pd.Series(pd.to_numeric(d["swe_mm"], errors="coerce").to_numpy(float),
                  index=pd.DatetimeIndex(idx)).sort_index().dropna()
    return s


def score_swe(obs_s, sim_s, window, label):
    from ki_tools_common.metrics import all_metrics
    a, b = pd.Timestamp(window[0]), pd.Timestamp(window[1])
    o = obs_s[(obs_s.index >= a) & (obs_s.index <= b)]
    s = sim_s[(sim_s.index >= a) & (sim_s.index <= b)]
    j = pd.concat([o.rename("obs"), s.rename("sim")], axis=1).dropna()
    if len(j) < 2:
        raise Fail(f"no paired SWE obs/sim in {label} {window}")
    m = all_metrics(j["obs"], j["sim"], dates=j.index, label=f"SWE_{label}",
                    meta={"unit": "mm", "obs_source": str(SWE_OBS_CSV)})
    out = {"nse": float(m["NSE"]), "r": float(m["r"]), "pbias": float(m["PBIAS"]),
           "kge": float(m["KGE"]), "rmse": float(m["RMSE"]), "n_paired": int(len(j))}
    for k, v in out.items():
        if isinstance(v, float) and not math.isfinite(v):
            raise Fail(f"SWE {label}: metric {k} not finite ({v})")
    return out


def main():
    ap = argparse.ArgumentParser(description="CRHM MV runner (Blue River 08LB038)")
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    wd = Path(args.workdir).resolve()
    wd.mkdir(parents=True, exist_ok=True)
    out_path = Path(args.out).resolve()
    if out_path.exists():
        out_path.unlink()

    os.environ["KDT_SERIES_DUMP_DIR"] = str(wd / "_series")
    os.chdir(wd)

    for p in (TEMPLATE_PRJ, OBS_FORC, OBS_CSV, CRHM_EXE):
        if not Path(p).exists():
            raise Fail(f"staged case input missing: {p}")
    if sha256_file(TEMPLATE_PRJ) != TEMPLATE_SHA256:
        raise Fail("template deck sha256 mismatch")
    if sha256_file(OBS_FORC) != FORCING_SHA256:
        raise Fail("forcing sha256 mismatch")
    template = TEMPLATE_PRJ.read_text()
    assert_template_identity(template)

    vec, injected = load_requested()

    prj = wd / "basin.prj"
    prj.write_text(inject(template, vec))
    applied = read_back(prj, vec)

    out_txt = wd / "output.txt"
    tool_log = run_tool(TOOLS / "s5_execution" / "run_crhm.py",
                        ["--crhm_exe", CRHM_EXE, "--prj_path", prj,
                         "--output_path", out_txt,
                         "--obs_dir", str((STAGE / "crhm").resolve()) + "/"],
                        label="run_crhm")
    run_tool(TOOLS / "s5_execution" / "parse_crhm_output.py",
             ["--output_path", out_txt, "--output_format", "csv",
              "--output_dir", wd / "parsed"], label="parse_crhm_output")
    csv = wd / "parsed" / "crhm_results.csv"
    if not csv.is_file():
        raise Fail(f"parse_crhm_output produced no {csv}")
    df = pd.read_csv(csv, parse_dates=["datetime"]).set_index("datetime")

    health = check_run_health(tool_log, out_txt, df)

    obs_s, obs_identity = load_obs()
    sim = sim_daily_q(df)

    split = (os.environ.get("KDT_CALIB_SPLIT") or "").strip().lower()
    m_cal = score(obs_s, sim, CAL_WINDOW, "cal")
    m_val = score(obs_s, sim, VAL_WINDOW, "val")
    m_full = score(obs_s, sim, FULL_WINDOW, "headline")
    if split == "calibration":
        head, scored_window, scored_split = m_cal, CAL_WINDOW, "calibration"
    elif split == "holdout":
        head, scored_window, scored_split = m_val, VAL_WINDOW, "holdout"
    elif split == "":
        head, scored_window, scored_split = m_full, FULL_WINDOW, "full"
    else:
        raise Fail(f"unrecognised KDT_CALIB_SPLIT={split!r}")

    swe_obs = load_swe_obs()
    sim_swe = sim_daily_swe(df)
    swe_head = score_swe(swe_obs, sim_swe, scored_window, scored_split)

    scored_obs = (f"{obs_identity['network'].upper()}:{obs_identity['station_id']} "
                  f"({obs_identity['station_name']}, "
                  f"lat={obs_identity['lat']} lon={obs_identity['lon']}) "
                  f"[{obs_identity['unit']}] {obs_identity['file']} "
                  f"| split={scored_split} {scored_window[0]}..{scored_window[1]} "
                  f"n={head['n_paired']}")

    metrics = {
        "basinflow_s": {
            "nse": head["nse"], "kge": head["kge"], "pbias": head["pbias"],
            "rmse": head["rmse"], "r": head["r"], "n_paired": head["n_paired"],
        },
        "SWE": {
            "nse": swe_head["nse"], "r": swe_head["r"], "pbias": swe_head["pbias"],
            "kge": swe_head["kge"], "rmse": swe_head["rmse"], "n_paired": swe_head["n_paired"],
        },
        "scored_split": scored_split,
        "scored_period": f"{scored_window[0]}..{scored_window[1]}",
        "discharge_splits": {"nse_cal": m_cal["nse"], "nse_val": m_val["nse"],
                             "nse_full": m_full["nse"], "pbias_full": m_full["pbias"]},
        "run_health": health,
        "__kdt__": {
            "applied_params": applied,
            "case_id": CASE_ID,
            "scored_obs": scored_obs,
            "injection_mode": "runner",
            "params_injected_from_env": injected,
            "target_vars": ["basinflow_s", "SWE"],
            "obs_shape_by_var": {"basinflow_s": "point_time_series",
                                 "SWE": "point_time_series"},
            "swe_obs": (f"CanSWE:BCE-1E02P (MOUNT COOK PILLOW 1570m) "
                        f"{SWE_OBS_CSV} n={swe_head['n_paired']}"),
            "deck_area_km2": DECK_AREA_KM2,
            "prj": str(prj),
        },
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(metrics, ensure_ascii=False, indent=1))
    print(json.dumps({k: v for k, v in metrics.items() if k != "run_health"},
                     ensure_ascii=False)[:2000])
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Fail as exc:
        print(f"CALIB_RUN FAILED: {exc}", file=sys.stderr)
        sys.exit(1)
    except Exception:
        import traceback
        traceback.print_exc()
        sys.exit(2)

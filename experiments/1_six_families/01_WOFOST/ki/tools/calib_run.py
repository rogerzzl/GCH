#!/usr/bin/env python
"""WOFOST-KBS yield(TWSO)+biomass(TAGP) runner — RECONSTRUCTION (2026-08-31) of the recorded
flagship. Runner mode: reads KDT_CALIB_PARAMS (a file path), injects params (scalars direct;
AMAXTB_MULT -> scaled table; FOTB_EXP -> FO'=FO**p with FL/FS renormalised), runs WOFOST WLP
maize at KBS per year, reads final TWSO + TAGP, scores BOTH on NRMSE (+ pbias/nse). Emits
VAR-SCOPED metrics {"TWSO":{...},"TAGP":{...},"__kdt__":{applied_params,...}}. Honors
KDT_CALIB_SPLIT (alternate-year cal/holdout). Partitioning helpers copied verbatim from the
agent-authored runner (validated: FL+FS+FO==1 at every knot)."""
import sys, os, csv, json, math, statistics, tempfile, importlib.util, argparse
LAT, LON = 42.40, -85.40
KBS = "<data_store>/obs/ltar_edi/knb-lter-kbs"
WKI = "<model_server>/models/WOFOST/knowledge_infrastructure"
TOOLS = f"{WKI}/tools"
CROP, VARIETY = "maize", "Grain_maize_201"
SCALARS = {"TSUM1", "TSUM2", "SPAN", "SMFCF", "CVO"}          # direct PCSE set_override
TABLE_MULT = {"AMAXTB_MULT": "AMAXTB"}                        # scale table y-values

def _clean(f): return [l for l in open(f) if l.strip() and not l.startswith('#')]

def yield_obs():   # maize grain yield, T1, kg/ha, mean per year
    o = {}
    for r in csv.DictReader(_clean(f"{KBS}/20_r58/Agronomic+Yields+-+Anual+Crops.csv")):
        if 'Zea mays' in (r.get('Crop') or '') and r.get('Treatment') == 'T1':
            try: o.setdefault(int(r['Year']), []).append(float(r['crop_only_yield_kg_ha']))
            except Exception: pass
    return {y: statistics.mean(v) for y, v in o.items() if v}

def biomass_obs():  # maize WHOLE above-ground biomass, T1, g/m2 * 10 -> kg/ha, mean per year
    o = {}
    for r in csv.DictReader(_clean(f"{KBS}/19_r85/Annual+Crops+and+Alfalfa+Biomass")):
        if 'Zea mays' in (r.get('Species') or '') and r.get('Treatment') == 'T1' and r.get('Fraction') == 'WHOLE':
            try: o.setdefault(int(r['Year']), []).append(float(r['Biomass']) * 10.0)
            except Exception: pass
    return {y: statistics.mean(v) for y, v in o.items() if v}

# ---- partitioning injection (verbatim from agent_authored runner) ----
def _afgen(t, x):
    xs, ys = t[0::2], t[1::2]
    if x <= xs[0]: return ys[0]
    if x >= xs[-1]: return ys[-1]
    for i in range(1, len(xs)):
        if x <= xs[i]:
            f = (x - xs[i-1]) / (xs[i] - xs[i-1]); return ys[i-1] + f*(ys[i]-ys[i-1])
    return ys[-1]
def _scaled_table(t, m): return [(v*m if i % 2 else v) for i, v in enumerate(t)]
def _partition_tables(fotb, fltb, fstb, p):
    knots = sorted(set(fotb[0::2]) | set(fltb[0::2]) | set(fstb[0::2]))
    fo_n, fl_n, fs_n = [], [], []
    for u in knots:
        fo, fl, fs = _afgen(fotb, u), _afgen(fltb, u), _afgen(fstb, u)
        fo2 = fo**p if fo > 0.0 else 0.0
        rem, base = 1.0 - fo2, fl + fs
        k = (rem/base) if base > 1e-12 else 0.0
        fo_n += [u, fo2]; fl_n += [u, fl*k]; fs_n += [u, fs*k]
    return fo_n, fl_n, fs_n

def build_overrides(params):
    """Build the PCSE override dict for this candidate, MONKEYPATCH pcse.base.ParameterProvider so
    the s6 tool's provider actually applies them (s6 does `from pcse.base import ParameterProvider`
    INSIDE process(), so patching the class here reaches the scored run — the s6 tool itself has no
    override hook, which is why the old `s6.PARAM_OVERRIDES` was silently ignored). Returns the
    applied-params echo for the runner-mode gate."""
    import pcse.base
    from pcse.input import YAMLCropDataProvider
    cd = YAMLCropDataProvider(); cd.set_active_crop(CROP, VARIETY)
    ov, applied = {}, {}
    for n in SCALARS:
        if n in params: ov[n] = float(params[n]); applied[n] = float(params[n])
    for n, pname in TABLE_MULT.items():
        if n in params:
            ov[pname] = _scaled_table(list(cd[pname]), float(params[n])); applied[n] = float(params[n])
    if "FOTB_EXP" in params:
        p = float(params["FOTB_EXP"])
        fo, fl, fs = _partition_tables(list(cd["FOTB"]), list(cd["FLTB"]), list(cd["FSTB"]), p)
        ov["FOTB"], ov["FLTB"], ov["FSTB"] = fo, fl, fs; applied["FOTB_EXP"] = p
    _Base = getattr(pcse.base.ParameterProvider, "_kdt_base", pcse.base.ParameterProvider)
    class _CalibPP(_Base):
        _kdt_base = _Base
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            for _n, _v in ov.items():
                self.set_override(_n, _v, check=True)
    pcse.base.ParameterProvider = _CalibPP
    return ov, applied

def nrmse(sim, obs):
    if len(sim) < 2: return float('nan')
    mo = statistics.mean(obs)
    return 100.0 * (sum((s-o)**2 for s, o in zip(sim, obs))/len(sim))**0.5 / mo if mo else float('nan')
def pbias(sim, obs): return 100*(sum(sim)-sum(obs))/sum(obs) if sum(obs) else float('nan')
def nse(sim, obs):
    if len(sim) < 2: return float('nan')
    mo = statistics.mean(obs); den = sum((o-mo)**2 for o in obs)
    return 1 - sum((s-o)**2 for s, o in zip(sim, obs))/den if den > 0 else float('nan')

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--workdir"); ap.add_argument("--out"); ap.add_argument("--prepare", action="store_true")
    a = ap.parse_args()
    if a.out and os.path.exists(a.out): os.remove(a.out)
    if a.prepare: print("prepare noop"); return
    params = json.loads(open(os.environ["KDT_CALIB_PARAMS"]).read()) if os.environ.get("KDT_CALIB_PARAMS") else {}
    split = os.environ.get("KDT_CALIB_SPLIT", "calibration")
    yobs, bobs = yield_obs(), biomass_obs()
    sys.path.insert(0, TOOLS); sys.path.insert(0, "<model_server>/models/ki_tools_common")
    def lt(n, *r):
        p = os.path.join(TOOLS, *r); s = importlib.util.spec_from_file_location(n, p); m = importlib.util.module_from_spec(s); s.loader.exec_module(m); return m
    s3 = lt("s3", "s3_weather_prep", "create_csv_weather_file.py"); s2 = lt("s2", "s2_soil_params", "convert_hwsd_to_pcse_soil.py")
    s4 = lt("s4", "s4_agromanagement", "generate_agromanagement_yaml.py"); s6 = lt("s6", "s6_execution", "run_wofost_simulation.py")
    cr = lt("cr", "calib_run.py")
    yrs = [y for y in sorted(set(yobs) & set(bobs))]   # all overlapping maize years (1991-2017), alternating split
    cal = [y for i, y in enumerate(yrs) if i % 2 == 0]; hol = [y for i, y in enumerate(yrs) if i % 2 == 1]
    use = cal if split == "calibration" else hol
    cr.YEAR_START, cr.YEAR_END = min(yrs), max(yrs)
    wd = a.workdir or tempfile.mkdtemp()
    wx, soil = cr.ensure_cell_inputs(wd, LAT, LON, s2, s3)
    overrides, applied = build_overrides(params)
    ty_s, ty_o, tb_s, tb_o = [], [], [], []
    for y in use:
        ag = os.path.join(wd, f"a{y}.yaml"); s4.CROP_NAME = "maize"; s4.VARIETY_NAME = VARIETY
        s4.CAMPAIGN_START = f"{y}-04-01"; s4.CROP_START_DATE = f"{y}-05-01"; s4.CROP_START_TYPE = "sowing"
        s4.CROP_END_TYPE = "maturity"; s4.MAX_DURATION = 200; s4.OUTPUT_FILE = ag; s4.process()
        out = os.path.join(wd, f"o{y}.csv")
        s6.SIMULATION_MODE = "WLP_FD"; s6.CROP_NAME = "maize"; s6.VARIETY_NAME = VARIETY
        s6.WEATHER_CSV = wx; s6.AGRO_YAML = ag; s6.OUTPUT_CSV = out; s6.SOIL_PARAMS_JSON = soil
        # params reach the run via the monkeypatched ParameterProvider (build_overrides), not s6.PARAM_OVERRIDES
        try:
            s6.process(); rows = list(csv.DictReader(open(out)))
            # FINAL maturity row (sim ends at maturity), not peak, to match destructive harvest
            valid = [r for r in rows if r.get('TWSO') not in (None, '', 'None') and r.get('TAGP') not in (None, '', 'None')]
            if valid:
                last = valid[-1]
                # grain: WOFOST TWSO is DRY matter; KBS yield is 15% market moisture -> /0.85
                tw = float(last['TWSO']) / 0.85
                tg = float(last['TAGP'])          # biomass: dry-matter vs dry-matter harvest, no correction
                if tw > 0 and tg > 0:
                    ty_s.append(tw); ty_o.append(yobs[y]); tb_s.append(tg); tb_o.append(bobs[y])
        except Exception:
            pass
    if len(ty_s) < 2:
        return   # no metrics file -> +inf
    metrics = {
        "TWSO": {"nrmse": nrmse(ty_s, ty_o), "pbias": pbias(ty_s, ty_o), "nse": nse(ty_s, ty_o)},
        "TAGP": {"nrmse": nrmse(tb_s, tb_o), "pbias": pbias(tb_s, tb_o), "nse": nse(tb_s, tb_o)},
        "__kdt__": {"applied_params": applied, "n_years": len(ty_s), "split": split},
    }
    with open(a.out, "w") as fh:
        json.dump(metrics, fh)

if __name__ == "__main__":
    main()

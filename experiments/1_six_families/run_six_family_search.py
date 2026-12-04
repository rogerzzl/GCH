import os, sys, json
os.environ["KDT_VALIDATION_CONVENTION"]="1"
os.environ["KDT_CALIB_FRONT_SELECT"]="1"
sys.path.insert(0,"<toolkit>")
sys.path.insert(0,"<toolkit>/auto_dissect_multi_agent")
from calibration_kit import calib
import validation_convention as vc

CASES={
 "HBV":{"dir":"hbv_mv","obs":{"Q":"point_time_series","SWE":"point_time_series"},"primary":"Q","protect":["Q:temporal_pattern_match","Q:magnitude_accuracy"]},
 "SUMMA":{"dir":"summa_mv","obs":{"scalarTotalRunoff":"point_time_series","scalarSWE":"point_time_series"},"primary":"scalarTotalRunoff"},
 "VIC":{"dir":"vic_mv2","obs":{"OUT_DISCHARGE":"point_time_series","OUT_EVAP":"point_time_series"},"primary":"OUT_DISCHARGE","protect":["OUT_DISCHARGE:temporal_pattern_match","OUT_DISCHARGE:magnitude_accuracy"]},
 "MODFLOW6":{"dir":"modflow_sagehen","obs":{"streamflow":"flow_duration_curve","baseflow":"flow_duration_curve"},"primary":"streamflow","case_id":"USGS:10343500"},
  "WOFOST":{"dir":"wofost_recon","obs":{"TWSO":"point_snapshot","TAGP":"point_snapshot"},"primary":"TWSO"},
 "CRHM":{"dir":"crhm_mv2","obs":{"basinflow_s":"point_time_series","SWE":"point_time_series"},"primary":"basinflow_s","protect":["basinflow_s:temporal_pattern_match","basinflow_s:magnitude_accuracy"]},
}
B="<study_workspace>"
name=sys.argv[1]; c=CASES[name]
KI=f"{B}/{c['dir']}/ki"; WD=f"{B}/{c['dir']}/rerun_conv_work"; os.makedirs(WD,exist_ok=True)
# BUDGET = the agent's OWN declared max_evaluations (the study drivers wrongly overrode this small,
# starving NSGA-II to ~1-3 generations). Read it from the contract; fall back to 200.
import yaml as _yaml
_strat=(_yaml.safe_load(open(f"{KI}/calibration.yaml")).get("strategy") or {})
budget=int(_strat.get("max_evaluations") or 200)
# discharge protection (CRHM/HBV): commit a discharge-respecting front member instead of a SWE-heavy knee
if c.get("protect"):
    os.environ["KDT_CALIB_PROTECT"]=",".join(c["protect"])
    print(f">>> {name}: KDT_CALIB_PROTECT={os.environ['KDT_CALIB_PROTECT']}",flush=True)
else:
    os.environ.pop("KDT_CALIB_PROTECT",None)
print(f">>> {name}: budget = agent-declared max_evaluations = {budget}",flush=True)
# build headline_objectives from the corrected convention (only for vars we calibrate)
conv=vc.load(KI); ho={}
for b in (conv or {}).get("validation",[]):
    q=b.get("dag_variable")
    # bind ONLY the block whose obs_shape matches the shape we calibrate this var on
    if q in c["obs"] and str(b.get("obs_shape",""))==str(c["obs"][q]):
        objs=vc.headline_objectives(b)
        if objs: ho.setdefault(q,[]).extend(objs)
print(f">>> {name}: convention headline_objectives = {json.dumps({k:[(o['metric'],o['target']) for o in v] for k,v in ho.items()})}",flush=True)
kw=dict(ki_path=KI, workdir=WD, obs_shape_by_var=c["obs"], budget=budget, seed=0, headline_objectives=ho)
if c.get("case_id"): kw["expected_case_id"]=c["case_id"]
r=calib.calibrate(**kw)
outp=f"{B}/{c['dir']}/rerun_conv_report.json"; json.dump(r,open(outp,"w"),default=str,indent=1)
print(f">>> {name} DONE status={r.get('status')} promotable={r.get('promotable')} -> {outp}",flush=True)
for o in (r.get('holdout') or {}).get('per_objective',[]):
    print("   ",json.dumps({k:o[k] for k in o if k in ('objective','holdout_loss','baseline_holdout_loss','ok','band','beats_baseline')},default=str),flush=True)

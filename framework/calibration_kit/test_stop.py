"""Tests for the stopping layer (stop.py) — run with the canonical python_env.

1. convention_floor reads a REAL KI convention (VIC discharge: good = 0.65, |PBIAS| band).
2. A synthetic 3-parameter problem converges early under DDS with the stop rule; the
   decision is converged_pass with evidence, the backend reports stopped_early.
3. The same problem with an unreachable floor stops as converged_below_floor and names the
   escalation ladder.
4. A tiny cap yields unconverged_at_cap (never a verdict).
"""
from __future__ import annotations
import math
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from calibration_kit.stop import StopRule, convention_floor           # noqa: E402
from calibration_kit.backends.base import Problem                     # noqa: E402
from calibration_kit.backends.spotpy_backend import SpotpyBackend     # noqa: E402

VIC_KI = str(Path(__file__).resolve().parents[2] / "experiments" / "1_six_families" / "04_VIC" / "ki")


def _synthetic(n=3, best_nse=0.9):
    """loss = 1 - NSE; NSE = best_nse - sum((x - 0.3)^2) -> a single smooth optimum."""
    stats = {}
    def evaluate(x):
        nse = best_nse - sum((xi - 0.3) ** 2 for xi in x)
        stats["last"] = nse
        return [1.0 - nse]
    prob = Problem(names=[f"p{i}" for i in range(n)], lower=[0.0] * n, upper=[1.0] * n,
                   objective_names=["loss"], evaluate=evaluate)
    return prob, stats


def _ki_with_convention(tmp, good=0.65, sat=0.5, vgood=0.75):
    d = Path(tmp) / "docs"; d.mkdir(parents=True, exist_ok=True)
    (d / "validation_convention.yaml").write_text(f"""
- obs_shape: point_time_series
  dag_variable: OUT_DISCHARGE
  headline_metrics:
  - metric: nse
    direction: maximize
    bands: {{very_good: {vgood}, good: {good}, satisfactory: {sat}}}
    pass_band: satisfactory
    cites: [moriasi2007, moriasi2015]
  - metric: pbias
    direction: minimize_abs
    bands: {{very_good: 10, good: 15, satisfactory: 25}}
    pass_band: satisfactory
    cites: [moriasi2015]
""")
    return tmp


def test_convention_floor_real_vic():
    f = convention_floor(VIC_KI, "nse", "good", "OUT_DISCHARGE")
    assert f["value"] == 0.65 and f["band"] == "good" and f["cites"], f
    try:
        convention_floor(VIC_KI, "nse", "excellent", "OUT_DISCHARGE")
        raise AssertionError("an unknown band must be refused")
    except LookupError:
        pass
    print("T1 convention floor from the real VIC convention: PASS", f["value"], f["cites"])


def _run(spec, budget, seed=0):
    prob, stats = _synthetic()
    with tempfile.TemporaryDirectory() as tmp:
        ki = _ki_with_convention(tmp)
        rule = StopRule(spec, ki_path=ki, n_params=3, lower=prob.lower, upper=prob.upper,
                        main_stat_of=lambda i: stats.get("last"))
        res = SpotpyBackend("dds").optimize(prob, budget=budget, seed=seed, on_eval=rule.on_eval)
        return res, rule.decision(res.history, at_cap=not res.stopped_early)


def test_converged_pass():
    spec = {"floor": {"source": "ki_validation_convention", "band": "good", "dag_variable": "OUT_DISCHARGE"},
            "main_stat": "nse", "converge": {"patience": 60, "rel_gain": 0.001, "topk_frac": 0.1,
                                             "topk_spread": 0.02, "param_width_max": 0.5, "min_evals": 40, "check_every": 5}}
    res, d = _run(spec, budget=3000)
    assert res.stopped_early, res.notes
    assert d["status"] == "converged_pass", d
    assert d["evidence"]["floor"]["met"] and d["evidence"]["floor"]["floor"] == 0.65, d["evidence"]
    assert d["stopped_at"] < 3000
    print(f"T2 converged_pass at eval {d['stopped_at']} (best NSE {d['evidence']['floor']['value_at_best']}): PASS")


def test_converged_below_floor():
    spec = {"floor": {"source": "explicit", "value": 0.95, "cites": ["synthetic-test"]},
            "main_stat": "nse", "converge": {"patience": 60, "rel_gain": 0.001, "topk_frac": 0.1,
                                             "topk_spread": 0.02, "param_width_max": 0.5, "min_evals": 40, "check_every": 5},
            "escalate": ["morris_screen", "staged_subset", "madr", "declare_unreachable"]}
    res, d = _run(spec, budget=3000)
    assert res.stopped_early and d["status"] == "converged_below_floor", d
    assert d["escalate"][0] == "morris_screen"
    print(f"T3 converged_below_floor at eval {d['stopped_at']} → escalate {d['escalate']}: PASS")


def test_unconverged_at_cap():
    spec = {"main_stat": "nse", "converge": {"patience": 500, "min_evals": 40, "check_every": 5}}
    res, d = _run(spec, budget=60)
    assert not res.stopped_early and d["status"] == "unconverged_at_cap", d
    print("T4 unconverged_at_cap (never a verdict): PASS")


def _synthetic_mo(n=3, best_nse=0.9):
    """Two-objective version: obj1 = 1 - NSE (magnitude), obj2 = the same squared error (a
    correlated second objective). Both minimize toward x=0.3; the main stat is NSE. Used to prove
    the pymoo (NSGA-II) backend honours the stop hook."""
    stats = {}
    def evaluate(x):
        se = sum((xi - 0.3) ** 2 for xi in x)
        nse = best_nse - se
        stats["last"] = nse
        return [1.0 - nse, se]
    prob = Problem(names=[f"p{i}" for i in range(n)], lower=[0.0] * n, upper=[1.0] * n,
                   objective_names=["magnitude", "sqerr"], evaluate=evaluate, is_multi_objective=True)
    return prob, stats


def _run_pymoo(spec, budget, on_eval=True, seed=0):
    from calibration_kit.backends.pymoo_backend import PymooBackend
    prob, stats = _synthetic_mo()
    with tempfile.TemporaryDirectory() as tmp:
        ki = _ki_with_convention(tmp)
        rule = StopRule(spec, ki_path=ki, n_params=3, lower=prob.lower, upper=prob.upper,
                        main_stat_of=lambda i: stats.get("last"))
        hook = rule.on_eval if on_eval else None
        res = PymooBackend("nsga2", pop_size=20).optimize(prob, budget=budget, seed=seed, on_eval=hook)
        return res, rule.decision(res.history, at_cap=not res.stopped_early)


def test_pymoo_honors_stop_rule():
    # THE FIX (2026-08-30): NSGA-II previously ignored on_eval and always ran the full budget, so
    # convention-floor stopping never fired for multi-variable (all MV cases use NSGA-II).
    spec = {"floor": {"source": "ki_validation_convention", "band": "good", "dag_variable": "OUT_DISCHARGE"},
            "main_stat": "nse", "converge": {"patience": 60, "rel_gain": 0.001, "topk_frac": 0.1,
                                             "topk_spread": 0.02, "param_width_max": 0.6, "min_evals": 40, "check_every": 5}}
    res, d = _run_pymoo(spec, budget=4000)
    assert res.stopped_early, f"pymoo did not stop early: {res.notes}"
    assert res.n_evaluations < 4000, f"ran the full budget ({res.n_evaluations}) — hook ignored"
    assert d["status"] in ("converged_pass", "converged_equifinal"), d
    assert res.history and "x" in res.history[0] and "loss" in res.history[0], "history not in shared shape"
    assert res.pareto_x and res.pareto_f, "front must still be produced on early stop"
    print(f"T5 pymoo NSGA-II honours stop hook: stopped_early at {res.n_evaluations} evals, status {d['status']}: PASS")


def test_pymoo_no_hook_runs_to_cap():
    # Regression: with no stop rule, NSGA-II runs the full budget and still returns a shared-shape
    # history + a front (stopped_early False).
    res, _ = _run_pymoo({"main_stat": "nse"}, budget=120, on_eval=False)
    assert not res.stopped_early and res.n_evaluations >= 100, res.notes
    assert res.history and res.pareto_f, "history + front must be present without a stop hook"
    print(f"T6 pymoo no-hook runs to cap ({res.n_evaluations} evals), front intact: PASS")


def test_pymoo_failed_eval_not_finite():
    # an empty/failed evaluate() must NOT read as a finite solution. A row that
    # returns [] must get history loss=inf (excluded by stop.py's finite mask) and must not enter the
    # front. Half the box fails here; the front must contain only the succeeding points.
    from calibration_kit.backends.pymoo_backend import PymooBackend
    import math as _m
    def evaluate(x):
        if x[0] > 0.6:            # a "failed" region -> contract-valid empty result
            return []
        se = sum((xi - 0.3) ** 2 for xi in x)
        return [1.0 - (0.9 - se), se]
    prob = Problem(names=["p0", "p1"], lower=[0.0, 0.0], upper=[1.0, 1.0],
                   objective_names=["magnitude", "sqerr"], evaluate=evaluate, is_multi_objective=True)
    res = PymooBackend("nsga2", pop_size=20).optimize(prob, budget=120, seed=0)
    inf_rows = [h for h in res.history if not _m.isfinite(h["loss"])]
    assert inf_rows, "failed evals must appear as inf-loss history rows"
    # every returned front point must be from the succeeding region (x0 <= 0.6) and finite
    assert res.pareto_x and all(x[0] <= 0.6 + 1e-9 for x in res.pareto_x), res.pareto_x
    assert all(_m.isfinite(v) for row in res.pareto_f for v in row), "front carries a penalized point"
    print(f"T7 pymoo failed-eval guard: {len(inf_rows)} inf rows, front all-finite & in-region: PASS")


if __name__ == "__main__":
    test_convention_floor_real_vic(); test_converged_pass(); test_converged_below_floor(); test_unconverged_at_cap()
    test_pymoo_honors_stop_rule(); test_pymoo_no_hook_runs_to_cap(); test_pymoo_failed_eval_not_finite()
    print("ALL STOP-LAYER TESTS PASS")

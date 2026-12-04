#!/usr/bin/env python3
"""Test A v2 — AO arm: spotpy DDS started from the shared initial design (closes A2 for AO).

Why this file exists instead of calling calibration_kit's SpotpyBackend: that file is hash-pinned in
freeze/FREEZE_MANIFEST.sha256 and its optimize() cannot pass `x_initial` to spotpy. This driver mirrors
its DDS wiring line by line (spotpy_backend.py:51-89: Uniform params in the search box, DDS hard-codes
maximize so objectivefunction returns -loss, non-finite loss stored as 1e30, best tracked from our own
history) and adds the one thing v2 needs: the shared design.

How the shared design enters DDS (verified in the installed spotpy 1.6.7 dds.py:241-323):
  * `sample(repetitions, x_initial=<one vector>)` accepts exactly ONE user start point; it evaluates it
    once (initial_iterations = 1, dds.py:297,414-424) and then runs `repetitions - 1` DDS steps from it.
  * It cannot accept a SET of points. But DDS is memoryless beyond its incumbent: with its own random
    init it evaluates max(5, 0.005*reps) points and keeps only the best (dds.py:290-291, 370-412).
    So handing it the best of our 5 shared design points as x_initial is EXACTLY DDS's native
    behaviour with those 5 points as its init phase.
  * The x_initial re-evaluation is served by an EXACT, ONE-SHOT bypass armed right before sample()
    (objective.py arm_once; bitwise equality; disarmed after one hit) so it does not spend a runner call:
    runner calls = N_DESIGN + (budget - N_DESIGN) = budget. If the bypass did not fire exactly once the
    attempt crashes (accounting would be off). No rounded/global memo exists.
"""
from __future__ import annotations
import math
from pathlib import Path

from contract_domain import Domain
from objective import Evaluator, BudgetExhausted, best_record


def run_ao(domain: Domain, ev: Evaluator, design_records: list[dict], budget: int, seed: int, log=print) -> dict:
    import numpy as np
    import spotpy
    from campaign_manifest import _SPOTPY
    if Path(spotpy.__file__).resolve().parent != _SPOTPY.resolve():      # the hashed spotpy must be the imported one
        raise RuntimeError(f"imported spotpy {spotpy.__file__} is not the hashed copy under {_SPOTPY}")

    n_design = len(design_records)
    assert ev.n_evals == n_design, "design must be evaluated before DDS starts"
    b0 = best_record(design_records)
    # if EVERY design point failed, DDS still runs the remaining budget from a deterministic point
    # (design point 0 = the runner default); the memoized x_initial returns +inf and DDS proceeds. The replicate
    # is never short of budget.
    all_design_failed = b0 is None
    start = b0 if b0 is not None else design_records[0]
    x_initial = [float(v) for v in start["z"]]
    names, lo, hi = domain.names, domain.zlower, domain.zupper
    dds_reps = (budget - n_design) + 1              # +1 = the memoized x_initial re-evaluation
    if dds_reps < 2:
        raise ValueError("budget too small for DDS after the design")

    np.random.seed(seed)                             # spotpy DDS draws from the global np.random (dds.py:217)

    class _Setup:
        def parameters(self):
            # spotpy 1.6.7 parameter.py:207-213: without explicit minbound/maxbound, a Uniform's bounds
            # become 3-significant-digit roundings of a 100k random sample's min/max — NOT the declared
            # box (installed behaviour: Dsmax log10 hi 1.4771 -> 1.477 -> 29.99 mm/d; depth2 hi 0.17609 -> 0.1761
            # -> 1.50003 m, OUTSIDE the contract box — DESIGN §4.15). The frozen spotpy_backend.py
            # omits them (its native boxes were round numbers, so it was exact there). v2 pins them.
            return spotpy.parameter.generate([spotpy.parameter.Uniform(n, float(a), float(b),
                                                                       minbound=float(a), maxbound=float(b))
                                              for n, a, b in zip(names, lo, hi)])

        def simulation(self, vector):
            z = [float(v) for v in vector]
            loss = ev.evaluate(z, proposer="dds")            # BudgetExhausted propagates and ends sample()
            return [loss if math.isfinite(loss) else 1e30]

        def evaluation(self):
            return [0.0]

        def objectivefunction(self, simulation, evaluation):
            s = simulation[0] if simulation else 1e30
            return -s                                          # DDS hard-codes maximize -> maximize(-loss)

    sampler = spotpy.algorithms.dds(_Setup(), dbname="calib", dbformat="ram", save_sim=False)
    stopped = ""
    ev.arm_once(x_initial, start["eval"])            # exact one-shot bypass for DDS's x_initial callback (dds.py:414-424)
    try:
        sampler.sample(int(dds_reps), x_initial=x_initial)
    except BudgetExhausted as e:
        stopped = f"evaluator cap: {e}"
    if ev.memo_hits != 1:
        raise RuntimeError(f"DDS x_initial bypass fired {ev.memo_hits} times, expected exactly 1 — accounting invalid")
    if ev.n_evals != budget:
        raise RuntimeError(f"AO finished with {ev.n_evals} != budget {budget} evaluations")
    log(f"[ao] DDS done: evals={ev.n_evals} memo_hits={ev.memo_hits} {stopped}")
    return {"backend": "spotpy:dds", "spotpy_version": spotpy.__version__, "x_initial_z": x_initial,
            "x_initial_eval": start["eval_id"], "x_initial_was_finite": not all_design_failed,
            "all_design_points_failed": all_design_failed, "dds_repetitions_arg": dds_reps, "memo_hits": ev.memo_hits,
            "np_seed": seed, "terminal": "DONE", "status": "budget_cap", "notes": stopped or "budget cap"}

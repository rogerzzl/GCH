#!/usr/bin/env python3
"""Test A v2 — ONE shared initial design per replicate (closes audit finding A2).

design(seed) = [ runner TRUE default vector ] + 4 Latin-hypercube points in the SEARCH (transformed)
space, drawn with numpy RandomState(seed). Both arms evaluate exactly these N_DESIGN points first,
in this order, and they count inside the 150 budget.

The default comes from calib_run.py DEFAULTS through contract_domain (never hand-coded).
"""
from __future__ import annotations
import hashlib
import json

import numpy as np

from contract_domain import Domain

N_DESIGN = 5
N_LHS = N_DESIGN - 1


def lhs_points(domain: Domain, n: int, seed: int) -> list[list[float]]:
    """Latin hypercube in the transformed box: one stratum per point per dim, shuffled per dim."""
    rng = np.random.RandomState(seed)
    d = len(domain.params)
    cut = np.linspace(0.0, 1.0, n + 1)
    u = rng.rand(n, d)
    pts = np.empty((n, d))
    for j in range(d):
        strata = cut[:-1] + u[:, j] * (cut[1:] - cut[:-1])       # one sample in each stratum
        pts[:, j] = rng.permutation(strata)                        # pair strata randomly across dims
    lo, hi = np.asarray(domain.zlower), np.asarray(domain.zupper)
    z = lo + pts * (hi - lo)
    return [[float(v) for v in row] for row in z]


def make_design(domain: Domain, seed: int) -> dict:
    """Returns the design record: points in search space + native, with provenance."""
    z0 = domain.default_z()
    pts = [z0] + lhs_points(domain, N_LHS, seed)
    assert len(pts) == N_DESIGN
    for z in pts:                                                   # every point legal in the box
        for p, v in zip(domain.params, z):
            assert p.zlo <= v <= p.zhi, (p.name, v)
    rec = {
        "seed": seed, "n_design": N_DESIGN, "method": "runner_default + LHS(4) in transformed space",
        "rng": f"numpy.random.RandomState({seed})",
        "names": domain.names,
        "points_z": pts,
        # point 0 keeps the runner's EXACT default values (10**log10(0.3) != 0.3 in floating point);
        # the evaluator hands these native values to the runner (objective.py evaluate(native=...)).
        "points_native": [domain.default_native()] + [domain.to_native(z) for z in pts[1:]],
        "labels": ["runner_default"] + [f"lhs{i + 1}" for i in range(N_LHS)],
        "contract_sha256": domain.contract_sha256, "runner_sha256": domain.runner_sha256,
    }
    rec["design_sha256"] = hashlib.sha256(json.dumps(rec["points_z"]).encode()).hexdigest()
    return rec


if __name__ == "__main__":
    import sys
    from contract_domain import load_domain
    d = load_domain()
    print(json.dumps(make_design(d, int(sys.argv[1]) if len(sys.argv) > 1 else 1), indent=1))

"""pymoo backend — true MULTI-OBJECTIVE (NSGA-II / NSGA-III / MOEA/D).

Use when the dag yields >=2 genuinely-conflicting objectives (e.g. crop yield
magnitude vs phenology timing). Returns the Pareto front; best_x is a knee/min-sum
representative for callers that want a single point.

Non-finite losses (failed/infeasible evals) are clamped to a large finite penalty —
pymoo's selection mishandles inf/NaN, so we map them to a big number that the search
strongly avoids without breaking the dominance sort.
"""
from __future__ import annotations
from .base import Backend, Problem, CalibResult, EarlyStop

_PENALTY = 1e12        # finite stand-in for inf/NaN losses (pymoo-safe)


class PymooBackend(Backend):
    name = "pymoo"

    def __init__(self, algorithm: str = "nsga2", pop_size: int = 40):
        self.algorithm = algorithm          # nsga2 | nsga3 | moead
        self.pop_size = pop_size

    @staticmethod
    def available() -> bool:
        import importlib.util as u
        return u.find_spec("pymoo") is not None

    def optimize(self, problem: Problem, budget: int, seed: int = 0, **kw) -> CalibResult:
        import numpy as np
        from pymoo.core.problem import Problem as PymooProblem
        from pymoo.optimize import minimize

        n_var = len(problem.names)
        n_obj = len(problem.objective_names)
        xl = np.asarray(problem.lower, float)
        xu = np.asarray(problem.upper, float)
        # per-eval history in the shared shape the stop rule reads ({"x", "loss"}); pymoo is
        # multi-objective so "loss" is a SCALAR aggregate (sum of the finite loss vector) used only
        # for the plateau/top-set signal — the main-stat convergence + floor come from stop.py's
        # main_stat_of hook. A penalized/failed row gets loss=inf so stop.py's finite mask
        # (loss < 1e29) excludes it (a _PENALTY=1e12 sum would otherwise read as "finite").
        history: list[dict] = []
        on_eval = kw.get("on_eval")       # stop.py hook; None = the budget cap is the only stop
        stopped_early = False
        # remember which evaluated x were FULLY FINITE — penalized
        # points must NOT be selectable as a "best"/Pareto solution.
        finite_pts = []   # list of (x_tuple, losses) with all-finite losses

        def _clamp(v):
            v = float(v)
            return v if np.isfinite(v) else _PENALTY

        class _P(PymooProblem):
            def __init__(s):
                super().__init__(n_var=n_var, n_obj=n_obj, xl=xl, xu=xu)

            def _evaluate(s, X, out, *a, **k):
                F = []
                for row in np.atleast_2d(X):
                    xr = [float(z) for z in row]
                    losses = problem.evaluate(xr)
                    # Finiteness is judged on the RAW evaluator result: an
                    # empty / wrong-length / non-finite result is a FAILED eval — it must NEVER become a
                    # selectable solution or a finite history loss. (A `[_PENALTY]*n_obj` fill would read
                    # as finite because _PENALTY is finite, re-introducing the pollution this guards.)
                    all_finite = (bool(losses) and len(losses) == n_obj
                                  and all(np.isfinite(z) for z in losses))
                    if all_finite:
                        fl = [float(z) for z in losses]
                        finite_pts.append((xr, fl))
                        history.append({"x": xr, "loss": float(sum(fl))})
                    else:
                        history.append({"x": xr, "loss": float("inf")})   # failed -> excluded by stop.py
                    # per-eval stop hook (mirrors spotpy): the stop rule reads history (+ its own
                    # main_stat_of, which sees the evaluator's just-set metrics) and may end early.
                    # EarlyStop unwinds pymoo's minimize(); finite_pts already holds the front so far.
                    if on_eval is not None and on_eval(history):
                        raise EarlyStop()
                    # pymoo needs a FINITE objective row for its dominance sort -> clamp separately.
                    row_losses = losses if (losses and len(losses) == n_obj) else [_PENALTY] * n_obj
                    F.append([_clamp(z) for z in row_losses])
                out["F"] = np.asarray(F, float)

        algo = self._make_algorithm(n_obj)
        try:
            res = minimize(_P(), algo, ("n_eval", int(budget)), seed=seed, verbose=False)
        except EarlyStop:
            stopped_early = True          # the stop rule decided; finite_pts holds every finite eval so far
            res = None

        if not finite_pts:
            # every evaluation was infeasible/failed -> NOT a calibration (so
            # calib.py routes to the failure/restore path, not a bogus "completed").
            return CalibResult(best_x=[], best_loss=[float("inf")] * n_obj,
                               backend=f"pymoo:{self.algorithm}", n_evaluations=len(history),
                               history=history, stopped_early=stopped_early,
                               notes="no fully-finite evaluation (all penalized)")
        _rebuilt = False
        if res is None or res.X is None:
            # early-stopped (res is None) or pymoo returned no front -> build it from every finite eval.
            # This set is NOT Pareto-filtered (may contain dominated points); front-select gates every
            # member on holdout anyway, and the min-normalized-sum knee below is still non-dominated.
            _rebuilt = True
            X = np.asarray([p[0] for p in finite_pts], float)
            F = np.asarray([p[1] for p in finite_pts], float)
        else:
            # keep only returned-front points that were actually finite (drop penalized)
            Xr = np.atleast_2d(res.X); Fr = np.atleast_2d(res.F)
            keep = [i for i in range(len(Fr)) if np.all(np.isfinite(Fr[i]))
                    and Fr[i].max() < _PENALTY / 2]
            if keep:
                X = Xr[keep]; F = Fr[keep]
            else:
                _rebuilt = True     # returned front was all-penalized -> rebuild from finite evals
                X = np.asarray([p[0] for p in finite_pts], float)
                F = np.asarray([p[1] for p in finite_pts], float)
        # single representative = min normalized-sum across the front (a simple knee proxy)
        Fn = (F - F.min(0)) / (np.ptp(F, axis=0) + 1e-12)
        best_i = int(Fn.sum(1).argmin())
        return CalibResult(
            best_x=X[best_i].tolist(), best_loss=F[best_i].tolist(),
            pareto_x=X.tolist(), pareto_f=F.tolist(), n_evaluations=len(history),
            history=history, stopped_early=stopped_early,
            backend=f"pymoo:{self.algorithm}",
            notes=(f"{'finite candidate set' if _rebuilt else 'Pareto front'} of {len(X)} "
                   f"solution(s); best = min-normalized-sum knee"
                   + ("; stopped early by the stop rule" if stopped_early else "")))

    def _make_algorithm(self, n_obj: int):
        if self.algorithm == "nsga2":
            from pymoo.algorithms.moo.nsga2 import NSGA2
            return NSGA2(pop_size=self.pop_size)
        from pymoo.util.ref_dirs import get_reference_directions
        # das-dennis partitions tuned so the reference set ~ pop_size
        n_part = max(1, 12 if n_obj <= 2 else 6)
        ref = get_reference_directions("das-dennis", n_obj, n_partitions=n_part)
        if self.algorithm == "nsga3":
            from pymoo.algorithms.moo.nsga3 import NSGA3
            return NSGA3(ref_dirs=ref, pop_size=self.pop_size)
        if self.algorithm == "moead":
            from pymoo.algorithms.moo.moead import MOEAD
            return MOEAD(ref_dirs=ref, n_neighbors=min(15, len(ref)))
        raise ValueError(f"unknown pymoo algorithm {self.algorithm!r}")

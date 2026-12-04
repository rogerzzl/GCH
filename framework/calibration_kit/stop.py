"""Stopping layer — the kit's "am I done searching?" question (System 1 W4 round 2, 2026-08-30).

Until now the only stop was the evaluation budget: DDS ran exactly `max_evaluations` times for
every structure, which under-searches high-dimensional models and over-spends on converged
ones. This module makes the stop a DECISION with evidence, declared in the contract:

    strategy:
      max_evaluations: 480                  # a CAP (safety), not the stop rule
      stop:
        floor: {source: ki_validation_convention, band: good, dag_variable: OUT_DISCHARGE}
        main_stat: nse                      # the convention's headline metric
        converge: {patience: 100, rel_gain: 0.005, topk_frac: 0.10, topk_spread: 0.02,
                   param_width_max: 0.5, min_evals: 60, check_every: 10}
        escalate: [morris_screen, staged_subset, madr, declare_unreachable]   # documented ladder

Floor  = the KI's OWN validation convention (docs/validation_convention.yaml, cited bands —
         Moriasi 2007/2015 for discharge), never a number invented here. The rule can only be
         asked for a band the convention names; "good" for discharge NSE = 0.65 etc.
Ceiling = optional `ceiling` (e.g. the per-event oracle mean) — reported as the gap, not a test.

Convergence of the MAIN STAT (user rule 2026-08-30): the search is done when, on the TRAIN
side, (1) best-so-far has stopped moving over `patience` evaluations, (2) the top set agrees
(top `topk_frac` of finite candidates within `topk_spread` of the best, in loss units), and
(3) the top set's parameters are stable (max normalized spread <= `param_width_max`; otherwise
the score converged but the parameters did not — equifinality, reported as such).

Decisions:  continue | converged_pass | converged_below_floor | unconverged_at_cap
The backend calls `on_eval(history)` after every evaluation and stops when it returns True;
`decision()` gives the status + evidence for the receipt. The sealed holdout is never read here.
"""
from __future__ import annotations
import json
import math
from pathlib import Path


def convention_floor(ki_path: str, main_stat: str, band: str = "satisfactory",
                     dag_variable: str | None = None) -> dict:
    """Read the floor for `main_stat` from the KI's docs/validation_convention.yaml.
    Returns {"value", "band", "cites", "pbias_max", "entry"}; raises if the convention does
    not name that band — the rule refuses to make one up."""
    import yaml
    p = Path(ki_path) / "docs" / "validation_convention.yaml"
    if not p.exists():
        raise FileNotFoundError(f"no validation convention at {p} — cannot set a floor")
    conv = yaml.safe_load(p.read_text())
    # schema_version 1 (VALIDATION_CONVENTION_SCHEMA.md): top-level `validation:` is the list of
    # per-obs-shape entries, each with headline_metrics[] and dag_variable
    entries = conv if isinstance(conv, list) else (conv.get("validation") or conv.get("conventions")
                                                     or conv.get("entries") or [])
    chosen = None
    for e in entries:
        if not isinstance(e, dict):
            continue
        if dag_variable and str(e.get("dag_variable", "")).lower() != dag_variable.lower():
            continue
        heads = e.get("headline_metrics") or []
        if any(str(h.get("metric", "")).lower() == main_stat.lower() for h in heads):
            chosen = e
            break
    if chosen is None:
        raise LookupError(f"convention at {p} has no headline {main_stat!r}"
                          f"{' for ' + dag_variable if dag_variable else ''}")
    head = next(h for h in chosen["headline_metrics"] if str(h.get("metric", "")).lower() == main_stat.lower())
    bands = head.get("bands") or {}
    if band not in bands:
        raise LookupError(f"convention names bands {sorted(bands)} for {main_stat}; {band!r} is not one of them")
    pb = next((h for h in chosen["headline_metrics"] if str(h.get("metric", "")).lower() == "pbias"), None)
    pb_max = None
    if pb and (pb.get("bands") or {}):
        pb_bands = pb["bands"]
        pb_max = pb_bands.get(band, pb_bands.get(pb.get("pass_band", "satisfactory")))
    return {"value": float(bands[band]), "band": band, "direction": head.get("direction", "maximize"),
            "cites": head.get("cites", []), "pbias_max": (float(pb_max) if pb_max is not None else None),
            "dag_variable": chosen.get("dag_variable"), "source": str(p)}


class StopRule:
    def __init__(self, spec: dict, *, ki_path: str, n_params: int, lower=None, upper=None,
                 main_stat_of=None, ceiling: float | None = None, names: list | None = None):
        """spec = contract['strategy']['stop']. `main_stat_of(i)` returns the main stat of
        evaluation i (e.g. NSE from the evaluator's last metrics) or None."""
        self.spec = spec or {}
        self.main_stat = str(self.spec.get("main_stat", "nse")).lower()
        fl = self.spec.get("floor") or {}
        self.floor = None
        if fl:
            src = fl.get("source", "ki_validation_convention")
            if src == "ki_validation_convention":
                self.floor = convention_floor(ki_path, self.main_stat, fl.get("band", "satisfactory"),
                                              fl.get("dag_variable"))
            elif src == "explicit":                                   # allowed only if it CITES
                if not fl.get("cites"):
                    raise ValueError("an explicit floor must carry `cites`")
                self.floor = {"value": float(fl["value"]), "band": "explicit", "cites": fl["cites"],
                              "pbias_max": fl.get("pbias_max"), "source": "contract"}
        c = self.spec.get("converge") or {}
        self.patience = int(c.get("patience", 100)); self.rel_gain = float(c.get("rel_gain", 0.005))
        self.topk_frac = float(c.get("topk_frac", 0.10)); self.topk_spread = float(c.get("topk_spread", 0.02))
        self.param_width_max = float(c.get("param_width_max", 0.5))
        self.min_evals = int(c.get("min_evals", max(60, 3 * n_params))); self.check_every = int(c.get("check_every", 10))
        self.n_params = n_params; self.lower = lower; self.upper = upper; self.names = list(names or [])
        self.main_stat_of = main_stat_of; self.ceiling = ceiling
        self.escalate = list(self.spec.get("escalate") or [])
        self.stats: list = []                # main stat per evaluation (aligned with history)
        self._decision = {"status": "continue"}
        self.stopped_at = None

    # ---- per-evaluation hook -------------------------------------------------
    def on_eval(self, history: list[dict]) -> bool:
        i = len(history) - 1
        s = None
        if self.main_stat_of is not None:
            try:
                s = self.main_stat_of(i)
            except Exception:
                s = None
        self.stats.append(s)
        n = len(history)
        if n < self.min_evals or n % self.check_every:
            return False
        d = self.assess(history)
        self._decision = d
        if d["status"] in ("converged_pass", "converged_below_floor", "converged_equifinal"):
            self.stopped_at = n
            return True
        return False

    # ---- the decision ----------------------------------------------------------
    def assess(self, history: list[dict]) -> dict:
        import numpy as np
        losses = np.array([h["loss"] for h in history], float)
        finite = np.isfinite(losses) & (losses < 1e29)
        n = len(losses)
        ev: dict = {"n_evals": n, "n_finite": int(finite.sum())}
        if finite.sum() < 5:
            return {"status": "continue", "evidence": ev}
        # (1) plateau of best-so-far
        best_so_far = np.minimum.accumulate(np.where(finite, losses, np.inf))
        if n > self.patience:
            then, now = best_so_far[-self.patience - 1], best_so_far[-1]
            gain = (then - now) / max(abs(then), 1e-9) if np.isfinite(then) else float("inf")
        else:
            gain = float("inf")
        ev["plateau"] = {"patience": self.patience, "rel_gain": (None if not math.isfinite(gain) else round(float(gain), 5)),
                         "best_loss": float(best_so_far[-1])}
        plateau = math.isfinite(gain) and gain < self.rel_gain
        # a composite loss can plateau while the MAIN STAT still moves (PBIAS or
        # timing compensating). Require the main stat's own best-so-far to have stopped moving too.
        stats = np.array([s if (s is not None and math.isfinite(s)) else np.nan for s in self.stats[:n]], float)
        if np.isfinite(stats).sum() >= 5:
            best_stat = np.fmax.accumulate(np.where(np.isfinite(stats), stats, -np.inf))   # maximize
            if n > self.patience and np.isfinite(best_stat[-self.patience - 1]):
                sgain = (best_stat[-1] - best_stat[-self.patience - 1]) / max(abs(best_stat[-self.patience - 1]), 1e-9)
            else:
                sgain = float("inf")
            ev["main_stat_plateau"] = {"stat": self.main_stat, "best": float(best_stat[-1]),
                                       "rel_gain": (None if not math.isfinite(sgain) else round(float(sgain), 5))}
            plateau = plateau and math.isfinite(sgain) and sgain < self.rel_gain
        # (2) top-set agreement
        idx = np.where(finite)[0]; order = idx[np.argsort(losses[idx])]
        k = max(5, int(round(self.topk_frac * len(order))))
        top = order[:k]
        spread = float(losses[top[-1]] - losses[top[0]])
        ev["topk"] = {"k": int(k), "loss_spread": round(spread, 5), "limit": self.topk_spread}
        agree = spread <= self.topk_spread
        # (3) parameter stability of the top set (normalized by the search box)
        stable = None
        if self.lower is not None and self.upper is not None:
            X = np.array([history[j]["x"] for j in top], float)
            rng = np.array(self.upper, float) - np.array(self.lower, float); rng[rng == 0] = 1.0
            widths = (X.max(axis=0) - X.min(axis=0)) / rng
            width = float(np.max(widths))
            wide = [i for i, w in enumerate(widths) if w > self.param_width_max]
            ev["param_width"] = {"max_normalized_range": round(width, 4), "limit": self.param_width_max,
                                 "per_param": [round(float(w), 3) for w in widths],
                                 "wide_params": [(self.names[i] if self.names and i < len(self.names) else i) for i in wide]}
            stable = width <= self.param_width_max
        converged = plateau and agree
        # floor on the main stat of the best evaluation
        ib = int(top[0]); stat = self.stats[ib] if ib < len(self.stats) else None
        floor_ok = None
        if self.floor is not None and stat is not None:
            floor_ok = (stat >= self.floor["value"]) if self.floor.get("direction", "maximize") == "maximize" else (stat <= self.floor["value"])
            ev["floor"] = {"main_stat": self.main_stat, "value_at_best": round(float(stat), 4),
                           "floor": self.floor["value"], "band": self.floor["band"], "cites": self.floor.get("cites"), "met": bool(floor_ok)}
        if self.ceiling is not None and stat is not None:
            ev["gap_to_ceiling"] = round(float(self.ceiling - stat), 4)
        if not converged:
            return {"status": "continue", "evidence": ev}
        if floor_ok is False:
            return {"status": "converged_below_floor", "evidence": ev, "escalate": self.escalate}
        if stable is False:
            # the SCORE has converged but the top set's parameters have not: equifinality on the
            # named parameters. That is a finding, not a failure — stop, say it, hand the wide
            # parameters to the identifiability check (more evaluations will not fix it).
            ev["note"] = "score converged; parameters not identifiable within the top set (equifinality)"
            return {"status": "converged_equifinal", "evidence": ev,
                    "wide_params": ev.get("param_width", {}).get("wide_params", [])}
        return {"status": "converged_pass", "evidence": ev}

    def decision(self, history: list[dict] | None = None, at_cap: bool = False) -> dict:
        d = dict(self._decision)
        if history is not None and d.get("status") == "continue":
            d = self.assess(history)
        if at_cap and d.get("status") == "continue":
            d["status"] = "unconverged_at_cap"
            d["note"] = "budget cap reached before convergence — NOT a verdict on the structure"
        d["stopped_at"] = self.stopped_at
        d["floor_source"] = (self.floor or {}).get("source")
        return d

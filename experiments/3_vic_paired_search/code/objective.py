#!/usr/bin/env python3
"""Test A v2 — the ONE evaluate() both arms call (closes A1 objective/transform, A5 ids, A11 isfinite).

Objective: pure loss = 1 - NSE (calibration split). Nothing else is ever scored.
Input is the SEARCH-space vector z; the inverse transform (contract) is applied HERE, once, for both arms.
Every call appends one record to trace.jsonl with a globally unique eval id `<attempt_id>/e<n>`.

Rules:
  * a failed run / non-finite NSE => loss = +inf, recorded, and it CONSUMES an evaluation (both arms alike)
  * the evaluator enforces the budget itself (BudgetExhausted) — no backend can overrun it
  * ONE exact, one-shot bypass exists for spotpy DDS's re-evaluation of its x_initial (ao_backend.py arms
    it with the exact float vector right before sample(); it fires once and is removed). There is NO global
    or rounded design memo: any other vector, however close to a design point, is evaluated.
"""
from __future__ import annotations
import json
import math
import time
from pathlib import Path

from contract_domain import Domain


class BudgetExhausted(Exception):
    pass


def utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _finite(v) -> bool:
    try:
        return v is not None and math.isfinite(float(v))
    except (TypeError, ValueError):
        return False


class Evaluator:
    def __init__(self, domain: Domain, run_model, trace_path: Path, attempt_id: str, budget: int,
                 log=print):
        self.domain, self.run_model, self.attempt_id, self.budget = domain, run_model, attempt_id, int(budget)
        self.trace_path = Path(trace_path)
        if self.trace_path.exists():                       # A5: never append to an old trace
            raise FileExistsError(f"trace already exists: {self.trace_path}")
        self._trace = open(self.trace_path, "x", buffering=1)
        self.records: list[dict] = []                      # in eval order; index == eval number
        self._once: tuple | None = None                    # (exact z tuple, eval index) — one-shot DDS x_initial bypass
        self.memo_hits = 0
        self.log = log

    # ---- bookkeeping ----------------------------------------------------
    @property
    def n_evals(self) -> int:
        return len(self.records)

    def metrics_of(self, i: int) -> dict | None:
        return self.records[i]["metrics"] if 0 <= i < len(self.records) else None

    def close(self):
        self._trace.close()

    def arm_once(self, z, idx: int):
        """Arm the single exact bypass: the NEXT call with EXACTLY this vector (bitwise float equality) returns
        record idx's loss without a runner call and disarms itself. Used only for DDS's x_initial callback."""
        if self._once is not None:
            raise RuntimeError("one-shot bypass already armed")
        self._once = (tuple(float(v) for v in z), int(idx))

    # ---- the objective --------------------------------------------------
    def evaluate(self, z, label: str = "", proposer: str = "", native: dict | None = None) -> float:
        """loss = 1 - NSE at native(z). Raises BudgetExhausted instead of running past the cap.
        `native` (optional) = the exact native vector to hand the runner; it must agree with z to 1e-9
        relative (used for the design's runner-default point, where 10**log10(x) != x bit for bit)."""
        if self._once is not None and tuple(float(v) for v in z) == self._once[0]:
            idx = self._once[1]; self._once = None           # fires exactly once, then is gone
            self.memo_hits += 1
            loss0 = self.records[idx]["loss"]
            return loss0 if loss0 is not None else float("inf")
        if self.n_evals >= self.budget:
            raise BudgetExhausted(f"budget {self.budget} reached")
        z = [float(v) for v in z]
        for p, v in zip(self.domain.params, z):            # both arms must stay inside the contract box
            if not (p.zlo - 1e-12 <= v <= p.zhi + 1e-12):
                raise ValueError(f"{p.name}: search value {v} outside [{p.zlo}, {p.zhi}] — backend bug")
        derived = self.domain.to_native(z)
        if native is None:
            native = derived
        else:
            for n in self.domain.names:
                if not math.isclose(float(native[n]), derived[n], rel_tol=1e-9, abs_tol=0.0):
                    raise ValueError(f"{n}: handed native {native[n]} disagrees with z-derived {derived[n]}")
            native = {n: float(native[n]) for n in self.domain.names}
        t0 = time.time()
        m = self.run_model(native) or {}
        nse = m.get("nse")
        ok = _finite(nse)
        loss = (1.0 - float(nse)) if ok else float("inf")
        i = self.n_evals
        rec = {"eval_id": f"{self.attempt_id}/e{i:04d}", "eval": i, "label": label, "proposer": proposer,
               "z": z, "params": native, "nse": float(nse) if ok else None,
               "pbias": float(m["pbias"]) if _finite(m.get("pbias")) else None,
               "kge": float(m["kge"]) if _finite(m.get("kge")) else None,
               "loss": loss if ok else None, "failed": not ok,
               "wall_s": round(time.time() - t0, 1), "ts": utc_now(),
               "metrics": {kk: (float(vv) if _finite(vv) else None) for kk, vv in m.items() if not kk.startswith("__")}}
        self.records.append(rec)
        self._trace.write(json.dumps(rec) + "\n")
        self.log(f"[{self.attempt_id}] eval {i + 1}/{self.budget} {label or proposer}: nse={rec['nse']} loss={loss:.6g}")
        return loss

    # ---- shared initial design -------------------------------------------
    def evaluate_design(self, design: dict) -> list[dict]:
        """Evaluate the shared design points first (in order); return their records. No memo is kept."""
        out = []
        for z, nat, lab in zip(design["points_z"], design["points_native"], design["labels"]):
            self.evaluate(z, label=f"design:{lab}", proposer="design", native=nat)
            out.append(self.records[self.n_evals - 1])
        return out


def best_record(records: list[dict]) -> dict | None:
    finite = [r for r in records if r["loss"] is not None and math.isfinite(r["loss"])]
    return min(finite, key=lambda r: r["loss"]) if finite else None

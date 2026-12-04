"""validation_convention.py — shared reader/evaluator for docs/validation_convention.yaml (2026-07-06).

ONE loader used by BOTH the self-improve gate and the calibration framework, so they judge "validated"
identically and domain-generally. All metric interpretation goes through `direction` (maximize | minimize |
zero_centered) — no per-metric hardcoding, so it works for NSE/PBIAS/RMSE/KGE/CSI/nRMSE/... alike.

Contract (see VALIDATION_CONVENTION_SCHEMA.md):
  - a run is VALIDATED for (quantity, obs_shape) ⟺ every headline metric meets its pass_band under its direction;
  - a FAILING metric that is listed as a `structurally_limited` secondary ⇒ data-ceiling (acquire_data), NOT fix_ki;
  - null / non-numeric bands are UN-EVALUABLE ⇒ never auto-validate, never loosen (defer per confidence).
"""
from __future__ import annotations
import os
from pathlib import Path

try:
    import yaml
except Exception:  # pragma: no cover
    yaml = None


def convention_path(ki_path) -> Path:
    return Path(ki_path) / "docs" / "validation_convention.yaml"


def load(ki_path) -> dict | None:
    """Return the parsed convention dict, or None if absent/unparseable (→ callers fall back to dag-only)."""
    p = convention_path(ki_path)
    if not p.exists() or yaml is None:
        return None
    try:
        d = yaml.safe_load(p.read_text())
        return d if isinstance(d, dict) and d.get("validation") else None
    except Exception:
        return None


def _norm(q: str) -> str:
    return "".join(ch for ch in str(q or "").lower() if ch.isalnum())


def find_block(conv: dict, dag_variable: str, obs_shape: str) -> dict | None:
    """Match a validation block by (dag_variable, obs_shape); the variable match is
    separator-insensitive. Blocks key on the model's OWN output name (obs-map rewire
    2026-08-15) — the retired quantity vocabulary is not consulted."""
    if not conv:
        return None
    tv, ts = _norm(dag_variable), _norm(obs_shape)
    cands = [b for b in conv.get("validation", [])
             if _norm(b.get("dag_variable")) == tv]
    for b in cands:
        if _norm(b.get("obs_shape")) == ts:
            return b
    return cands[0] if cands else None  # variable match, shape fallback


def _passes(direction: str, value: float, band) -> bool | None:
    """Direction-based pass test. Returns None when the band is not a usable number (un-evaluable)."""
    try:
        b = float(band)
    except (TypeError, ValueError):
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    d = (direction or "").lower()
    if d == "maximize":
        return v >= b
    if d == "minimize":
        return v <= b
    if d == "zero_centered":
        return abs(v) <= b
    return None


def evaluate(block: dict, metrics: dict) -> dict:
    """Judge one (quantity, obs_shape) block against computed `metrics` {name: value}.

    Returns:
      verdict: 'validated' | 'not_validated' | 'undecidable'
      headline: [{metric, value, band, direction, pass}]   (pass True/False/None)
      structural_ceiling: [metric,...]   headline metrics that FAILED but are structurally_limited secondaries
      route_hint: 'accept' | 'acquire_data' | 'fix_candidate' | 'defer'
      confidence, evidence_strength
    """
    metrics = {str(k).lower(): v for k, v in (metrics or {}).items()}
    sec = {str(s.get("metric")).lower(): s for s in (block.get("secondary_metrics") or []) if isinstance(s, dict)}
    structurally_limited = {m for m, s in sec.items() if s.get("status") == "structurally_limited"}

    headline, any_fail_hard, any_undecidable, ceiling, n_pass = [], False, False, [], 0
    for hm in block.get("headline_metrics") or []:
        if not isinstance(hm, dict):     # malformed entry ⇒ can't confirm ⇒ un-evaluable, never auto-validate
            any_undecidable = True
            continue
        name = str(hm.get("metric")).lower()
        bands = hm.get("bands") or {}
        pass_band = hm.get("pass_band") or "satisfactory"
        band = bands.get(pass_band)
        val = metrics.get(name)
        ok = _passes(hm.get("direction"), val, band)
        headline.append({"metric": name, "value": val, "band": band,
                         "direction": hm.get("direction"), "pass": ok})
        if ok is None:
            any_undecidable = True
        elif ok is False:
            if name in structurally_limited:
                ceiling.append(name)   # failed, but the literature says this is a data-ceiling
            else:
                any_fail_hard = True
        else:
            n_pass += 1

    try:
        conf = float(block.get("confidence"))
    except (TypeError, ValueError):
        conf = 0.0                       # non-numeric/absent confidence ⇒ lowest (never lets a bad block win)
    if any_fail_hard:
        verdict, route = "not_validated", "fix_candidate"
    elif any_undecidable or n_pass == 0:
        # n_pass == 0 also catches an EMPTY headline_metrics list — an all()-over-empty must NOT vacuously
        # validate; with nothing actually passing we cannot assert the run meets the cited band.
        verdict, route = "undecidable", ("acquire_data" if ceiling else "defer")
    else:
        verdict = "validated"
        route = "accept" if not ceiling else "acquire_data"
    if ceiling and route == "fix_candidate":
        route = "acquire_data"   # a structural-ceiling failure never routes to fix

    return {"verdict": verdict, "headline": headline, "structural_ceiling": ceiling,
            "structurally_limited": sorted(structurally_limited),
            "route_hint": route, "confidence": conf,
            "evidence_strength": block.get("evidence_strength"),
            "validated_when": block.get("validated_when")}


def headline_objectives(block: dict) -> list:
    """Calibration objective set for a (quantity, obs_shape) block: the headline metrics with the
    sense (direction) and target (pass_band value) calibration should optimize toward. Multi-objective
    when >1. Skips metrics with a null/non-numeric pass_band (nothing to optimize toward)."""
    out = []
    for hm in (block or {}).get("headline_metrics") or []:
        pb = hm.get("pass_band") or "satisfactory"
        target = (hm.get("bands") or {}).get(pb)
        try:
            target = float(target)
        except (TypeError, ValueError):
            target = None
        out.append({"metric": str(hm.get("metric")).lower(), "direction": hm.get("direction"),
                    "pass_band": pb, "target": target, "cites": hm.get("cites") or []})
    return out


def is_structurally_limited(block: dict, metric: str) -> bool:
    """Gate helper: is a given metric (whatever family the dag put it in) a documented data-ceiling here?
    Lets the gate cross-reference the metric it was about to fix_ki on against the literature convention."""
    m = str(metric or "").lower()
    for s in (block or {}).get("secondary_metrics") or []:
        if str(s.get("metric")).lower() == m and s.get("status") == "structurally_limited":
            return True
    return False


def enabled() -> bool:
    """Opt-in flag so the ~256 working KIs are untouched until a convention exists + flag is set."""
    return os.environ.get("KDT_VALIDATION_CONVENTION", "0") == "1"


if __name__ == "__main__":
    import json
    import sys
    ki = sys.argv[1] if len(sys.argv) > 1 else \
        "<model_server>/models/GLM-AED/knowledge_infrastructure"
    conv = load(ki)
    print("loaded:", bool(conv), "| model:", (conv or {}).get("model_id"))
    # demo cases from the GLM-AED runs
    demos = [
        ("water_temperature", "point_time_series", {"rmse": 1.34, "pbias": -0.16, "nse": 0.88}),
        ("nutrient",          "point_time_series", {"pbias": -6.31, "nse": 0.018, "rmse": 0.21}),
    ]
    for q, s, m in demos:
        b = find_block(conv, q, s)
        r = evaluate(b, m) if b else {"verdict": "no_block"}
        print(f"\n[{q}/{s}] metrics={m}")
        print("  ->", json.dumps({k: r[k] for k in ("verdict", "route_hint", "structural_ceiling",
                                                    "confidence") if k in r}))
        for h in r.get("headline", []):
            print(f"     {h['metric']:6} v={h['value']} band={h['band']} dir={h['direction']} pass={h['pass']}")

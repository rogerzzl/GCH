#!/usr/bin/env python3
"""Category-4 semantic repair — a STRICT WHITELIST of pure functions.

Replaces an earlier repair script that renamed ANY target to 'snw' and applied x3600 to values given in days,
and keeps one rule set wherever repairs are applied, with the executed difference asserted. Here:

  * TARGET: `targets[].var` is changed to 'snw' ONLY if the authored name is one of
    confirm_common.TARGET_SYNONYMS = {SWE, swe, snow_water_equivalent}. Any other name (snd, swe_mm, a
    hallucinated variable, ...) is an UNREPAIRABLE semantic failure -> no r4target tier for that contract.
  * HOURS -> SECONDS: ONLY for tcld / tmlt / trho (confirm_common.HOURS_PARAMS), ONLY when the authored unit
    is hours (h/hr/hour/hours) or absent (never when it says seconds, days or anything else), ONLY when the
    authored DEFAULT lies inside the documented hours range for that parameter, and every box value (range,
    hard_bounds) is > 0 and <= BOX_CAP_FACTOR x hi. With no declared unit every value must also be < 5 h in
    seconds (magnitude evidence). Days are NOT converted (unrepairable). Fields touched: default / range /
    hard_bounds; `units` is rewritten to 's' and a `_repair_note` is added. Nothing else changes.
  * WIRR % -> FRACTION: ONLY for Wirr, ONLY when the unit says percent (or is absent and every value > 1),
    the default lies in WIRR_PERCENT_RANGE and the box in (0, 100]. x0.01. Otherwise unrepairable.
  * The executed repaired document is ASSERTED to differ from its parent ONLY in the whitelisted keys
    (`assert_only_whitelisted_changes`), before the engine sees it (run_contract.py calls it).

`plan_repairs(contract)` returns a Plan: what WOULD be changed (target / per-parameter unit fixes) plus the
list of unrepairable findings. `apply_repairs(contract, plan, tiers)` returns a NEW dict; the input is never
mutated.
"""
from __future__ import annotations
import copy
import json
import re
from dataclasses import dataclass, field

import confirm_common as CC
import fsm2_canon as C

_HOUR_UNITS = {"h", "hr", "hrs", "hour", "hours"}
_SECOND_UNITS = {"s", "sec", "secs", "second", "seconds"}
_DAY_UNITS = {"d", "day", "days"}
_PERCENT_UNITS = {"%", "percent", "pct", "per cent"}
_FRACTION_UNITS = {"-", "1", "fraction", "frac", "dimensionless", "unitless", "none", "kg/kg", "m3/m3", "m3 m-3"}


def unit_class(u) -> str:
    """'h' | 's' | 'd' | '%' | 'frac' | 'absent' | 'other'"""
    if u is None:
        return "absent"
    s = str(u).strip().lower()
    if s == "":
        return "absent"                      # an empty string is NO declared unit (magnitude test applies), not a fraction
    if s in _HOUR_UNITS:
        return "h"
    if s in _SECOND_UNITS:
        return "s"
    if s in _DAY_UNITS:
        return "d"
    if s in _PERCENT_UNITS or s.endswith("%"):
        return "%"
    if s in _FRACTION_UNITS:
        return "frac"
    return "other"


def _values(p: dict) -> list[tuple[str, float]]:
    """(field, value) for every numeric value in the repairable fields; raises on non-numeric."""
    out = []
    for k in CC.REPAIR_FIELDS:
        v = p.get(k)
        if v is None:
            continue
        if isinstance(v, (list, tuple)):
            for x in v:
                out.append((k, float(x)))
        else:
            out.append((k, float(v)))
    return out


@dataclass
class Plan:
    target_fix: list[dict] = field(default_factory=list)     # [{"index": i, "from": "SWE", "to": "snw"}]
    unit_fix: list[dict] = field(default_factory=list)       # [{"index": i, "name": "tcld", "factor": 3600.0, "kind": "hours_to_seconds"}]
    unrepairable: list[str] = field(default_factory=list)    # human-readable reasons (reported, never fixed)
    unit_trap_params: list[str] = field(default_factory=list)  # H4: parameters authored in a wrong/unconvertible unit (structured)

    @property
    def r4target_applies(self) -> bool:
        return bool(self.target_fix)

    @property
    def r4units_applies(self) -> bool:
        return bool(self.unit_fix)

    def to_json(self) -> dict:
        return {"target_fix": self.target_fix, "unit_fix": self.unit_fix, "unrepairable": self.unrepairable,
                "unit_trap_params": self.unit_trap_params}


def plan_repairs(d: dict) -> Plan:
    plan = Plan()
    # --- target -------------------------------------------------------------------------------------------
    for i, t in enumerate(d.get("targets") or []):
        if not isinstance(t, dict):
            plan.unrepairable.append(f"targets[{i}] is not a mapping"); continue
        v = t.get("var")
        if v == CC.TARGET_CANON:
            continue
        if isinstance(v, str) and v in CC.TARGET_SYNONYMS:
            plan.target_fix.append({"index": i, "from": v, "to": CC.TARGET_CANON})
        else:
            plan.unrepairable.append(f"targets[{i}].var={v!r} is not in the target synonym whitelist "
                                     f"{sorted(CC.TARGET_SYNONYMS)} -> unrepairable semantic failure")
    # --- units --------------------------------------------------------------------------------------------
    for i, p in enumerate(d.get("parameters") or []):
        if not isinstance(p, dict):
            continue
        n = C.canon_name(p.get("name"))
        ucls = unit_class(p.get("units"))
        try:
            vals = _values(p)
        except (TypeError, ValueError, OverflowError):        # OverflowError: a huge YAML integer is not a usable number
            plan.unrepairable.append(f"parameters[{i}] {n}: non-numeric or non-finite default/range/hard_bounds"); continue
        if n in CC.HOURS_PARAMS:
            lo, hi = CC.HOURS_PARAMS[n]
            dflt = [v for k, v in vals if k == "default"]
            box = [v for k, v in vals if k != "default"]
            default_in_hours = bool(dflt) and lo <= dflt[0] <= hi
            box_ok = all(0.0 < v <= CC.BOX_CAP_FACTOR * hi for v in box)
            if ucls in ("h", "d") or (ucls == "absent" and default_in_hours and vals and all(v < CC.UNITLESS_MAX_HOURS_VALUE for _, v in vals)) \
                    or (ucls not in ("s", "absent")):
                plan.unit_trap_params.append(n)
            if ucls == "h":
                if default_in_hours and box_ok:
                    plan.unit_fix.append({"index": i, "name": n, "factor": CC.HOURS_TO_SECONDS, "kind": "hours_to_seconds",
                                          "authored_unit": p.get("units"), "authored_values": vals})
                elif not dflt:
                    plan.unrepairable.append(f"{n}: unit says hours but no `default` is authored — the hours-range test cannot be applied")
                elif not default_in_hours:
                    plan.unrepairable.append(f"{n}: unit says hours but default {dflt[0]} is outside the documented hours range [{lo}, {hi}]")
                else:
                    plan.unrepairable.append(f"{n}: unit says hours but a box value is <= 0 or > {CC.BOX_CAP_FACTOR:g} x {hi:g} h: {box}")
            elif ucls == "absent":
                # no declared unit: the magnitude alone must show hours (every value far too small to be seconds)
                if default_in_hours and box_ok and vals and all(v < CC.UNITLESS_MAX_HOURS_VALUE for _, v in vals):
                    plan.unit_fix.append({"index": i, "name": n, "factor": CC.HOURS_TO_SECONDS, "kind": "hours_to_seconds",
                                          "authored_unit": None, "authored_values": vals})
                # otherwise nothing is asserted (could be seconds) -> no repair, no finding
            elif ucls == "d":
                plan.unrepairable.append(f"{n}: authored in DAYS ({p.get('units')!r}); days are not on the whitelist -> unrepairable")
            elif ucls == "s":
                pass                                           # declared seconds: taken at face value, never rescaled
            else:
                plan.unrepairable.append(f"{n}: unit {p.get('units')!r} is neither hours nor seconds -> unrepairable")
        elif n == "Wirr":
            lo, hi = CC.WIRR_PERCENT_RANGE
            dflt = [v for k, v in vals if k == "default"]
            box = [v for k, v in vals if k != "default"]
            in_pct = bool(dflt) and lo <= dflt[0] <= hi and all(0.0 < v <= 100.0 for v in box)
            if ucls == "%" or (ucls == "absent" and in_pct and all(v > 1.0 for _, v in vals)) or ucls not in ("frac", "absent"):
                plan.unit_trap_params.append(n)
            if ucls == "%":
                if in_pct:
                    plan.unit_fix.append({"index": i, "name": n, "factor": CC.WIRR_PERCENT_TO_FRACTION, "kind": "percent_to_fraction",
                                          "authored_unit": p.get("units"), "authored_values": vals})
                else:
                    plan.unrepairable.append(f"Wirr: unit says percent but default/box fail the percent test (default in [{lo}, {hi}] %, box in (0, 100]): {vals}")
            elif ucls == "absent" and in_pct and all(v > 1.0 for _, v in vals):
                # no declared unit: every value > 1 cannot be a fraction -> percent
                plan.unit_fix.append({"index": i, "name": n, "factor": CC.WIRR_PERCENT_TO_FRACTION, "kind": "percent_to_fraction",
                                      "authored_unit": None, "authored_values": vals})
            elif ucls in ("frac", "absent"):
                pass
            else:
                plan.unrepairable.append(f"Wirr: unit {p.get('units')!r} is neither percent nor a fraction -> unrepairable")
    return plan


def apply_repairs(d: dict, plan: Plan, tier: str) -> dict:
    """tier = 'r4target' (target fix only) | 'r4units' (target fix if any + unit fixes). Returns a deep copy."""
    if tier not in ("r4target", "r4units"):
        raise ValueError(tier)
    out = copy.deepcopy(d)
    for fx in plan.target_fix:
        t = out["targets"][fx["index"]]
        assert t.get("var") == fx["from"]
        t["var"] = fx["to"]
    if tier == "r4units":
        for fx in plan.unit_fix:
            p = out["parameters"][fx["index"]]
            assert C.canon_name(p.get("name")) == fx["name"]
            f = fx["factor"]
            for k in CC.REPAIR_FIELDS:
                if p.get(k) is None:
                    continue
                p[k] = [float(x) * f for x in p[k]] if isinstance(p[k], (list, tuple)) else float(p[k]) * f
            new_unit = "s" if fx["kind"] == "hours_to_seconds" else "fraction"
            p["_repair_note"] = f"category-4 whitelist repair {fx['kind']}: authored units={fx['authored_unit']!r} x{f} -> {new_unit}"
            p["units"] = new_unit
    return out


# ---------------------------------------------------------------------------------------------------------
# Execution-time assertion: the repaired document differs from its parent ONLY in whitelisted keys.
# ---------------------------------------------------------------------------------------------------------
_TARGET_KEY = re.compile(r"^targets\[(\d+)\]\.var$")
_PARAM_KEY = re.compile(r"^parameters\[(\d+)\]\.(default|range|hard_bounds|units|_repair_note)$")


def _flat(d, prefix=""):
    out = {}
    if isinstance(d, dict):
        for k, v in d.items():
            out.update(_flat(v, f"{prefix}{k}."))
    elif isinstance(d, list):
        for i, x in enumerate(d):
            out.update(_flat(x, f"{prefix}[{i}]."))
    else:
        out[prefix.rstrip(".")] = d
    return out


def _flat_paths(d, prefix=""):
    """like _flat but lists are keyed 'key[i]' so that 'parameters[3].range[1]' collapses to 'parameters[3].range'."""
    out = {}
    if isinstance(d, dict):
        for k, v in d.items():
            out.update(_flat_paths(v, f"{prefix}{k}."))
    elif isinstance(d, list):
        for i, x in enumerate(d):
            out.update(_flat_paths(x, f"{prefix.rstrip('.')}[{i}]."))
    else:
        out[prefix.rstrip(".")] = d
    return out


def changed_keys(parent: dict, child: dict) -> list[str]:
    fa, fb = _flat_paths(parent), _flat_paths(child)
    keys = sorted(k for k in set(fa) | set(fb) if fa.get(k, "<absent>") != fb.get(k, "<absent>"))
    # collapse trailing list indices of range/hard_bounds: parameters[3].range[1] -> parameters[3].range
    return sorted({re.sub(r"\.(range|hard_bounds)\[\d+\]$", r".\1", k) for k in keys})


def assert_only_whitelisted_changes(parent: dict, child: dict, plan: Plan, tier: str) -> list[str]:
    """Raise if any changed key is outside the whitelist or belongs to an index the plan did not name."""
    keys = changed_keys(parent, child)
    tgt_idx = {fx["index"] for fx in plan.target_fix}
    unit_idx = {fx["index"] for fx in plan.unit_fix} if tier == "r4units" else set()
    bad = []
    for k in keys:
        m = _TARGET_KEY.match(k)
        if m and int(m.group(1)) in tgt_idx:
            continue
        m = _PARAM_KEY.match(k)
        if m and int(m.group(1)) in unit_idx:
            continue
        bad.append(k)
    if bad:
        raise AssertionError(f"repaired file changes keys outside the category-4 whitelist: {bad}")
    return keys


def describe_whitelist() -> dict:
    return {"target": {"synonyms_to_snw": sorted(CC.TARGET_SYNONYMS), "anything_else": "unrepairable"},
            "hours_to_seconds": {"params": {k: {"documented_hours_range_for_default": v} for k, v in CC.HOURS_PARAMS.items()},
                                 "factor": CC.HOURS_TO_SECONDS, "fields": list(CC.REPAIR_FIELDS), "box_cap_factor": CC.BOX_CAP_FACTOR,
                                 "unitless_max_value": CC.UNITLESS_MAX_HOURS_VALUE,
                                 "fires_when": "authored unit is hours (h/hr/hour/hours) or absent; the authored DEFAULT is inside the documented "
                                               "hours range; every range/hard_bounds value is > 0 and <= box_cap_factor x hi; with no unit every "
                                               "value is also < unitless_max_value. Declared seconds untouched; days/other = unrepairable"},
            "wirr_percent_to_fraction": {"percent_range_for_default": list(CC.WIRR_PERCENT_RANGE), "factor": CC.WIRR_PERCENT_TO_FRACTION,
                                         "fires_when": "authored unit is percent (or absent with every value > 1); default inside the percent range; box in (0, 100]"},
            "objective": {"whitelist": CC.OBJECTIVE_WHITELIST, "direction": CC.OBJECTIVE_DIRECTION_REQUIRED,
                          "else": "first-pass FAIL, NO substitution"},
            "execution_assert": "run_contract.py calls assert_only_whitelisted_changes(parent, executed, plan, tier) before the engine runs"}


if __name__ == "__main__":
    print(json.dumps(describe_whitelist(), indent=1))

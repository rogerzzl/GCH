#!/usr/bin/env python3
"""Test A v2 — the ONE parser of the frozen contract (closes audit finding A1).

Both arms (AO = DDS, IL = LLM-in-the-loop) get their search domain from `load_domain()`:
  * names   — the 6 VIC parameters, in contract order
  * bounds  — native bounds straight from the contract
  * transforms — 'log' or 'linear' straight from the contract (v1 ignored these)
  * fwd/inv maps — native <-> search space, applied in ONE place (objective.py), identically for both arms

The runner's TRUE defaults and the split years are read from calib_run.py by parsing its source
(AST), never hand-coded (v1 hard-coded KI_DEFAULTS that were not the runner's defaults — finding A2).

Search space: z = log10(x) for 'log' params, z = x for 'linear'. Bounds are mapped the same way.
"""
from __future__ import annotations
import ast
import hashlib
import json
import math
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
STUDY = HERE.parent.parent
FROZEN_CONTRACT = STUDY / "reproduction" / "E4_VIC_Zhu" / "frozen" / "authored_grounded.20260902T030746Z.json"
KI = Path("<model_server>/models/VIC/knowledge_infrastructure")
CALIB_RUN = KI / "tools" / "calib_run.py"

# The contract's param order is the vector order for BOTH arms.
ALLOWED_TRANSFORMS = ("log", "linear")


def sha256_of(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@dataclass(frozen=True)
class ParamSpec:
    name: str
    lo: float            # native lower bound (contract)
    hi: float            # native upper bound (contract)
    transform: str       # 'log' | 'linear' (contract)
    default: float       # runner's TRUE default (calib_run.py DEFAULTS), native units
    rationale: str = ""

    # ---- native <-> search-space maps (the ONLY place these are defined) ----
    def fwd(self, x: float) -> float:
        if self.transform == "log":
            if x <= 0:
                raise ValueError(f"{self.name}: log transform needs x>0, got {x}")
            return math.log10(x)
        return float(x)

    def inv(self, z: float) -> float:
        return 10.0 ** z if self.transform == "log" else float(z)

    @property
    def zlo(self) -> float:
        return self.fwd(self.lo)

    @property
    def zhi(self) -> float:
        return self.fwd(self.hi)

    def in_bounds_native(self, x: float) -> bool:
        return math.isfinite(x) and self.lo <= x <= self.hi


@dataclass(frozen=True)
class Domain:
    params: tuple[ParamSpec, ...]
    objective: str                      # verbatim from the contract
    contract_path: str
    contract_sha256: str
    runner_path: str
    runner_sha256: str
    splits: dict = field(default_factory=dict)   # from calib_run.py SPLITS

    # ---- vector helpers -------------------------------------------------
    @property
    def names(self) -> list[str]:
        return [p.name for p in self.params]

    @property
    def zlower(self) -> list[float]:
        return [p.zlo for p in self.params]

    @property
    def zupper(self) -> list[float]:
        return [p.zhi for p in self.params]

    @property
    def by_name(self) -> dict[str, ParamSpec]:
        return {p.name: p for p in self.params}

    def to_native(self, z: list[float]) -> dict[str, float]:
        return {p.name: p.inv(float(v)) for p, v in zip(self.params, z)}

    def to_search(self, native: dict[str, float]) -> list[float]:
        return [p.fwd(float(native[p.name])) for p in self.params]

    def default_native(self) -> dict[str, float]:
        return {p.name: p.default for p in self.params}

    def default_z(self) -> list[float]:
        return self.to_search(self.default_native())

    def clamp_z(self, z: list[float]) -> list[float]:
        return [min(max(float(v), p.zlo), p.zhi) for p, v in zip(self.params, z)]

    def describe(self) -> dict:
        return {
            "objective": self.objective,
            "params": [{"name": p.name, "native_bounds": [p.lo, p.hi], "transform": p.transform,
                        "search_bounds": [p.zlo, p.zhi], "runner_default": p.default} for p in self.params],
            "contract": {"path": self.contract_path, "sha256": self.contract_sha256},
            "runner": {"path": self.runner_path, "sha256": self.runner_sha256, "splits": self.splits},
        }


# ---------------------------------------------------------------------------
# Reading calib_run.py without importing it (its imports need pandas/VIC env).
# ---------------------------------------------------------------------------
def _read_module_dict_literal(src: str, name: str) -> dict:
    tree = ast.parse(src)
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name) and node.targets[0].id == name:
            return ast.literal_eval(node.value)
    raise KeyError(f"{name} not found as a module-level literal in calib_run.py")


def runner_defaults(runner: Path = CALIB_RUN) -> dict[str, float]:
    """The runner's TRUE default vector (calib_run.py `DEFAULTS`), all keys."""
    return {k: float(v) for k, v in _read_module_dict_literal(runner.read_text(), "DEFAULTS").items()}


def runner_splits(runner: Path = CALIB_RUN) -> dict:
    """calib_run.py `SPLITS` (sim years + scored window per split)."""
    d = _read_module_dict_literal(runner.read_text(), "SPLITS")
    return {k: {"sim": list(v["sim"]), "score": list(v["score"])} for k, v in d.items()}


# ---------------------------------------------------------------------------
def load_domain(contract: Path = FROZEN_CONTRACT, runner: Path = CALIB_RUN) -> Domain:
    c = json.loads(Path(contract).read_text())
    defaults = runner_defaults(runner)
    specs = []
    for name, spec in c["params"].items():          # contract order == vector order
        lo, hi = float(spec["range"][0]), float(spec["range"][1])
        tr = spec["transform"]
        if tr not in ALLOWED_TRANSFORMS:
            raise ValueError(f"{name}: unknown transform {tr!r} in contract")
        if not (lo < hi):
            raise ValueError(f"{name}: bad range {spec['range']}")
        if tr == "log" and lo <= 0:
            raise ValueError(f"{name}: log transform with non-positive lower bound {lo}")
        if name not in defaults:
            raise KeyError(f"{name}: contract parameter is not a runner parameter (calib_run.py DEFAULTS)")
        d = defaults[name]
        if not (lo <= d <= hi):
            # fail loudly: the runner default must be a legal design point in the contract box
            raise ValueError(f"{name}: runner default {d} outside contract range [{lo}, {hi}]")
        specs.append(ParamSpec(name=name, lo=lo, hi=hi, transform=tr, default=d,
                               rationale=str(spec.get("rationale", ""))))
    obj = str(c["objective"])
    if "NSE" not in obj:
        raise ValueError(f"contract objective does not name NSE: {obj!r}")
    return Domain(params=tuple(specs), objective=obj,
                  contract_path=str(contract), contract_sha256=sha256_of(contract),
                  runner_path=str(runner), runner_sha256=sha256_of(runner),
                  splits=runner_splits(runner))


if __name__ == "__main__":
    print(json.dumps(load_domain().describe(), indent=2))

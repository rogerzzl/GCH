"""calibration_kit: calibration engine of the general calibration harness (GCH).

The engine reads a model's declarations (dag.yaml, the model graph; docs/validation_convention.yaml,
the validation convention) and its calibration specification (calibration.yaml), derives the
objectives, runs a numerical optimizer (SPOTPY or pymoo backends) through the model-specific runner
declared in the specification, and assesses the selected parameters on held-out data.

Public entry: calib.calibrate(ki_path, workdir, obs_shape_by_var, budget=..., seed=...).
See calibration.example.yaml for the layout of a calibration specification.
"""
from . import objectives, applicator, calib  # noqa: F401

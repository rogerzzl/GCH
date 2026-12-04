"""Component assessment of the six reported searches (Section 3.1, Figure 2).

Reads records/rerun_conv_report.json of each model and lists, for every variable-metric component,
the calibration and validation losses of the selected parameters, the validation loss of the default
parameters, the stored ceiling (if any) and the acceptance outcome.

Usage: python summarize_components.py
"""
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
total = accepted = complete = 0
for case in sorted(p.name for p in HERE.iterdir() if (p / 'records' / 'rerun_conv_report.json').is_file()):
    report = json.loads((HERE / case / 'records' / 'rerun_conv_report.json').read_text(encoding='utf-8'))
    components = report['holdout']['per_objective']
    ok = sum(bool(c['ok']) for c in components)
    total += len(components)
    accepted += ok
    complete += ok == len(components)
    print(f"{case}: {ok}/{len(components)} components accepted; {report['algorithm']}, "
          f"{report['n_evaluations']} optimizer evaluations, {len(report.get('pareto_x') or [])} final-front members")
    for c in components:
        ceiling = c.get('band_ceiling')
        ceiling = f'{ceiling:.2f}' if ceiling is not None else 'none'
        print(f"    {c['objective']:40s} calibration {c['calibration_loss']:.4f}  validation {c['holdout_loss']:.4f}  "
              f"default {c['baseline_holdout_loss']:.4f}  ceiling {ceiling:>5s}  "
              f"{'accepted' if c['ok'] else 'not accepted'}")
print(f'{accepted} of {total} components accepted; every component accepted in {complete} of 6 workflows')
assert (accepted, total, complete) == (16, 23, 1)

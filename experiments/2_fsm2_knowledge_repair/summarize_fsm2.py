"""Main-text numbers of the FSM2 knowledge-condition and repair experiment (Section 3.2, Figure 3).

Reads first_pass_validity.json, the fifteen agent-written specifications, the per-run records in runs/
and the default-parameter metrics, and prints first-pass execution, the detected errors, validation NSE
of the structured-KI specifications and validation NSE before and after the unit repair.

Usage: python summarize_fsm2.py
"""
import json
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
validity = json.loads((HERE / 'first_pass_validity.json').read_text(encoding='utf-8'))['contracts']
default = json.loads((HERE / 'reference_defaults' / 'metrics_holdout.json').read_text(encoding='utf-8'))['nse']
runs = sorted(p.name for p in (HERE / 'runs').iterdir() if p.is_dir())
HOURS = {'h', 'hr', 'hrs', 'hour', 'hours'}
NAMES = {'K': 'structured KI', 'R': 'raw documentation', 'M': 'model name only'}


def validation_nse(run):
    return json.loads((HERE / 'runs' / run / 'best_metrics_holdout.json').read_text(encoding='utf-8'))['nse']


print(f'default parameters: validation NSE {default:.3f}')
print(f'{len(runs)} searches (original and repaired)')
executed = {}
for cond in 'KRM':
    slots = [f'{cond}{i}' for i in range(1, 6)]
    executed[cond] = sum(bool(validity[s]['valid']) for s in slots)
    print(f'\n{NAMES[cond]} ({cond}): first-pass execution {executed[cond]}/5')
    for s in slots:
        spec = yaml.safe_load((HERE / 'specifications' / f'{s}_calibration.yaml').read_text(encoding='utf-8'))
        timescales = [f"{p['name']} [{p.get('units') or p.get('unit') or 'no unit'}]" for p in spec['parameters']
                      if p.get('name') in ('tmlt', 'tcld', 'trho')]
        problems = '; '.join(p.split(':')[0] + ':' + p.split(':')[1][:40] for p in validity[s]['problems']) or 'none'
        print(f'    {s}: rejected-before-search problems: {problems}; albedo/compaction timescales: '
              f"{', '.join(timescales) or 'not calibrated'}")
assert executed == {'K': 5, 'R': 3, 'M': 0}

k = [validation_nse(f'K{i}_seed0') for i in range(1, 6)]
print(f'\nstructured-KI specifications: validation NSE {min(k):.3f}-{max(k):.3f}')

print('\nunit repair (hours to seconds), validation NSE before -> after:')
pairs = {}
for run in runs:
    if run.endswith('_r4units'):
        base = run[:-len('_r4units')]
        before = base + '_r4target' if base + '_r4target' in runs else base
        pairs[run.split('_')[0]] = (validation_nse(before), validation_nse(run), before, run)
for cond in 'RM':
    sel = {s: v for s, v in pairs.items() if s.startswith(cond)}
    for s, (b, a, rb, ra) in sorted(sel.items()):
        print(f'    {s}: {b:.3f} ({rb}) -> {a:.3f} ({ra})')
    lo_b, hi_b = min(v[0] for v in sel.values()), max(v[0] for v in sel.values())
    lo_a, hi_a = min(v[1] for v in sel.values()), max(v[1] for v in sel.values())
    print(f'  {NAMES[cond]}: {len(sel)} comparisons, {lo_b:.2f}-{hi_b:.2f} -> {lo_a:.2f}-{hi_a:.2f}')
assert len(pairs) == 8 and all(a > b > default for b, a, *_ in pairs.values())
print('\nall eight unit repairs improved validation NSE; all pre-repair searches exceeded the default')

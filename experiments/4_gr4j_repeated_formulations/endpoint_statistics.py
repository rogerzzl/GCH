"""Main-text numbers of the repeated GR4J formulations (Section 3.3, Figure 4b) from the packaged records.

Each folder in runs/ holds the selected endpoint of one search (best_metrics.json, scored over the full
1990-1999 optimization window) and its engine report (calib_report.json; the field _test_c records the
formulation, seed and the objective that determined the search).

Usage: python endpoint_statistics.py
"""
import json
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
runs = {}
for d in sorted((HERE / 'runs').iterdir()):
    metrics = json.loads((d / 'best_metrics.json').read_text(encoding='utf-8'))
    report = json.loads((d / 'calib_report.json').read_text(encoding='utf-8'))
    t = report['_test_c']
    runs[d.name] = dict(objective=t['determining_metric'], formulation=t['label'], seed=t['seed'],
                        algorithm=report['algorithm'], evaluations=report['n_evaluations'],
                        nse=metrics['nse'], kge=metrics['kge'], n=metrics['n'])
assert len(runs) == 21 and all(r['n'] == 3595 for r in runs.values())
for name, r in runs.items():
    print(f"{name:14s} {r['objective']:4s} {r['algorithm']:6s} {r['evaluations']:5d} evaluations  "
          f"NSE {r['nse']:.4f}  KGE {r['kge']:.4f}")

nse_runs = {k: r for k, r in runs.items() if r['objective'] == 'nse'}
values = [r['nse'] for r in nse_runs.values()]
spread = max(values) - min(values)
by_formulation = defaultdict(list)
for r in nse_runs.values():
    by_formulation[r['formulation']].append(r['nse'])
within = max(max(v) - min(v) for v in by_formulation.values())
print(f'\n{len(nse_runs)} NSE-objective endpoints from {len(by_formulation)} formulations: '
      f'NSE range {spread:.3e}; largest range among the seeds of one formulation {within:.3e}')

pairs = [(f'{f}_seed{s}', f'{f}_seed{s}_nse') for f in ('C1', 'C5') for s in range(3)]
mean = lambda xs: sum(xs) / len(xs)
nse_before, nse_after = mean([runs[a]['nse'] for a, _ in pairs]), mean([runs[b]['nse'] for _, b in pairs])
kge_before, kge_after = mean([runs[a]['kge'] for a, _ in pairs]), mean([runs[b]['kge'] for _, b in pairs])
print(f'six matched KGE-to-NSE switches: mean NSE {nse_before:.2f} -> {nse_after:.2f}; '
      f'mean KGE {kge_before:.2f} -> {kge_after:.2f}')
assert len(nse_runs) == 15 and abs(spread - 9.22e-4) < 5e-7 and abs(within - 2.29e-4) < 5e-7

"""Main-text numbers of the paired VIC comparison (Section 3.3, Figure 4a) from the packaged records.

Pairs the fixed-DDS arm and the continuing-agent arm of each block (shared initial design), then reports
validation NSE, the median paired difference (fixed minus agent) with its 95% percentile interval from
10,000 bootstrap resamples of complete blocks (numpy RandomState(0)), incumbent calibration NSE at the
declared checkpoints, language-model calls per agent block and the interrupted attempts.

Usage: python paired_statistics.py
"""
import json
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
MARGIN = -0.02


def block_bootstrap(d, n=10000, seed=0):
    rng = np.random.RandomState(seed)
    idx = rng.randint(0, d.size, size=(n, d.size))
    medians = np.median(d[idx], axis=1)
    return float(np.percentile(medians, 2.5)), float(np.percentile(medians, 97.5))


arms = {}
crashes = []
for attempt in sorted((HERE / 'attempts').iterdir()):
    if (attempt / 'summary.json').is_file():
        s = json.loads((attempt / 'summary.json').read_text(encoding='utf-8'))
        assert (s['arm'], int(s['rep'])) not in arms
        arms[(s['arm'], int(s['rep']))] = s
    if (attempt / 'CRASH.json').is_file():
        crashes.append(json.loads((attempt / 'CRASH.json').read_text(encoding='utf-8')))
blocks = sorted({rep for _, rep in arms})
assert len(arms) == 20 and blocks == list(range(1, 11))
for k in blocks:
    assert arms[('ao', k)]['design_sha256'] == arms[('il', k)]['design_sha256']   # shared initial vectors

fixed = np.array([arms[('ao', k)]['validation_nse'] for k in blocks])
agent = np.array([arms[('il', k)]['validation_nse'] for k in blocks])
d = fixed - agent
lo, hi = block_bootstrap(d)
print('block  fixed-DDS  agent   difference  rejected agent proposals  agent calls')
for i, k in enumerate(blocks):
    b = arms[('il', k)]['backend']
    print(f'{k:5d}  {fixed[i]:.3f}      {agent[i]:.3f}   {d[i]:+.2e}   {b["n_rejected_proposals"]:3d}'
          f'                       {b["n_llm_calls"]}')
print(f'median validation NSE: fixed DDS {np.median(fixed):.3f}, continuing agent {np.median(agent):.3f}')
print(f'median paired difference {np.median(d):.3f} (full precision {np.median(d):.6f}); '
      f'95% block-bootstrap interval [{lo:.3f}, {hi:.3f}] ([{lo:.6f}, {hi:.6f}])')
print(f'non-inferiority margin {MARGIN}: lower bound {"exceeds" if lo > MARGIN else "does not exceed"} the margin')

analysis = json.loads((HERE / 'analysis_paired_blocks.json').read_text(encoding='utf-8'))
assert abs(analysis['primary']['median_d'] - np.median(d)) < 1e-12
assert np.allclose(analysis['primary']['pair_bootstrap95_ci_median_d'], [lo, hi])

print('\nincumbent calibration NSE at the declared checkpoints (fixed minus agent):')
for c in ['30', '60', '100', '150']:
    f = np.array([arms[('ao', k)]['checkpoints_best_cal_nse'][c] for k in blocks])
    a = np.array([arms[('il', k)]['checkpoints_best_cal_nse'][c] for k in blocks])
    dc = f - a
    clo, chi = block_bootstrap(dc)
    print(f'  {c:>3s} evaluations: medians {np.median(f):.3f} / {np.median(a):.3f}; median difference '
          f'{np.median(dc):.3f} [{clo:.3f}, {chi:.3f}]; agent led in {int((a > f).sum())} of 10 blocks')

calls = [arms[('il', k)]['backend']['n_llm_calls'] for k in blocks]
print(f'\nlanguage-model calls per retained agent block: {min(calls)}-{max(calls)}; '
      f'fixed DDS: {sum(1 for k in blocks if "n_llm_calls" in arms[("ao", k)]["backend"])} blocks with calls')
evals = sum(int(c['n_evaluations_before_crash']) for c in crashes)
kinds = sorted({c['error_type'] for c in crashes})
print(f'interrupted agent attempts: {len(crashes)} ({", ".join(kinds)}), {evals} evaluations excluded; '
      f'interrupted fixed-DDS attempts: {sum(c["arm"] == "ao" for c in crashes)}')
assert len(crashes) == 10 and evals == 487

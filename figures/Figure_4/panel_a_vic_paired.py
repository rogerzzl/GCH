"""Figure 4a: VIC fixed DDS versus continuing agent proposals in ten paired blocks.

Left: incumbent calibration NSE over 150 evaluations per arm. Middle: validation NSE of each arm's
calibration-selected vector. Right: paired differences (fixed minus agent), their median and the 95%
percentile interval from 10,000 bootstrap resamples of complete blocks (seed 0), with the -0.02 margin.
"""
from pathlib import Path
import sys
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'shared'))
from style import panel, axes_mm, finish, BLUE, ORANGE, INK, MUTED, LIGHT, GREY, ERROR
from matplotlib.lines import Line2D
from data import ROOT, load

MARGIN = -0.02                                         # prespecified non-inferiority margin
PUBLISHED = {'median': -2.99e-3, 'lower': -7.35e-3, 'upper': 2.34e-3}   # Section 3.3


def block_bootstrap(d, n=10000, seed=0):
    """95% percentile interval of the median paired difference, resampling complete blocks."""
    rng = np.random.RandomState(seed)
    idx = rng.randint(0, d.size, size=(n, d.size))
    medians = np.median(d[idx], axis=1)
    return float(np.percentile(medians, 2.5)), float(np.percentile(medians, 97.5))



traces = load('vic_searches.csv'); ends = load('vic_endpoints.csv')
assert len(traces) == 3000 and traces.groupby('run').size().eq(150).all()
W, H = 106, 92
fig = panel(W, H, 'a', 'VIC: fixed numerical search after formulation')
ax = axes_mm(fig, 13, 18, 41, 54)
hold = axes_mm(fig, 63, 18, 11, 54)
diff = axes_mm(fig, 86, 18, 18, 54)
colors = {'fixed_dds': BLUE, 'agent_in_loop': ORANGE}
styles = {'fixed_dds': '-', 'agent_in_loop': (0, (4, 2))}
for run, rows in traces.groupby('run', sort=False):
    ax.step(rows['evaluation'], rows['incumbent_calibration_nse'], where='post',
            color=colors[rows.iloc[0]['arm']], ls=styles[rows.iloc[0]['arm']], lw=.6, alpha=.66)
ax.set(xlim=(-3, 155), ylim=(.62, .946), xticks=[0, 50, 100, 150], yticks=[.65, .75, .85, .95],
       xlabel='Calibration evaluations', ylabel='Incumbent calibration NSE')
d = []
for block, rows in ends.groupby('block'):
    fixed = float(rows.loc[rows.arm == 'fixed_dds', 'holdout_nse'].iloc[0])
    agent = float(rows.loc[rows.arm == 'agent_in_loop', 'holdout_nse'].iloc[0])
    d.append(fixed - agent)
    hold.plot([0, 1], [fixed, agent], color=LIGHT, lw=.55, zorder=1)
    hold.scatter(0, fixed, s=12, color=BLUE, edgecolor='white', lw=.3, zorder=3)
    hold.scatter(1, agent, s=12, color=ORANGE, marker='s', edgecolor='white', lw=.3, zorder=3)
d = np.array(d)
assert len(d) == 10
MEDIAN = float(np.median(d))
CI_LO, CI_HI = block_bootstrap(d)
for key, value in zip(['median', 'lower', 'upper'], [MEDIAN, CI_LO, CI_HI]):
    assert abs(value - PUBLISHED[key]) < 5e-6, (key, value)
assert CI_LO > MARGIN   # fixed search meets the non-inferiority criterion
hold.set(xlim=(-.35, 1.35), ylim=(.861, .893), xticks=[0, 1], xticklabels=['Fixed', 'Agent'],
         yticks=[.87, .88, .89], ylabel='Validation NSE')
hold.tick_params(axis='x', length=0, pad=4)
# paired differences with the declared non-inferiority margin
diff.axhline(0, color=GREY, lw=.6, zorder=0)
diff.axhline(MARGIN, color=ERROR, lw=.8, ls=(0, (3, 2)), zorder=0)
jit = np.linspace(-.16, .16, len(d))
order = np.argsort(d)
diff.scatter(np.zeros(len(d)) + jit[np.argsort(order)] - .2, d, s=10, color=INK, alpha=.55,
             edgecolor='none', zorder=2)
diff.plot([.35, .35], [CI_LO, CI_HI], color=INK, lw=1.4, solid_capstyle='butt', zorder=3)
diff.scatter(.35, MEDIAN, s=24, marker='D', color=INK, edgecolor='white', lw=.4, zorder=4)
diff.set(xlim=(-.55, .7), ylim=(-.024, .016), yticks=[-.02, -.01, 0, .01],
         yticklabels=['−0.02', '−0.01', '0', '0.01'])
diff.set_xticks([-.2, .35], ['Blocks', 'Median'])
diff.tick_params(axis='x', length=0, pad=3, labelsize=6.5)
diff.set_ylabel('Fixed − agent validation NSE', labelpad=2)
diff.spines['bottom'].set_visible(False)
diff.text(.68, MARGIN + .0012, 'Margin', ha='right', va='bottom', fontsize=6.5, color=ERROR)
fig.legend(handles=[Line2D([], [], color=BLUE, lw=1.1, label='Fixed DDS'),
                    Line2D([], [], color=ORANGE, ls=styles['agent_in_loop'], lw=1.1, label='Continuing agent')],
           loc='center', bbox_to_anchor=(.44, 80.5 / H), ncol=2, columnspacing=1.8)
fig.text(13 / W, 3.0 / H, '10 paired blocks · 150 calibration evaluations per arm · shared starting vectors',
         fontsize=6.5, color=MUTED)
print('paired validation-NSE differences (fixed - agent):', np.round(d, 6).tolist())
print(f'median {MEDIAN:.6f}; 95% block-bootstrap interval [{CI_LO:.6f}, {CI_HI:.6f}]; margin {MARGIN}')
finish(fig, ROOT / 'output/panels/panel_a_vic_paired')

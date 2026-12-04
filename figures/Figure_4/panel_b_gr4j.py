"""Figure 4b: GR4J endpoints for 1990-1999.

Top: the 21 selected endpoints in NSE-KGE space, with the six matched KGE-to-NSE objective switches linked.
Bottom: the fifteen common-NSE endpoints (five formulations x three seeds) on a fine NSE axis.
"""
from pathlib import Path
import sys
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'shared'))
from style import panel, axes_mm, finish, TEAL, PURPLE, INK, MUTED, LIGHT, GREY
from matplotlib.lines import Line2D
from data import ROOT, load

ends = load('gr4j_endpoints.csv')
assert len(ends) == 21
W, H = 72, 92
fig = panel(W, H, 'b', 'GR4J: objective versus repetition')
top = axes_mm(fig, 13, 44, 56, 30)
low = axes_mm(fig, 13, 13, 56, 19)
colors = {'kge': PURPLE, 'nse': TEAL}; shapes = {'kge': 's', 'nse': 'o'}
for f in [1, 5]:
    for seed in range(3):
        o = ends.loc[ends.run == f'C{f}_seed{seed}'].iloc[0]
        t = ends.loc[ends.run == f'C{f}_seed{seed}_nse'].iloc[0]
        assert o.determining_objective == 'kge' and t.determining_objective == 'nse'
        top.plot([o.nse, t.nse], [o.kge, t.kge], color=GREY, lw=.6, zorder=1)
for obj in ['kge', 'nse']:
    s = ends.loc[ends.determining_objective == obj]
    top.scatter(s.nse, s.kge, s=16, marker=shapes[obj], facecolor=colors[obj], edgecolor=INK,
                linewidth=.45, zorder=3)
top.set(xlim=(.722, .806), ylim=(.768, .866), xticks=[.74, .76, .78, .80], yticks=[.78, .82, .86],
        xlabel='NSE', ylabel='KGE')
top.text(.766, .852, '6 KGE-objective\nendpoints', fontsize=6.5, color=PURPLE, va='top', linespacing=1.0)
top.text(.792, .773, '15 NSE-objective\nendpoints', fontsize=6.5, color=TEAL, ha='right', va='bottom',
         linespacing=1.0)
nse = ends.loc[ends.determining_objective == 'nse'].copy()
assert len(nse) == 15
rng = nse.nse.max() - nse.nse.min()
assert abs(rng - 9.22e-4) < 5e-7, rng
seed_marker = {0: 'o', 1: '^', 2: 'D'}
for _, r in nse.iterrows():
    y = 6 - int(r.formulation)
    low.scatter(r.nse, y + (int(r.seed) - 1) * .22, s=10, marker='o', facecolor=TEAL, edgecolor=INK,
                linewidth=.35, zorder=3)
low.axvspan(nse.nse.min(), nse.nse.max(), color=LIGHT, alpha=.45, zorder=0, lw=0)
low.set(xlim=(.7976, .7992), ylim=(.4, 5.6), yticks=[5, 4, 3, 2, 1],
        yticklabels=['C1*', 'C2', 'C3', 'C4', 'C5*'], xticks=[.7980, .7985, .7990])
low.set_xticklabels(['0.7980', '0.7985', '0.7990'])
low.set_xlabel('NSE, common-NSE endpoints')
low.tick_params(axis='y', length=0, pad=2, labelsize=6.5)
low.text(.79766, 4.3, f'Range\n{rng*1e4:.2f}' + r'$\times10^{-4}$', fontsize=6.5, color=MUTED, ha='left', va='center',
         linespacing=1.0)
fig.legend(handles=[Line2D([], [], color=PURPLE, marker='s', lw=0, ms=3.6, mec=INK, mew=.4, label='KGE objective'),
                    Line2D([], [], color=TEAL, marker='o', lw=0, ms=3.6, mec=INK, mew=.4, label='NSE objective'),
                    Line2D([], [], color=GREY, lw=.8, label='Matched switch')],
           loc='center', bbox_to_anchor=(.53, 82.0 / H), ncol=3, columnspacing=.7, handletextpad=.25,
           fontsize=6.5)
fig.text(13 / W, 3.0 / H, '* objective switched from KGE · 1990–1999 full window', fontsize=6.5, color=MUTED)
finish(fig, ROOT / 'output/panels/panel_b_gr4j')

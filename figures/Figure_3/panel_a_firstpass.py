"""Figure 3a: first-pass execution of the fifteen independently generated FSM2 specifications.

Each cell is one generated specification; specifications rejected before search receive no score.
Error flags come from the first-pass validation messages (V3, V5) and the prescribed unit-repair plans
recorded in source_data/authors.csv.
"""
from common import *
import json

W, H = 180, 47
TAG = {'T': ('#F3D9D4', ERROR), 'U': ('#F1E3CC', '#9A6A2E'), 'P': ('#E4E1EC', '#5F5880')}


def flags(row):
    fails = str(row.failures) if isinstance(row.failures, str) else ''
    plan = json.loads(row.repair_plan)
    out = []
    if 'V5' in fails:
        out.append('T')            # requested target not exposed by the runner (SWE vs snw)
    if plan.get('unit_fix'):
        out.append('U')            # albedo/compaction timescales authored in hours, interface in seconds
    if 'V3' in fails:
        out.append('P')            # parameter outside the supplied FSM2 interface (bstb)
    return out


def tag(ax, x, y, f):
    fc, ec = TAG[f]
    ax.text(x, y, f, ha='center', va='center', fontsize=6.5, color=ec, fontweight='bold',
            bbox=dict(boxstyle='round,pad=0.2', fc=fc, ec='none'))


def main():
    _, _, authors = inputs()
    assert len(authors) == 15
    fig = panel(W, H, 'a', 'First-pass execution of fifteen independently generated specifications')
    top = H - 8
    ax = axes_mm(fig, 0, 0, W, top)
    ax.set_xlim(0, W); ax.set_ylim(0, top); ax.axis('off')
    names = {'K': 'Structured KI', 'R': 'Raw documentation', 'M': 'Model name only'}
    rows = {'K': 29.0, 'R': 20.0, 'M': 11.0}
    # marker legend
    ax.scatter(41, 36.2, s=26, color=GREY, edgecolors='white', linewidths=.4)
    ax.text(43.5, 36.2, 'Executed', ha='left', va='center', fontsize=7, color=MUTED)
    ax.scatter(63, 36.2, s=26, marker='x', color=ERROR, linewidths=1.2)
    ax.text(65.5, 36.2, 'Rejected before search (no score)', ha='left', va='center', fontsize=7, color=MUTED)
    executed_count = {}
    for c, y in rows.items():
        ax.text(2, y, names[c], ha='left', va='center', fontsize=7.5, color=CONDITION[c])
        sub = authors[authors.condition == c].sort_values('author')
        n_ok = 0
        for j, (_, r) in enumerate(sub.iterrows()):
            x = 40 + j * 22.6
            ax.text(x - 3.0, y, r.author, ha='right', va='center', fontsize=7, color=INK)
            if bool(r.first_pass_executable):
                n_ok += 1
                ax.scatter(x, y, s=36, color=CONDITION[c], edgecolors='white', linewidths=.4, zorder=3)
            else:
                ax.scatter(x, y, s=36, marker='x', color=ERROR, linewidths=1.3, zorder=3)
            for k, f in enumerate(flags(r)):
                tag(ax, x + 3.9 + k * 4.1, y, f)
        executed_count[c] = n_ok
        ax.text(153, y, f'{n_ok}/5', ha='left', va='center', fontsize=8.5, fontweight='bold',
                color=CONDITION[c])
        ax.text(162.5, y, 'executed', ha='left', va='center', fontsize=7, color=MUTED)
    assert executed_count == {'K': 5, 'R': 3, 'M': 0}, executed_count
    # error legend (footnote line)
    y0 = 2.6
    ax.text(2, y0, 'Detected errors:', ha='left', va='center', fontsize=7, color=MUTED)
    items = [('T', 'target not exposed by the runner'), ('U', 'timescales in hours where seconds were required'),
             ('P', 'parameter outside the interface')]
    xs = [27.5, 72.5, 136.5]
    for (f, label), xx in zip(items, xs):
        tag(ax, xx, y0, f)
        ax.text(xx + 2.6, y0, label, ha='left', va='center', fontsize=7, color=MUTED)
    return finish(fig, HERE / 'output/panels/panel_a_firstpass')


if __name__ == '__main__':
    main()

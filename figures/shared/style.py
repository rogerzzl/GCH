"""Shared print geometry and visual style for the panel-based figures (Figures 3 and 4)."""
from pathlib import Path
import json
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

MM = 1 / 25.4
INK = '#222222'
MUTED = '#62676A'
GREY = '#92999C'
LIGHT = '#D8DCDE'
PALE = '#F2F3F3'
BLUE = '#397CA8'
ORANGE = '#C28C52'
PURPLE = '#88819D'
TEAL = '#438F89'
ERROR = '#BB503F'
CONDITION = {'K': BLUE, 'R': ORANGE, 'M': PURPLE}
SIZES = (8, 7, 6.5)


def setup():
    base, secondary, tick = SIZES
    matplotlib.rcParams.update({
        'font.family': 'sans-serif', 'font.sans-serif': ['Arial', 'DejaVu Sans'],
        'font.size': base, 'axes.labelsize': base, 'axes.titlesize': base,
        'legend.fontsize': secondary, 'xtick.labelsize': tick, 'ytick.labelsize': tick,
        'axes.linewidth': 0.6, 'xtick.direction': 'out', 'ytick.direction': 'out',
        'xtick.major.size': 3, 'ytick.major.size': 3, 'xtick.major.width': 0.6, 'ytick.major.width': 0.6,
        'axes.spines.top': False, 'axes.spines.right': False,
        'axes.spines.left': True, 'axes.spines.bottom': True,
        'axes.grid': False, 'legend.frameon': False,
        'axes.titleweight': 'normal', 'axes.titlelocation': 'left', 'axes.labelweight': 'normal',
        'lines.linewidth': 1.2, 'patch.linewidth': 0.6, 'pdf.fonttype': 42, 'ps.fonttype': 42,
        'text.color': INK, 'axes.labelcolor': INK, 'xtick.color': INK, 'ytick.color': INK,
        'axes.edgecolor': INK, 'svg.fonttype': 'none', 'figure.facecolor': 'white',
        'savefig.facecolor': 'white', 'savefig.bbox': None, 'axes.labelpad': 3, 'axes.titlepad': 5,
        'legend.handlelength': 1.3, 'legend.handletextpad': .5, 'figure.dpi': 180, 'savefig.dpi': 450})


def panel(width_mm, height_mm, letter, title):
    setup()
    fig = plt.figure(figsize=(width_mm * MM, height_mm * MM))
    fig.text(1 / width_mm, 1 - 2 / height_mm, letter, fontsize=9, weight='bold', va='top')
    if title:
        fig.text(7 / width_mm, 1 - 2 / height_mm, title, fontsize=8, va='top')
    return fig


def axes_mm(fig, x, y, w, h):
    width, height = fig.get_size_inches() * 25.4
    return fig.add_axes([x / width, y / height, w / width, h / height])


def visible_texts(fig):
    ts = list(fig.texts)
    for ax in fig.axes:
        if not ax.get_visible():
            continue
        ts += list(ax.texts)
        if ax.axison:
            ts += [ax.title, ax._left_title, ax._right_title]
            if ax.xaxis.get_visible():
                ts += [ax.xaxis.label] + ax.get_xticklabels()
            if ax.yaxis.get_visible():
                ts += [ax.yaxis.label] + ax.get_yticklabels()
        legend = ax.get_legend()
        if legend:
            ts += list(legend.get_texts())
    for legend in fig.legends:
        ts += list(legend.get_texts())
    return list(dict.fromkeys(t for t in ts if t.get_visible() and t.get_text().strip()))


def finish(fig, path):
    """Save a panel at true print size (PDF, SVG and 450-dpi PNG) with a layout check file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    texts = [(t, t.get_window_extent(renderer)) for t in visible_texts(fig)]
    overlaps = []
    for i, (a, ba) in enumerate(texts):
        for b, bb in texts[i + 1:]:
            if ba.overlaps(bb):
                overlaps.append([a.get_text(), b.get_text()])
    outside = [t.get_text() for t, b in texts
               if b.x0 < -.5 or b.y0 < -.5 or b.x1 > fig.bbox.width + .5 or b.y1 > fig.bbox.height + .5]
    spines = []
    for ax in fig.axes:
        if not ax.get_visible() or not ax.axison:
            continue
        ticks = set(ax.get_xticklabels() + ax.get_yticklabels())
        for s in ax.spines.values():
            if not s.get_visible():
                continue
            box = s.get_window_extent(renderer)
            for t, bt in texts:
                if t not in ticks and bt.overlaps(box):
                    spines.append(t.get_text())
    for suffix in ['pdf', 'svg', 'png']:
        fig.savefig(path.with_suffix('.' + suffix), dpi=450, bbox_inches=None)
    result = {'text_overlaps': overlaps, 'text_outside_page': outside, 'text_spine_overlaps': spines,
              'dimensions_mm': (fig.get_size_inches() * 25.4).tolist(),
              'minimum_font_pt': min(t.get_fontsize() for t, _ in texts),
              'text_count': len(texts)}
    path.with_suffix('.qa.json').write_text(json.dumps(result, indent=2) + '\n')
    plt.close(fig)
    return result

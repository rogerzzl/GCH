"""Figure 2: component assessment across six model families.

Reads source_data/component_assessment.json and, when the experiment records are present, checks every
plotted component against experiments/1_six_families/<case>/records/rerun_conv_report.json.
Usage: python make_figure_2.py   ->  output/Figure_2.{pdf,svg,png}
"""
from __future__ import annotations
import json, os, sys
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.ticker import FormatStrFormatter
import numpy as np

HERE = Path(__file__).resolve().parent
SOURCE = HERE / "source_data" / "component_assessment.json"
RECORD = HERE.parents[1] / "experiments" / "1_six_families"
if not RECORD.is_dir():
    RECORD = None
OUT = HERE / "output"
OUT.mkdir(exist_ok=True)

BLUE, GRAY, INK = "#0072B2", "#8B9298", "#24333D"
plt.rcParams.update({
    "font.family": "sans-serif", "font.sans-serif": ["Arial", "DejaVu Sans"],
    "font.size": 8.5, "axes.labelsize": 8.5, "axes.titlesize": 9,
    "xtick.labelsize": 8, "ytick.labelsize": 8, "legend.fontsize": 8,
    "text.color": INK, "axes.labelcolor": INK, "axes.edgecolor": "#77828A",
    "xtick.color": INK, "ytick.color": INK, "axes.linewidth": .65, "lines.linewidth": 1,
    "pdf.fonttype": 42, "ps.fonttype": 42, "svg.fonttype": "none",
    "savefig.facecolor": "white", "figure.facecolor": "white",
})

LABELS = {
    "01_WOFOST": ["Yield NRMSE", "Biomass NRMSE"],
    "02_HBV": ["Q: 1 − NSE", "Q: |PBIAS| / 100", "SWE: |PBIAS| / 100", "SWE: 1 − NSE",
               "SWE timing: |mean bias| / 30 d"],
    "03_SUMMA": ["Q: 1 − NSE", "Q: |PBIAS| / 100", "SWE: 1 − NSE", "SWE: |PBIAS| / 100"],
    "04_VIC": ["Q: 1 − NSE", "Q: |PBIAS| / 100", "ET: 1 − NSE", "ET: |PBIAS| / 100"],
    "05_MODFLOW6": ["Flow: 1 − NSE", "Flow: |PBIAS| / 100", "Baseflow: 1 − NSE", "Baseflow: |PBIAS| / 100"],
    "06_CRHM": ["Q: |PBIAS| / 100", "Q: 1 − NSE", "SWE: |PBIAS| / 100", "SWE: 1 − NSE"],
}
FALLBACK = 0.30   # holdout.py default mag_backstop, applied when no stored ceiling gates a magnitude objective

data = json.loads(SOURCE.read_text(encoding="utf-8"))
fig, axes = plt.subplots(3, 2, figsize=(7.2, 7.35))
fig.subplots_adjust(left=.215, right=.975, bottom=.205, top=.915, hspace=.58, wspace=.86)
total_ok = total_n = full = 0
no_ceiling = []
for ax, (key, family), letter in zip(axes.flat, data["six_family"].items(), "abcdef"):
    comps = family["components"]
    if RECORD is not None:
        report = json.loads((RECORD / key / "records" / "rerun_conv_report.json").read_text(encoding="utf-8"))
        assert [c["objective"] for c in comps] == report["objectives"], key
        assert comps == report["holdout"]["per_objective"], key
    assert len(comps) == len(LABELS[key])
    n = len(comps)
    ok = sum(c["ok"] for c in comps)
    assert ok == family["accepted_components"]
    total_ok += ok; total_n += n; full += int(ok == n)
    labels = []
    for i, c in enumerate(comps):
        y = n - i - 1
        is_mag = c["objective"].endswith("magnitude_accuracy")
        has_ceiling = "band_ceiling" in c
        has_fallback = (not has_ceiling) and is_mag
        lab = LABELS[key][i]
        if not has_ceiling and not has_fallback:
            lab += " †"; no_ceiling.append((key, c["objective"], c["ok"]))
        labels.append(lab)
        val, base, cal = c["holdout_loss"], c["baseline_holdout_loss"], c["calibration_loss"]
        if i % 2 == 0:
            ax.axhspan(y - .41, y + .41, color="#F4F6F7", zorder=-2)
        ax.plot([base, val], [y, y], color="#ABB3B9", lw=1.1, zorder=1)
        ax.scatter(base, y, marker="s", s=47, facecolor="white", edgecolor=GRAY, linewidth=1, zorder=2)
        ax.scatter(cal, y + .15, marker="^", s=24, facecolor="#84BBDC", edgecolor="white", linewidth=.4, zorder=3)
        ax.scatter(val, y, marker="o", s=28, facecolor=BLUE if c["ok"] else "white", edgecolor=BLUE,
                   linewidth=1.1, zorder=4)
        if has_ceiling:
            ax.plot([c["band_ceiling"]] * 2, [y - .29, y + .29], color=INK, lw=1, zorder=2)
        if has_fallback:
            for lo, hi in ((-.29, -.1), (.1, .29)):
                ax.plot([FALLBACK] * 2, [y + lo, y + hi], color=INK, lw=1, zorder=2)
    name = key.split("_", 1)[1].replace("MODFLOW6", "MODFLOW 6")
    ax.set_title(f"{letter}  {name} · {ok}/{n} accepted", loc="left", fontweight="bold", pad=10)
    ax.set(yticks=np.arange(n)[::-1], yticklabels=labels, ylim=(-.6, n - .35), xlim=(-.025, 1.4),
           xticks=[0, .5, 1])
    ax.tick_params(axis="y", length=0, pad=5, labelsize=8)
    ax.xaxis.set_major_formatter(FormatStrFormatter('%g'))
    if letter in "ef":
        ax.set_xlabel("Loss (lower is better)")
    if key == "05_MODFLOW6":
        ax.text(0, 1.02, "Duration curves at 19 exceedance probabilities", transform=ax.transAxes,
                fontsize=7.4, color=GRAY)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.tick_params(length=3, width=.65)
    ax.grid(axis="x", color="#E5E9EC", lw=.55, zorder=0)
    ax.set_axisbelow(True)

assert (total_ok, total_n, full) == (16, 23, 1), (total_ok, total_n, full)
fig.text(.5, .975, "Six workflows completed  ·  16 of 23 components accepted  ·  all components accepted only for MODFLOW 6",
         ha="center", va="top", fontsize=8.3, color=INK)
legend = [
    Line2D([], [], marker="s", color=GRAY, markerfacecolor="white", linestyle="none", markersize=6, label="Validation baseline (defaults)"),
    Line2D([], [], marker="^", color="#84BBDC", linestyle="none", markersize=5, label="Selected parameters: calibration"),
    Line2D([], [], marker="o", color=BLUE, markerfacecolor=BLUE, linestyle="none", markersize=5, label="Selected parameters: validation, accepted"),
    Line2D([], [], marker="o", color=BLUE, markerfacecolor="white", linestyle="none", markersize=5, label="Selected parameters: validation, not accepted"),
    Line2D([], [], marker="|", color=INK, linestyle="none", markersize=10, label="Stored loss ceiling"),
    Line2D([], [], color=INK, ls="--", label="Magnitude fallback (0.30)"),
]
fig.legend(handles=legend, loc="lower center", bbox_to_anchor=(.5, .052), ncol=2, frameon=False,
           columnspacing=2.2, handletextpad=.6, labelspacing=.6)
fig.text(.5, .031, "† No stored ceiling or fallback; judged by finite losses, correlation (NSE components) and baseline rules.",
         ha="center", fontsize=7.5, color=GRAY)
fig.text(.5, .012, "Validation data informed parameter selection; values are single selected runs, not independent replicates.",
         ha="center", fontsize=7.5, color=GRAY)
for ext in ("png", "pdf", "svg"):
    fig.savefig(OUT / f"Figure_2.{ext}", dpi=450 if ext == "png" else 300)
print(json.dumps({"accepted": total_ok, "components": total_n, "fully_accepted": full,
                  "no_ceiling_or_fallback": no_ceiling}, indent=1))

"""Plots for decomposition_evaluations.csv (one row per validated split, written by page 2).

    # every use case under data/, plus all of them combined in data/Congregated Results/
    .venv/bin/python scripts/plot_evaluations.py --all data

    # one or more CSVs pooled into one set of plots
    .venv/bin/python scripts/plot_evaluations.py data/VALU3S_Use_Case_6/decomposition_evaluations.csv -o plots/

Needs the plotting extra: pip install -e ".[plots]".

How rows are read
  - A requirement validated more than once counts once: its latest row.
  - Outcome of a validation: passed (every check of every tool PASS), failed (some check FAIL:
    the split is wrong), inconclusive (no FAIL, but some tool couldn't decide -- timed out or
    errored). Inconclusive is not a failure of the split.
  - Per tool, a validation is "decided" (all its checks PASS/FAIL), "timed out" (hit the
    tool's time limit: the time is a lower bound, not a measurement) or "tool error" (the tool
    couldn't run on the formula, e.g. SPIN can't parse bounded operators like G[0,700]; the
    time says nothing). Regression fits use decided runs only.
  - Complexity is the original requirement's AST size of the form each tool checks: nuXmv the
    pt form, Spot and SPIN the ft form (--metric operator switches to the operator score).

Per use case (plots/ next to each CSV), and pooled (data/Congregated Results/):
  time_vs_complexity.png        total validation time vs complexity, by outcome
  time_per_tool_regression.png  each tool's time vs complexity, log scale, with linear and
                                exponential fits over decided runs
  tool_outcomes.png             per tool: decided / timed out / tool error
  time_breakdown.png            mean seconds per tool, soundness vs semantic spread
  complexity_drop_averages.png  original vs mean sub-part vs sum of sub-parts
  complexity_drop_per_requirement.png   original and each part, per requirement
  regression_summary.csv        the fitted numbers
Pooled only:
  outcomes_per_use_case.png     passed / failed / inconclusive per use case
  complexity_per_use_case.png   distribution of original AST size per use case
  complexity_drop_per_use_case.png   mean original vs mean sub-part, per use case
  time_per_tool_regression_2.0.png  per-tool time vs complexity, compact layout (combined only)
  timeouts_vs_complexity.png    share of validations where each tool timed out, by complexity
  use_case_summary.csv          one line of key numbers per use case"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

# Reference palette (light mode). Tools take categorical slots 1-3, which validate all-pairs
# (scatter-safe). Outcomes use the status steps; red/green is not CVD-safe on its own (deutan
# dE 4.0), so every outcome also has its own marker shape and a text label in the legend.
INK, INK_2, GRID = "#191919", "#666666", "#e7e7e7"
TOOLS = ("nuXmv", "Spot", "SPIN")
TOOL_COLORS = {"nuXmv": "#257de0", "Spot": "#f47230", "SPIN": "#00b894"}
TOOL_FORM = {"nuXmv": "pt", "Spot": "ft", "SPIN": "ft"}
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600"]
OUTCOMES = {  # key: (label, color, marker)
    "passed": ("All checks passed", "#0aac23", "o"),
    "failed": ("Failed (split is wrong)", "#dc3c3d", "X"),
    "inconclusive": ("Inconclusive (a tool timed out or errored)", "#9c9c9c", "^"),
}
TOOL_STATES = {  # key: (label, color)
    "decided": ("Decided", "#0aac23"),
    "timeout": ("Timed out", "#f18a59"),
    "error": ("Tool error", "#9c9c9c"),
}
COMBINED_DIR = "Congregated Results"
MIN_SECONDS = 1e-3  # log axes: a fast-path 0.0 s is drawn at 1 ms

plt.rcParams.update({
    "font.size": 10, "axes.edgecolor": GRID, "axes.labelcolor": INK_2, "axes.titlecolor": INK,
    "axes.titlesize": 11, "xtick.color": INK_2, "ytick.color": INK_2, "axes.grid": True,
    "grid.color": GRID, "grid.linewidth": 0.8, "axes.axisbelow": True, "legend.frameon": False,
    "axes.spines.top": False, "axes.spines.right": False, "lines.linewidth": 2,
    "savefig.facecolor": "white", "figure.facecolor": "white",
})


# -- loading -------------------------------------------------------------------------------

def _num(value: str | None) -> float | None:
    try:
        x = float(value)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) else x


def _nums(cell: str | None) -> list[float | None]:
    return [_num(v) for v in (cell or "").split()]


def _statuses(row: dict, tool: str) -> list[str]:
    cells = [row.get(f"soundness_{tool.lower()}", ""), row.get(f"semantic_spread_{tool.lower()}", "")]
    return [c.split(" ")[0].strip().upper() for c in cells if c and c.strip()]


def _classify(row: dict) -> None:
    timeouts = (row.get("timeouts") or "").split()
    for tool in TOOLS:
        statuses = _statuses(row, tool)
        if any(t.endswith(f":{tool}") for t in timeouts):
            row[f"state_{tool}"] = "timeout"
        elif any(s not in ("PASS", "FAIL") for s in statuses) or not statuses:
            row[f"state_{tool}"] = "error"
        else:
            row[f"state_{tool}"] = "decided"
    every = [s for tool in TOOLS for s in _statuses(row, tool)]
    if (row.get("all_checks_passed") or "").strip() == "True":
        row["outcome"] = "passed"
    elif "FAIL" in every:
        row["outcome"] = "failed"
    else:
        row["outcome"] = "inconclusive"


def load(paths: list[Path]) -> list[dict]:
    """Rows of every CSV, the latest per (use case, requirement), classified."""
    latest: dict[tuple[str, str], dict] = {}
    for path in paths:
        with path.open(newline="") as handle:
            for row in csv.DictReader(handle):
                row["requirement_id"] = " ".join((row.get("requirement_id") or "").split())
                row["use_case"] = row.get("use_case") or path.parent.name
                key = (row["use_case"], row["requirement_id"])
                if key not in latest or row.get("timestamp", "") >= latest[key].get("timestamp", ""):
                    latest[key] = row
    rows = list(latest.values())
    for row in rows:
        _classify(row)
    return rows


def timed(rows: list[dict]) -> list[dict]:
    return [r for r in rows if _num(r.get("evaluation_seconds")) is not None]


def complexity_column(metric: str, form: str) -> str:
    return f"original_complexity_{form}" if metric == "operator" else f"original_ast_size_{form}"


def metric_label(metric: str, form: str) -> str:
    return f"{'operator score' if metric == 'operator' else 'AST size'} ({form})"


def tool_seconds(row: dict, tool: str) -> float | None:
    sound = _num(row.get(f"soundness_seconds_{tool.lower()}"))
    spread = _num(row.get(f"semantic_spread_seconds_{tool.lower()}"))
    if sound is None:
        return None
    return sound + (spread or 0.0)


def timeout_limit(rows: list[dict], tool: str) -> float | None:
    limits = [_num(r.get(f"timeout_seconds_{tool.lower()}") or r.get("timeout_seconds")) for r in rows]
    limits = [x for x in limits if x is not None]
    return max(limits) if limits else None


# -- regression ----------------------------------------------------------------------------

def _r2(y: np.ndarray, fitted: np.ndarray) -> float | None:
    ss_tot = float(((y - y.mean()) ** 2).sum())
    return None if ss_tot == 0 else 1 - float(((y - fitted) ** 2).sum()) / ss_tot


def fit(x: list[float], y: list[float]) -> dict:
    """Least-squares linear (t = a + b*x) and exponential (t = a*e^(b*x), fitted as a line on
    log t) models. Fits need at least 3 points over at least 2 distinct x values; with exactly
    2 distinct x values every 2-parameter model passes through the two group means, so the R^2
    only says how tight each group is, not that the curve's shape is right."""
    xa, ya = np.asarray(x, float), np.asarray(y, float)
    out = {"n": len(xa), "distinct_x": len(set(x)), "linear": None, "exponential": None}
    if out["n"] < 3 or out["distinct_x"] < 2:
        return out
    b, a = np.polyfit(xa, ya, 1)
    out["linear"] = {"a": a, "b": b, "r2": _r2(ya, a + b * xa)}
    positive = ya > 0
    if positive.sum() >= 3 and len(set(xa[positive])) >= 2:
        logy = np.log(ya[positive])
        bl, al = np.polyfit(xa[positive], logy, 1)
        # R^2 of the exponential model is measured on log time -- the scale it was fitted on
        # (on raw seconds a few large times dominate and R^2 can go below zero).
        out["exponential"] = {
            "a": float(np.exp(al)), "b": bl, "r2": _r2(logy, al + bl * xa[positive]),
            "doubling": (math.log(2) / bl) if bl > 0 else None, "n": int(positive.sum()),
        }
    return out


def _fit_caption(f: dict, excluded: str = "") -> str:
    parts = [f"fit on n={f['n']} decided, {f['distinct_x']} distinct x"]
    if excluded:
        parts.append(excluded)
    if f["linear"]:
        r2 = f["linear"]["r2"]
        parts.append(f"linear R²={r2:.2f}" if r2 is not None else "linear R²=n/a")
    if f["exponential"]:
        e = f["exponential"]
        r2 = e["r2"]
        if r2 is None or r2 < 0.1:
            parts.append(f"exp R²={'n/a' if r2 is None else f'{r2:.2f}'} (on log time): no clear trend")
        else:
            dbl = f", time doubles every {e['doubling']:.0f} nodes" if e["doubling"] else ""
            parts.append(f"exp R²={r2:.2f} (on log time){dbl}")
    if f["distinct_x"] == 2:
        parts.append("only 2 x levels: fit = line through 2 group means")
    if f["n"] < 3 or f["distinct_x"] < 2:
        parts.append("too few points for a fit")
    return "\n".join(parts)


def _draw_fits(ax, f: dict, x: list[float], color: str) -> None:
    if not f["linear"]:
        return
    xs = np.linspace(min(x), max(x), 200)
    # Only the exponential model is drawn: on the log time axes it is a straight line, while a
    # linear fit bends and dives toward zero there. The linear R² stays in the caption.
    if f["exponential"]:
        e = f["exponential"]
        ax.plot(xs, e["a"] * np.exp(e["b"] * xs), color=color, linewidth=1.5)


def _jitter(x: list[float], spread: float) -> np.ndarray:
    """Spreads points that share an x value sideways (seeded, so plots are reproducible)."""
    rng = np.random.default_rng(0)
    return np.asarray(x, float) + rng.uniform(-spread, spread, len(x))


def _plain_log_axis(axis) -> None:
    from matplotlib.ticker import LogLocator, NullFormatter, ScalarFormatter
    axis.set_major_locator(LogLocator(base=10, subs=(1.0, 2.0, 5.0)))
    axis.set_major_formatter(ScalarFormatter())
    axis.set_minor_formatter(NullFormatter())


def _save(fig, out: Path, name: str) -> None:
    fig.savefig(out / name, dpi=200)
    plt.close(fig)


# -- time plots ----------------------------------------------------------------------------

def plot_time_vs_complexity(rows, metric, form, out: Path, title_suffix: str = "") -> dict | None:
    col = complexity_column(metric, form)
    data = [(_num(r.get(col)), _num(r["evaluation_seconds"]), r) for r in timed(rows)]
    data = [(x, y, r) for x, y, r in data if x is not None]
    if not data:
        return None
    xs = [d[0] for d in data]
    span = (max(xs) - min(xs)) or 1.0
    jx = _jitter(xs, span * 0.012)

    # Total time is only a measurement when no tool was cut off.
    clean = [(x, y) for x, y, r in data if not (r.get("timeouts") or "").strip() and y > 0]
    f = fit([c[0] for c in clean], [c[1] for c in clean])

    fig, ax = plt.subplots(figsize=(8, 5))
    _draw_fits(ax, f, [c[0] for c in clean] or xs, INK_2)
    for key, (label, color, marker) in OUTCOMES.items():
        idx = [i for i, d in enumerate(data) if d[2]["outcome"] == key]
        if idx:
            ax.scatter(jx[idx], [max(data[i][1], MIN_SECONDS) for i in idx], s=60, color=color, marker=marker,
                       edgecolor="white", linewidth=1.2, zorder=3, label=f"{label} ({len(idx)})")
    ax.set_yscale("log")
    ax.set_xlabel(f"Original requirement complexity: {metric_label(metric, form)}")
    ax.set_ylabel("Validation time, all tools (s, log scale)")
    ax.set_title(f"Time to validate a decomposition vs. complexity{title_suffix}", loc="left", pad=48)
    excluded = len(data) - len(clean)
    handles, labels = ax.get_legend_handles_labels()
    handles += [plt.Line2D([], [], color=INK_2)]
    labels += ["exponential fit (runs without a timeout)"]
    ax.legend(handles, labels, loc="lower left", bbox_to_anchor=(0, 1.0), ncol=2, fontsize=8)
    ax.text(0.99, 0.02, _fit_caption(f, f"{excluded} with a timeout left out of the fit" if excluded else ""),
            transform=ax.transAxes, ha="right", va="bottom", fontsize=8, color=INK_2)
    fig.tight_layout()
    _save(fig, out, "time_vs_complexity.png")
    return f


def plot_tool_regression(rows, metric, out: Path, title_suffix: str = "") -> dict[str, dict]:
    fits = {}
    fig, axes = plt.subplots(1, 3, figsize=(13, 4.8))
    rows = timed(rows)
    for ax, tool in zip(axes, TOOLS):
        form = TOOL_FORM[tool]
        col = complexity_column(metric, form)
        pts = [(_num(r.get(col)), tool_seconds(r, tool), r[f"state_{tool}"]) for r in rows]
        pts = [p for p in pts if p[0] is not None and p[1] is not None]
        ax.set_title(f"{tool} (checks the {form} form)", loc="left")
        ax.set_xlabel(f"Original {metric_label(metric, form)}")
        if not pts:
            ax.text(0.5, 0.5, "no timed rows", transform=ax.transAxes, ha="center", color=INK_2)
            continue
        decided = [(x, y) for x, y, s in pts if s == "decided" and y > 0]
        f = fits[tool] = fit([d[0] for d in decided], [d[1] for d in decided])
        _draw_fits(ax, f, [d[0] for d in decided] or [p[0] for p in pts], TOOL_COLORS[tool])
        xs = [p[0] for p in pts]
        jx = _jitter(xs, ((max(xs) - min(xs)) or 1.0) * 0.012)
        for state, marker, face in (("decided", "o", TOOL_COLORS[tool]), ("timeout", "^", "white")):
            idx = [i for i, p in enumerate(pts) if p[2] == state]
            if idx:
                ax.scatter(jx[idx], [max(pts[i][1], MIN_SECONDS) for i in idx], s=55, marker=marker,
                           facecolor=face, edgecolor=TOOL_COLORS[tool], linewidth=1.5, zorder=3)
        limit = timeout_limit(rows, tool)
        if limit:
            ax.axhline(limit, color=INK_2, linestyle=":", linewidth=1)
            ax.text(ax.get_xlim()[0], limit, f" limit {limit:g} s per check", va="bottom", fontsize=7, color=INK_2)
        n_timeout = sum(p[2] == "timeout" for p in pts)
        n_error = sum(p[2] == "error" for p in pts)
        excluded = ", ".join(x for x in (f"{n_timeout} timed out" if n_timeout else "",
                                         f"{n_error} tool error (not drawn)" if n_error else "") if x)
        ax.text(0.02, 0.98, _fit_caption(f, excluded), transform=ax.transAxes, ha="left", va="top",
                fontsize=7.5, color=INK_2)
        ax.set_yscale("log")
        ymin = min(max(p[1], MIN_SECONDS) for p in pts if p[2] != "error") if any(p[2] != "error" for p in pts) else MIN_SECONDS
        ax.set_ylim(ymin / 2, max(max(p[1] for p in pts), limit or 0) * 40)
    axes[0].set_ylabel("Seconds, soundness + semantic spread (log)")
    handles = [plt.Line2D([], [], color=INK_2, label="exponential fit (decided runs)"),
               plt.Line2D([], [], color=INK_2, marker="o", linestyle="", label="decided"),
               plt.Line2D([], [], color=INK_2, marker="^", markerfacecolor="white", linestyle="",
                          label="timed out (time is a lower bound)")]
    fig.legend(handles=handles, loc="upper right", ncol=3, fontsize=8)
    fig.suptitle(f"Model-checker time vs. complexity, per tool{title_suffix}", x=0.01, ha="left",
                 color=INK, fontsize=12)
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    _save(fig, out, "time_per_tool_regression.png")
    return fits


def _darker(color: str, factor: float = 0.6) -> tuple:
    from matplotlib.colors import to_rgb
    return tuple(c * factor for c in to_rgb(color))


def _gaps(xs: list[float], share: float = 0.10, min_nodes: float = 30) -> list[tuple[float, float]]:
    """Empty x ranges worth squeezing, as (last x before, first x after): widest first, each must
    exceed both min_nodes and `share` of the axis span left after the earlier squeezes."""
    ux = sorted(set(xs))
    span = (ux[-1] - ux[0]) or 1.0
    kept = []
    for a, b in sorted(zip(ux, ux[1:]), key=lambda g: g[0] - g[1]):
        if b - a > max(min_nodes, share * span):
            kept.append((a, b))
            span -= (b - a)
    return sorted(kept)


def _compress_gaps(ax, xs: list[float]) -> list[tuple[float, float]]:
    """Squeezes each wide empty x range to a narrow band (marked // on the axis), giving the
    clustered data more room. Returns the squeezed ranges in data units."""
    from matplotlib.transforms import blended_transform_factory
    gaps = _gaps(xs)
    if not gaps:
        return []
    span = (max(xs) - min(xs)) or 1.0
    pad, width = 0.03 * span, 0.04 * span
    squeezed = [(a + pad, b - pad) for a, b in gaps]
    data_knots, disp_knots = [min(xs) - 1e6], [min(xs) - 1e6]
    shift = 0.0
    for lo, hi in squeezed:
        data_knots += [lo, hi]
        disp_knots += [lo - shift, lo - shift + width]
        shift += (hi - lo) - width
    data_knots.append(max(xs) + 1e6)
    disp_knots.append(max(xs) + 1e6 - shift)
    dk, pk = np.asarray(data_knots), np.asarray(disp_knots)
    ax.set_xscale("function", functions=(lambda v: np.interp(v, dk, pk), lambda v: np.interp(v, pk, dk)))

    # Ticks: the usual nice values, minus those inside a squeezed band.
    from matplotlib.ticker import MaxNLocator
    ticks = []
    clusters = [(min(xs), gaps[0][0])] + [(b, a2) for (_, b), (a2, _) in zip(gaps, gaps[1:] + [(max(xs), None)])]
    for lo, hi in clusters:
        if hi - lo < 0.1 * span:  # a narrow cluster gets one tick, or its labels collide
            ticks.append(round((lo + hi) / 2))
            continue
        n = max(2, int(6 * ((hi - lo) / span) + 1))
        ticks += [t for t in MaxNLocator(n).tick_values(lo - pad, hi + pad) if lo - pad <= t <= hi + pad]
    ax.set_xticks(sorted(set(ticks)))
    ax.xaxis.set_minor_locator(plt.NullLocator())

    trans = blended_transform_factory(ax.transData, ax.transAxes)
    for lo, hi in squeezed:
        mid = (lo + hi) / 2
        ax.text(mid, 0, "//", transform=trans, ha="center", va="center", fontsize=10, color=INK_2,
                clip_on=False, zorder=5, bbox={"facecolor": "white", "edgecolor": "none", "pad": 0.5})
        ax.axvspan(lo, hi, color=GRID, alpha=0.35, linewidth=0, zorder=0)
    return squeezed


def _compress_log_y(ax, ys: list[float], min_decades: float = 1.0) -> None:
    """Log y axis on which each empty range wider than min_decades is squeezed to a narrow band
    (marked // on the axis), so the clusters of points get the height."""
    from matplotlib.transforms import blended_transform_factory
    ly = sorted(set(np.log10(ys)))
    lo_all, hi_all = ly[0] - 0.2, ly[-1] + 0.2
    pad, width = 0.12, 0.2
    squeezed = [(a + pad, b - pad) for a, b in zip(ly, ly[1:]) if b - a > min_decades]
    dk, pk, shift = [lo_all - 100], [lo_all - 100], 0.0
    for lo, hi in squeezed:
        dk += [lo, hi]
        pk += [lo - shift, lo - shift + width]
        shift += (hi - lo) - width
    dk.append(hi_all + 100)
    pk.append(hi_all + 100 - shift)
    dk, pk = np.asarray(dk), np.asarray(pk)
    ax.set_yscale("function", functions=(
        lambda v: np.interp(np.log10(np.clip(v, 1e-12, None)), dk, pk),
        lambda v: 10 ** np.interp(v, pk, dk)))
    ax.set_ylim(10 ** lo_all, 10 ** hi_all)
    ticks = [m * 10 ** k for k in range(-4, 5) for m in (1, 2, 5)]
    ticks = [t for t in ticks if lo_all <= math.log10(t) <= hi_all
             and not any(lo - 0.02 <= math.log10(t) <= hi + 0.02 for lo, hi in squeezed)]
    ax.set_yticks(ticks)
    ax.yaxis.set_minor_locator(plt.NullLocator())
    from matplotlib.ticker import FuncFormatter
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}"))
    trans = blended_transform_factory(ax.transAxes, ax.transData)
    for lo, hi in squeezed:
        a, b = 10 ** lo, 10 ** hi
        ax.text(0, 10 ** ((lo + hi) / 2), "//", transform=trans, ha="center", va="center", rotation=90,
                fontsize=10, color=INK_2, clip_on=False, zorder=5,
                bbox={"facecolor": "white", "edgecolor": "none", "pad": 0.5})
        ax.axhspan(a, b, color=GRID, alpha=0.35, linewidth=0, zorder=0)


def plot_tool_regression_v2(rows, metric, out: Path) -> None:
    """Version 2.0 of time_per_tool_regression: no titles or fit captions inside the plots,
    darker fit lines, smaller markers, and wide empty x ranges squeezed together."""
    fig, axes = plt.subplots(1, 3, figsize=(13, 4.6))
    rows = timed(rows)
    for ax, tool in zip(axes, TOOLS):
        form = TOOL_FORM[tool]
        col = complexity_column(metric, form)
        color = TOOL_COLORS[tool]
        pts = [(_num(r.get(col)), tool_seconds(r, tool), r[f"state_{tool}"]) for r in rows]
        pts = [p for p in pts if p[0] is not None and p[1] is not None and p[2] != "error"]
        ax.set_title(f"{tool} ({form})", loc="left")
        ax.set_xlabel("AST size" if metric == "ast" else "Operator score")
        if not pts:
            continue
        xs = [p[0] for p in pts]
        squeezed = _compress_gaps(ax, xs)
        decided = [(x, y) for x, y, s in pts if s == "decided" and y > 0]
        f = fit([d[0] for d in decided], [d[1] for d in decided])
        if f["exponential"]:
            e = f["exponential"]
            dx = [d[0] for d in decided]
            line_x = np.linspace(min(dx), max(dx), 400)
            for lo, hi in squeezed:  # no line across a squeezed gap
                line_x = np.where((line_x > lo) & (line_x < hi), np.nan, line_x)
            ax.plot(line_x, e["a"] * np.exp(e["b"] * line_x), color=_darker(color), linewidth=2.2, zorder=4)
        jx = _jitter(xs, ((max(xs) - min(xs)) or 1.0) * 0.006)
        for state, marker, face in (("decided", "o", color), ("timeout", "^", "white")):
            idx = [i for i, p in enumerate(pts) if p[2] == state]
            if idx:
                ax.scatter(jx[idx], [max(pts[i][1], MIN_SECONDS) for i in idx], s=24, marker=marker,
                           facecolor=face, edgecolor=color if state == "timeout" else "white",
                           linewidth=1.2 if state == "timeout" else 0.6, zorder=3)
        limit = timeout_limit(rows, tool)
        if limit:
            ax.axhline(limit, color=INK_2, linestyle=":", linewidth=1)
            ax.text(0.01, limit, f" limit {limit:g} s per check", transform=ax.get_yaxis_transform(),
                    va="bottom", fontsize=7, color=INK_2)
        _compress_log_y(ax, [max(p[1], MIN_SECONDS) for p in pts] + ([limit] if limit else []))
    axes[0].set_ylabel("Time spent (s, log)")
    handles = [plt.Line2D([], [], color=INK, label="exponential fit (decided runs)"),
               plt.Line2D([], [], color=INK_2, marker="o", linestyle="", markersize=5, label="decided"),
               plt.Line2D([], [], color=INK_2, marker="^", markerfacecolor="white", linestyle="", markersize=5,
                          label="timed out (time is a lower bound)"),
               plt.Line2D([], [], color=INK_2, marker="$//$", linestyle="", markersize=9,
                          label="empty range squeezed")]
    fig.legend(handles=handles, loc="upper right", ncol=4, fontsize=8)
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    _save(fig, out, "time_per_tool_regression_2.0.png")


def plot_tool_outcomes(rows, out: Path, title_suffix: str = "") -> None:
    rows = timed(rows)
    if not rows:
        return
    fig, ax = plt.subplots(figsize=(8, 3.2))
    y = np.arange(len(TOOLS))
    left = np.zeros(len(TOOLS))
    for state, (label, color) in TOOL_STATES.items():
        counts = np.array([sum(r[f"state_{t}"] == state for r in rows) for t in TOOLS], float)
        ax.barh(y, counts, left=left, color=color, height=0.55, edgecolor="white", linewidth=2, label=label)
        for i, c in enumerate(counts):
            if c:
                ax.text(left[i] + c / 2, i, f"{int(c)}", ha="center", va="center", fontsize=9,
                        color="#0b0b0b" if state == "timeout" else "white")
        left += counts
    ax.set_yticks(y, TOOLS)
    ax.invert_yaxis()
    ax.grid(axis="y", visible=False)
    ax.set_xlabel(f"Validations (n={len(rows)})")
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.02), ncol=3, fontsize=9)
    ax.set_title(f"Could each tool decide?{title_suffix}", loc="left", pad=28)
    fig.tight_layout()
    _save(fig, out, "tool_outcomes.png")


def plot_time_breakdown(rows, out: Path, title_suffix: str = "") -> None:
    rows = timed(rows)
    if not rows:
        return
    sound = [np.mean([_num(r.get(f"soundness_seconds_{t.lower()}")) or 0 for r in rows]) for t in TOOLS]
    spread = [np.mean([_num(r.get(f"semantic_spread_seconds_{t.lower()}")) or 0 for r in rows]) for t in TOOLS]
    fig, ax = plt.subplots(figsize=(8, 3.2))
    y = np.arange(len(TOOLS))
    ax.barh(y, sound, color=SERIES[0], height=0.55, label="Soundness", edgecolor="white", linewidth=2)
    ax.barh(y, spread, left=sound, color=SERIES[1], height=0.55, label="Semantic spread (all parts)",
            edgecolor="white", linewidth=2)
    for i, (s, p) in enumerate(zip(sound, spread)):
        ax.text(s + p, i, f"  {s + p:.2f} s", va="center", color=INK, fontsize=9)
    ax.set_yticks(y, TOOLS)
    ax.invert_yaxis()
    ax.grid(axis="y", visible=False)
    ax.set_xlabel(f"Mean seconds per validation, timeouts included at their limit (n={len(rows)})")
    ax.set_xlim(right=max(a + b for a, b in zip(sound, spread)) * 1.2 or 1)
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.02), ncol=2, fontsize=9)
    ax.set_title(f"Where the validation time goes{title_suffix}", loc="left", pad=28)
    fig.tight_layout()
    _save(fig, out, "time_breakdown.png")


# -- complexity plots ----------------------------------------------------------------------

_DROP_METRICS = [
    ("Operator score (pt)", "original_complexity_pt", None, "pt"),
    ("Operator score (ft)", "original_complexity_ft", None, "ft"),
    ("AST size (pt)", "original_ast_size_pt", "decomp_ast_sizes_pt", None),
    ("AST size (ft)", "original_ast_size_ft", "decomp_ast_sizes_ft", None),
    ("Temporal depth (pt)", "original_temporal_depth_pt", "decomp_temporal_depths_pt", None),
    ("Temporal depth (ft)", "original_temporal_depth_ft", "decomp_temporal_depths_ft", None),
]


def _drop_values(row, original_col, parts_col, operator_form):
    """(original, mean sub-part, sum of sub-parts) for one row, or None if any is
    unknown. The operator score keeps only aggregates in the CSV (no per-part list)."""
    original = _num(row.get(original_col))
    if operator_form:
        vals = [original, _num(row.get(f"decomp_mean_complexity_{operator_form}")),
                _num(row.get(f"decomp_total_complexity_{operator_form}"))]
    else:
        parts = _nums(row.get(parts_col))
        if not parts or any(p is None for p in parts):
            return None
        vals = [original, sum(parts) / len(parts), sum(parts)]
    return None if any(v is None for v in vals) else vals


def plot_complexity_drop_averages(rows, out: Path, title_suffix: str = "") -> None:
    labels = ["Original", "Mean\nsub-part", "Sum of\nsub-parts"]
    fig, axes = plt.subplots(2, 3, figsize=(12, 6.4))
    for ax, (title, orig, parts, op_form) in zip(axes.flat, _DROP_METRICS):
        vals = [v for r in rows if (v := _drop_values(r, orig, parts, op_form))]
        ax.set_title(title, loc="left")
        ax.grid(axis="x", visible=False)
        if not vals:
            ax.text(0.5, 0.5, "no data", transform=ax.transAxes, ha="center", color=INK_2)
            continue
        means = np.mean(vals, axis=0)
        names = labels
        if "depth" in title:  # depths don't add up across parts
            means, names = means[:2], labels[:2]
        bars = ax.bar(names, means, color=SERIES[:len(means)], width=0.62, edgecolor="white", linewidth=2)
        for bar, m in zip(bars, means):
            ax.text(bar.get_x() + bar.get_width() / 2, m, f"{m:.1f}", ha="center", va="bottom", fontsize=9, color=INK)
        change = (means[1] - means[0]) / means[0] * 100 if means[0] else 0
        ax.text(0.99, 0.97, f"mean sub-part {change:+.0f}% vs original\nn={len(vals)}", transform=ax.transAxes,
                ha="right", va="top", fontsize=8, color=INK_2)
        ax.set_ylim(top=max(means) * 1.3)
        ax.tick_params(axis="x", labelsize=8)
    fig.suptitle(f"Complexity before and after decomposition (averages over all splits){title_suffix}",
                 x=0.01, ha="left", color=INK, fontsize=12)
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    _save(fig, out, "complexity_drop_averages.png")


def plot_complexity_drop_averages_v2(rows, out: Path) -> None:
    """2x2: AST size on top, temporal depth beneath; pt left, ft right."""
    labels = ["Original", "Mean\nsub-part", "Sum of\nsub-parts"]
    by_title = {m[0]: m for m in _DROP_METRICS}
    grid = [["AST size (pt)", "AST size (ft)"], ["Temporal depth (pt)", "Temporal depth (ft)"]]
    fig, axes = plt.subplots(2, 2, figsize=(9, 6.6))
    for ax_row, title_row in zip(axes, grid):
        for ax, title in zip(ax_row, title_row):
            _t, orig, parts, op_form = by_title[title]
            vals = [v for r in rows if (v := _drop_values(r, orig, parts, op_form))]
            ax.set_title(title, loc="left")
            ax.grid(axis="x", visible=False)
            if not vals:
                ax.text(0.5, 0.5, "no data", transform=ax.transAxes, ha="center", color=INK_2)
                continue
            means = np.mean(vals, axis=0)
            names = labels
            if "depth" in title:  # depths don't add up across parts
                means, names = means[:2], labels[:2]
            bars = ax.bar(names, means, color=SERIES[:len(means)], width=0.62, edgecolor="white", linewidth=2)
            for bar, m in zip(bars, means):
                ax.text(bar.get_x() + bar.get_width() / 2, m, f"{m:.1f}", ha="center", va="bottom",
                        fontsize=9, color=INK)
            change = (means[1] - means[0]) / means[0] * 100 if means[0] else 0
            ax.text(0.99, 0.97, f"mean sub-part {change:+.0f}% vs original\nn={len(vals)}",
                    transform=ax.transAxes, ha="right", va="top", fontsize=8, color=INK_2)
            ax.set_ylim(top=max(means) * 1.3)
            ax.tick_params(axis="x", labelsize=8)
    fig.suptitle("Mean AST and depth drop post Decomposition", x=0.01, ha="left", color=INK, fontsize=12)
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    _save(fig, out, "complexity_drop_averages_2.0.png")


def plot_complexity_drop_per_requirement(rows, out: Path, title_suffix: str = "") -> None:
    rows = sorted(rows, key=lambda r: (r["use_case"], -(_num(r.get("original_ast_size_ft")) or 0)))
    multi = len({r["use_case"] for r in rows}) > 1
    ids = [f"{r['use_case']}: {r['requirement_id']}" if multi else r["requirement_id"] for r in rows]
    fig, axes = plt.subplots(1, 2, figsize=(12, 0.3 * max(len(rows), 6) + 1.8), sharey=True)
    y = np.arange(len(rows))
    for ax, form in zip(axes, ("pt", "ft")):
        for i, r in enumerate(rows):
            original = _num(r.get(f"original_ast_size_{form}"))
            parts = [p for p in _nums(r.get(f"decomp_ast_sizes_{form}")) if p is not None]
            if original is None or not parts:
                continue
            ax.plot([min(parts + [original]), max(parts + [original])], [i, i], color=GRID, linewidth=2, zorder=1)
            # Parts of equal size share a dot; "×n" says how many.
            for value in sorted(set(parts)):
                count = parts.count(value)
                ax.scatter([value], [i], s=40, color=SERIES[1], edgecolor="white", linewidth=1.2, zorder=3,
                           label="Sub-part" if i == 0 and value == min(parts) else None)
                if count > 1:
                    ax.annotate(f"×{count}", (value, i), xytext=(0, 5), textcoords="offset points",
                                ha="center", fontsize=6, color=INK_2)
            ax.scatter([original], [i], s=50, color=SERIES[0], edgecolor="white", linewidth=1.2, zorder=4,
                       label="Original" if i == 0 else None)
        ax.set_title(f"AST size ({form})", loc="left")
        ax.set_xlabel("Nodes in the syntax tree")
        ax.grid(axis="y", visible=False)
        ax.set_xlim(left=0)
    axes[0].set_yticks(y, ids, fontsize=7 if len(rows) > 30 else 8)
    axes[0].invert_yaxis()
    axes[1].legend(loc="lower right", bbox_to_anchor=(1, 1.0), ncol=2, fontsize=9)
    fig.suptitle(f"Original vs. each sub-part, per split requirement{title_suffix}", x=0.01, ha="left",
                 color=INK, fontsize=12)
    fig.tight_layout(rect=(0, 0, 1, 0.985 if len(rows) > 30 else 0.96))
    _save(fig, out, "complexity_drop_per_requirement.png")


# -- pooled-only plots ---------------------------------------------------------------------

def _use_cases(rows) -> list[str]:
    return sorted({r["use_case"] for r in rows})


def plot_outcomes_per_use_case(rows, out: Path) -> None:
    cases = _use_cases(rows)
    fig, ax = plt.subplots(figsize=(9, 0.55 * len(cases) + 1.8))
    y = np.arange(len(cases))
    left = np.zeros(len(cases))
    for key, (label, color, _marker) in OUTCOMES.items():
        counts = np.array([sum(r["use_case"] == c and r["outcome"] == key for r in rows) for c in cases], float)
        ax.barh(y, counts, left=left, color=color, height=0.6, edgecolor="white", linewidth=2, label=label)
        for i, n in enumerate(counts):
            if n:
                ax.text(left[i] + n / 2, i, f"{int(n)}", ha="center", va="center", fontsize=9, color="white")
        left += counts
    for i, total in enumerate(left):
        ax.text(total, i, f"  n={int(total)}", va="center", fontsize=8, color=INK_2)
    ax.set_yticks(y, cases)
    ax.invert_yaxis()
    ax.grid(axis="y", visible=False)
    ax.set_xlim(right=max(left) * 1.12)
    ax.set_xlabel("Validated splits")
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.02), ncol=3, fontsize=8)
    ax.set_title("Validation outcome per use case", loc="left", pad=28)
    fig.tight_layout()
    _save(fig, out, "outcomes_per_use_case.png")


OUTCOMES_V2 = {  # key: (label, bar color, count text color)
    "passed": ("All checks passed", "#0aac23", "white"),
    "failed": ("Failed (split is wrong)", "#dc3c3d", "white"),
    "partial": ("Validated by at least one tool, others timed out or errored", "#f2a600", INK),
    "inconclusive": ("No tool finished (all timed out or errored)", "#9c9c9c", "white"),
}


def _outcome_v2(row: dict) -> str:
    """Splits one tool fully validated (all its checks PASS -- 'decided' with no FAIL anywhere)
    are taken out of 'inconclusive'."""
    if row["outcome"] == "inconclusive" and any(row[f"state_{t}"] == "decided" for t in TOOLS):
        return "partial"
    return row["outcome"]


def plot_outcomes_per_use_case_v2(rows, out: Path) -> None:
    cases = _use_cases(rows)
    fig, ax = plt.subplots(figsize=(9, 0.55 * len(cases) + 2.0))
    y = np.arange(len(cases))
    left = np.zeros(len(cases))
    for key, (label, color, text_color) in OUTCOMES_V2.items():
        counts = np.array([sum(r["use_case"] == c and _outcome_v2(r) == key for r in rows) for c in cases], float)
        ax.barh(y, counts, left=left, color=color, height=0.6, edgecolor="white", linewidth=2, label=label)
        for i, n in enumerate(counts):
            if n:
                ax.text(left[i] + n / 2, i, f"{int(n)}", ha="center", va="center", fontsize=9, color=text_color)
        left += counts
    for i, total in enumerate(left):
        ax.text(total, i, f"  n={int(total)}", va="center", fontsize=8, color=INK_2)
    ax.set_yticks(y, cases)
    ax.invert_yaxis()
    ax.grid(axis="y", visible=False)
    ax.set_xlim(right=max(left) * 1.12)
    ax.set_xlabel("Validated splits")
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.02), ncol=2, fontsize=8)
    ax.set_title("Outcome per use case", loc="left", pad=44)
    fig.tight_layout()
    _save(fig, out, "outcomes_per_use_case_2.0.png")


def plot_complexity_per_use_case(rows, out: Path) -> None:
    cases = _use_cases(rows)
    fig, axes = plt.subplots(1, 2, figsize=(12, 0.55 * len(cases) + 1.8), sharey=True)
    for ax, form in zip(axes, ("pt", "ft")):
        for i, case in enumerate(cases):
            vals = [v for r in rows if r["use_case"] == case and (v := _num(r.get(f"original_ast_size_{form}"))) is not None]
            if not vals:
                continue
            jy = i + np.random.default_rng(i).uniform(-0.18, 0.18, len(vals))
            ax.scatter(vals, jy, s=22, color=SERIES[0], alpha=0.75, edgecolor="white", linewidth=0.6, zorder=3)
            ax.plot([np.median(vals)] * 2, [i - 0.3, i + 0.3], color=INK, linewidth=2, zorder=4)
        ax.set_xscale("log")
        _plain_log_axis(ax.xaxis)
        ax.set_title(f"Original AST size ({form})", loc="left")
        ax.set_xlabel("Nodes in the syntax tree (log scale)")
        ax.grid(axis="y", visible=False)
    axes[0].set_yticks(np.arange(len(cases)), cases)
    axes[0].invert_yaxis()
    fig.suptitle("How complex the split requirements are, per use case (one dot per requirement, bar = median)",
                 x=0.01, ha="left", color=INK, fontsize=12)
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    _save(fig, out, "complexity_per_use_case.png")


def plot_complexity_drop_per_use_case(rows, out: Path) -> None:
    cases = _use_cases(rows)
    fig, axes = plt.subplots(1, 2, figsize=(12, 0.55 * len(cases) + 1.8), sharey=True)
    for ax, form in zip(axes, ("pt", "ft")):
        for i, case in enumerate(cases):
            vals = [v for r in rows if r["use_case"] == case
                    and (v := _drop_values(r, f"original_ast_size_{form}", f"decomp_ast_sizes_{form}", None))]
            if not vals:
                continue
            orig, mean_part = np.mean([v[0] for v in vals]), np.mean([v[1] for v in vals])
            ax.plot([mean_part, orig], [i, i], color=GRID, linewidth=3, zorder=1)
            ax.scatter([orig], [i], s=60, color=SERIES[0], edgecolor="white", linewidth=1.2, zorder=3,
                       label="Original (mean)" if i == 0 else None)
            ax.scatter([mean_part], [i], s=60, color=SERIES[1], edgecolor="white", linewidth=1.2, zorder=3,
                       label="Sub-part (mean)" if i == 0 else None)
            ax.annotate(f"{(mean_part - orig) / orig * 100:+.0f}%", (orig, i), xytext=(8, 0),
                        textcoords="offset points", va="center", fontsize=8, color=INK)
        ax.set_xscale("log")
        _plain_log_axis(ax.xaxis)
        ax.set_title(f"AST size ({form})", loc="left")
        ax.set_xlabel("Nodes in the syntax tree (log scale)")
        ax.grid(axis="y", visible=False)
    axes[0].set_yticks(np.arange(len(cases)), cases)
    axes[0].invert_yaxis()
    axes[1].legend(loc="lower right", bbox_to_anchor=(1, 1.0), ncol=2, fontsize=9)
    fig.suptitle("Complexity drop from original to sub-part, per use case", x=0.01, ha="left", color=INK, fontsize=12)
    fig.tight_layout(rect=(0, 0, 1, 0.93))
    _save(fig, out, "complexity_drop_per_use_case.png")


def plot_timeouts_vs_complexity(rows, out: Path, metric: str) -> None:
    """Share of validations in which each tool hit its time limit, per complexity band --
    where checking stops being feasible. Bands are quantiles of the pooled sizes, so each
    holds about the same number of requirements."""
    rows = timed(rows)
    fig, ax = plt.subplots(figsize=(8, 4.6))
    for tool in TOOLS:
        col = complexity_column(metric, TOOL_FORM[tool])
        pts = [(x, r[f"state_{tool}"] == "timeout") for r in rows if (x := _num(r.get(col))) is not None
               and r[f"state_{tool}"] != "error"]
        if len(pts) < 4:
            continue
        xs = np.array([p[0] for p in pts])
        edges = np.unique(np.quantile(xs, np.linspace(0, 1, 6)))
        centers, shares, ns = [], [], []
        for lo, hi in zip(edges[:-1], edges[1:]):
            inside = [t for x, t in pts if lo <= x <= hi] if hi == edges[-1] else [t for x, t in pts if lo <= x < hi]
            if inside:
                centers.append(np.median([x for x, _ in pts if lo <= x <= hi]))
                shares.append(100 * sum(inside) / len(inside))
                ns.append(len(inside))
        ax.plot(centers, shares, color=TOOL_COLORS[tool], marker="o", markersize=7, label=f"{tool} ({TOOL_FORM[tool]})")
    ax.set_xscale("log")
    _plain_log_axis(ax.xaxis)
    ax.set_ylim(-3, 103)
    ax.set_xlabel(f"Original {'operator score' if metric == 'operator' else 'AST size'} of the form the tool checks "
                  "(median of each band, log scale)")
    ax.set_ylabel("Validations that timed out (%)")
    ax.set_title("Where model checking stops finishing in time", loc="left")
    ax.legend(loc="upper left", fontsize=9)
    ax.text(0.99, 0.98, "5 equal-count complexity bands per tool; tool errors left out",
            transform=ax.transAxes, ha="right", va="top", fontsize=8, color=INK_2)
    fig.tight_layout()
    _save(fig, out, "timeouts_vs_complexity.png")


# -- tables --------------------------------------------------------------------------------

def write_summary(out: Path, overall: dict | None, per_tool: dict[str, dict], metric: str, form: str) -> None:
    with (out / "regression_summary.csv").open("w", newline="") as handle:
        w = csv.writer(handle)
        w.writerow(["series", "x", "n_decided", "distinct_x", "linear_a", "linear_b", "linear_r2",
                    "exp_a", "exp_b", "exp_r2", "exp_doubling_x"])
        series = ([("total", metric_label(metric, form), overall)] if overall else []) + [
            (tool, metric_label(metric, TOOL_FORM[tool]), f) for tool, f in per_tool.items()]
        for name, x, f in series:
            lin, exp = f["linear"] or {}, f["exponential"] or {}
            w.writerow([name, x, f["n"], f["distinct_x"], lin.get("a"), lin.get("b"), lin.get("r2"),
                        exp.get("a"), exp.get("b"), exp.get("r2"), exp.get("doubling")])


def write_use_case_summary(rows, out: Path) -> None:
    with (out / "use_case_summary.csv").open("w", newline="") as handle:
        w = csv.writer(handle)
        header = ["use_case", "splits", "passed", "failed", "inconclusive",
                  "mean_original_ast_pt", "mean_subpart_ast_pt", "mean_original_ast_ft", "mean_subpart_ast_ft",
                  "median_validation_s"] + [f"{t}_{s}" for t in TOOLS for s in ("decided", "timeout", "error")]
        w.writerow(header)
        for case in _use_cases(rows) + ["ALL"]:
            sub = rows if case == "ALL" else [r for r in rows if r["use_case"] == case]
            line = [case, len(sub)] + [sum(r["outcome"] == k for r in sub) for k in OUTCOMES]
            for form in ("pt", "ft"):
                vals = [v for r in sub if (v := _drop_values(r, f"original_ast_size_{form}", f"decomp_ast_sizes_{form}", None))]
                line += [round(float(np.mean([v[0] for v in vals])), 2) if vals else "",
                         round(float(np.mean([v[1] for v in vals])), 2) if vals else ""]
            times = [t for r in sub if (t := _num(r.get("evaluation_seconds"))) is not None]
            line.append(round(float(np.median(times)), 3) if times else "")
            for tool in TOOLS:
                line += [sum(r[f"state_{tool}"] == s for r in timed(sub)) for s in ("decided", "timeout", "error")]
            w.writerow(line)


# -- driver --------------------------------------------------------------------------------

def make_plots(rows, out: Path, metric: str, form: str, title_suffix: str = "") -> None:
    out.mkdir(parents=True, exist_ok=True)
    overall = plot_time_vs_complexity(rows, metric, form, out, title_suffix)
    per_tool = plot_tool_regression(rows, metric, out, title_suffix) if timed(rows) else {}
    plot_tool_outcomes(rows, out, title_suffix)
    plot_time_breakdown(rows, out, title_suffix)
    plot_complexity_drop_averages(rows, out, title_suffix)
    plot_complexity_drop_per_requirement(rows, out, title_suffix)
    write_summary(out, overall, per_tool, metric, form)


def find_use_case_csvs(data_root: Path) -> list[Path]:
    """Every use case's CSV directly under data_root -- not archived ones (PreviousComplexRating)
    and not the combined output folder."""
    return sorted(p for p in data_root.glob("*/decomposition_evaluations.csv")
                  if p.parent.name not in (COMBINED_DIR, "PreviousComplexRating"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("csv", nargs="*", type=Path, help="decomposition_evaluations.csv file(s); pooled")
    parser.add_argument("--all", type=Path, metavar="DATA_ROOT",
                        help="plot every use case under DATA_ROOT, plus all combined in "
                             f"DATA_ROOT/{COMBINED_DIR}/")
    parser.add_argument("-o", "--out", type=Path, help="output folder for the CSV mode (default: plots/ next to the first CSV)")
    parser.add_argument("--metric", choices=("operator", "ast"), default="ast",
                        help="complexity on the x axis of the time plots (default: AST size)")
    parser.add_argument("--form", choices=("pt", "ft"), default="pt",
                        help="which form's complexity time_vs_complexity uses (default: pt)")
    args = parser.parse_args(argv)

    if args.all:
        paths = find_use_case_csvs(args.all)
        if not paths:
            print(f"No use-case CSVs under {args.all}.", file=sys.stderr)
            return 1
        for path in paths:
            rows = load([path])
            make_plots(rows, path.parent / "plots", args.metric, args.form, f" -- {path.parent.name}")
            print(f"{path.parent.name}: {len(rows)} splits -> {path.parent / 'plots'}")
        rows = load(paths)
        out = args.all / COMBINED_DIR
        make_plots(rows, out, args.metric, args.form, " -- all use cases")
        plot_outcomes_per_use_case(rows, out)
        plot_outcomes_per_use_case_v2(rows, out)
        plot_complexity_drop_averages_v2(rows, out)
        plot_complexity_per_use_case(rows, out)
        plot_complexity_drop_per_use_case(rows, out)
        plot_timeouts_vs_complexity(rows, out, args.metric)
        plot_tool_regression_v2(rows, args.metric, out)
        write_use_case_summary(rows, out)
        print(f"All {len(paths)} use cases: {len(rows)} splits -> {out}")
        return 0

    if not args.csv:
        parser.error("give CSV file(s) or --all DATA_ROOT")
    rows = load(args.csv)
    if not rows:
        print("No rows in the given CSV file(s).", file=sys.stderr)
        return 1
    out = args.out or args.csv[0].parent / "plots"
    make_plots(rows, out, args.metric, args.form)
    print(f"{len(rows)} splits ({len(timed(rows))} with timing) -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

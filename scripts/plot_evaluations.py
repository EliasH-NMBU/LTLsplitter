"""Plots for decomposition_evaluations.csv (one row per validated split, written by page 2).

    .venv/bin/python scripts/plot_evaluations.py data/VALU3S_Use_Case_6/decomposition_evaluations.csv
    .venv/bin/python scripts/plot_evaluations.py data/*/decomposition_evaluations.csv -o plots/

Several CSVs are pooled into one data set. Writes PNGs plus regression_summary.csv (the fitted
numbers behind the regression plots) to --out, default a plots/ folder next to the first CSV.
Needs the plotting extra: pip install -e ".[plots]".

Plots:
  time_vs_complexity.png         total validation time against the original's complexity,
                                 green/circle = all checks passed, red/cross = failed.
  time_per_tool_regression.png   each model checker's time (soundness + semantic spread)
                                 against the complexity of the form it checks (nuXmv: pt,
                                 Spot/SPIN: ft), with a linear and an exponential fit.
  time_breakdown.png             mean seconds per tool, split into soundness / semantic spread.
  complexity_drop_averages.png   original vs mean sub-part vs sum of sub-parts,
                                 averaged over all rows, one panel per metric.
  complexity_drop_per_requirement.png   original and each part, per requirement.

Rows written before the timing columns existed are left out of the time plots only."""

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
# (scatter-safe). Pass/fail use the status good/critical steps; red/green is not CVD-safe
# (deutan dE 4.0), so failures also get a different marker shape.
INK, INK_2, GRID = "#191919", "#666666", "#e7e7e7"
TOOL_COLORS = {"nuXmv": "#257de0", "Spot": "#f47230", "SPIN": "#00b894"}
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600"]
PASS_COLOR, FAIL_COLOR = "#0aac23", "#dc3c3d"
TOOLS = ("nuXmv", "Spot", "SPIN")
TOOL_FORM = {"nuXmv": "pt", "Spot": "ft", "SPIN": "ft"}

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


def load(paths: list[Path]) -> list[dict]:
    rows = []
    for path in paths:
        with path.open(newline="") as handle:
            for row in csv.DictReader(handle):
                row["requirement_id"] = " ".join((row.get("requirement_id") or "").split())
                row["passed"] = (row.get("all_checks_passed") or "").strip() == "True"
                rows.append(row)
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
        bl, al = np.polyfit(xa[positive], np.log(ya[positive]), 1)
        fitted = np.exp(al) * np.exp(bl * xa[positive])
        out["exponential"] = {
            "a": float(np.exp(al)), "b": bl, "r2": _r2(ya[positive], fitted),
            "doubling": (math.log(2) / bl) if bl > 0 else None, "n": int(positive.sum()),
        }
    return out


def _fit_caption(f: dict) -> str:
    parts = [f"n={f['n']}, {f['distinct_x']} distinct x"]
    if f["linear"]:
        r2 = f["linear"]["r2"]
        parts.append(f"linear R²={r2:.2f}" if r2 is not None else "linear R²=n/a")
    if f["exponential"]:
        e = f["exponential"]
        r2 = f"{e['r2']:.2f}" if e["r2"] is not None else "n/a"
        dbl = f", doubles every {e['doubling']:.1f}" if e["doubling"] else ""
        parts.append(f"exp R²={r2}{dbl}")
    if f["distinct_x"] == 2:
        parts.append("only 2 x levels: fit = line through 2 group means")
    return "\n".join(parts)


def _draw_fits(ax, f: dict, x: list[float], color: str) -> None:
    if not f["linear"]:
        return
    xs = np.linspace(min(x), max(x), 100)
    lin = f["linear"]
    ax.plot(xs, lin["a"] + lin["b"] * xs, color=color, linestyle="--", linewidth=1.5, label="linear fit")
    if f["exponential"]:
        e = f["exponential"]
        ax.plot(xs, e["a"] * np.exp(e["b"] * xs), color=color, linewidth=1.5, label="exponential fit")


def _jitter(x: list[float], spread: float) -> np.ndarray:
    """Spreads points that share an x value sideways (seeded, so plots are reproducible) --
    many rows have identical complexity and would otherwise draw on top of each other."""
    rng = np.random.default_rng(0)
    return np.asarray(x, float) + rng.uniform(-spread, spread, len(x))


# -- plots ---------------------------------------------------------------------------------

def plot_time_vs_complexity(rows, metric, form, out: Path) -> dict | None:
    col = complexity_column(metric, form)
    data = [(_num(r.get(col)), _num(r["evaluation_seconds"]), r) for r in timed(rows)]
    data = [(x, y, r) for x, y, r in data if x is not None]
    if not data:
        return None
    xs = [d[0] for d in data]
    span = (max(xs) - min(xs)) or 1.0
    jx = _jitter(xs, span * 0.015)

    fig, ax = plt.subplots(figsize=(7.5, 4.8))
    f = fit(xs, [d[1] for d in data])
    _draw_fits(ax, f, xs, INK_2)
    for passed, color, marker, label in ((True, PASS_COLOR, "o", "All checks passed"),
                                         (False, FAIL_COLOR, "X", "Failed")):
        idx = [i for i, d in enumerate(data) if d[2]["passed"] == passed]
        if idx:
            ax.scatter(jx[idx], [data[i][1] for i in idx], s=70, color=color, marker=marker,
                       edgecolor="white", linewidth=1.5, zorder=3, label=f"{label} ({len(idx)})")
    for i, (_, y, r) in enumerate(data):
        if (r.get("timeouts") or "").strip():
            ax.annotate("timeout", (jx[i], y), xytext=(6, 6), textcoords="offset points", color=INK, fontsize=8)
    ax.set_xlabel(f"Original requirement complexity: {metric_label(metric, form)}")
    ax.set_ylabel("Validation time (s)")
    ax.set_title("Time to validate a decomposition vs. complexity of the original", loc="left")
    ax.set_ylim(bottom=0)
    ax.text(0.99, 0.02, _fit_caption(f), transform=ax.transAxes, ha="right", va="bottom", fontsize=8, color=INK_2)
    ax.legend(loc="upper left", fontsize=9)
    fig.tight_layout()
    fig.savefig(out / "time_vs_complexity.png", dpi=200)
    plt.close(fig)
    return f


def plot_tool_regression(rows, metric, out: Path) -> dict[str, dict]:
    fits = {}
    fig, axes = plt.subplots(1, 3, figsize=(12, 4.4))
    for ax, tool in zip(axes, TOOLS):
        form = TOOL_FORM[tool]
        col = complexity_column(metric, form)
        pts = [(_num(r.get(col)), tool_seconds(r, tool), r["passed"]) for r in timed(rows)]
        pts = [p for p in pts if p[0] is not None and p[1] is not None]
        ax.set_title(f"{tool} (checks the {form} form)", loc="left")
        ax.set_xlabel(f"Original {metric_label(metric, form)}")
        if not pts:
            ax.text(0.5, 0.5, "no timed rows", transform=ax.transAxes, ha="center", color=INK_2)
            continue
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        f = fits[tool] = fit(xs, ys)
        _draw_fits(ax, f, xs, TOOL_COLORS[tool])
        span = (max(xs) - min(xs)) or 1.0
        jx = _jitter(xs, span * 0.015)
        for passed, marker in ((True, "o"), (False, "X")):
            idx = [i for i, p in enumerate(pts) if p[2] == passed]
            if idx:
                ax.scatter(jx[idx], [ys[i] for i in idx], s=60, marker=marker, color=TOOL_COLORS[tool],
                           edgecolor="white", linewidth=1.5, zorder=3)
        ax.text(0.02, 0.98, _fit_caption(f), transform=ax.transAxes, ha="left", va="top", fontsize=8, color=INK_2)
        # Own y scale per tool: their times differ by orders of magnitude. Headroom for the caption.
        ax.set_ylim(0, max(ys) * 1.6 or 1)
    axes[0].set_ylabel("Seconds (soundness + semantic spread)")
    handles = [plt.Line2D([], [], color=INK_2, linestyle="--", label="linear fit"),
               plt.Line2D([], [], color=INK_2, label="exponential fit"),
               plt.Line2D([], [], color=INK_2, marker="o", linestyle="", label="passed"),
               plt.Line2D([], [], color=INK_2, marker="X", linestyle="", label="failed")]
    fig.legend(handles=handles, loc="upper right", ncol=4, fontsize=9)
    fig.suptitle("Model-checker time vs. complexity, per tool (note: each panel has its own y scale)",
                 x=0.01, ha="left", color=INK, fontsize=12)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    fig.savefig(out / "time_per_tool_regression.png", dpi=200)
    plt.close(fig)
    return fits


def plot_time_breakdown(rows, out: Path) -> None:
    rows = timed(rows)
    if not rows:
        return
    sound = [np.mean([_num(r.get(f"soundness_seconds_{t.lower()}")) or 0 for r in rows]) for t in TOOLS]
    spread = [np.mean([_num(r.get(f"semantic_spread_seconds_{t.lower()}")) or 0 for r in rows]) for t in TOOLS]
    fig, ax = plt.subplots(figsize=(7.5, 3.2))
    y = np.arange(len(TOOLS))
    ax.barh(y, sound, color=SERIES[0], height=0.55, label="Soundness", edgecolor="white", linewidth=2)
    ax.barh(y, spread, left=sound, color=SERIES[1], height=0.55, label="Semantic spread (all parts)",
            edgecolor="white", linewidth=2)
    for i, (s, p) in enumerate(zip(sound, spread)):
        ax.text(s + p, i, f"  {s + p:.2f} s", va="center", color=INK, fontsize=9)
    ax.set_yticks(y, TOOLS)
    ax.invert_yaxis()
    ax.grid(axis="y", visible=False)
    ax.set_xlabel(f"Mean seconds per validation (n={len(rows)})")
    ax.set_title("Where the validation time goes", loc="left")
    ax.set_xlim(right=max(a + b for a, b in zip(sound, spread)) * 1.2 or 1)
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1.08), ncol=2, fontsize=9)
    ax.set_title("Where the validation time goes", loc="left", pad=30)
    fig.tight_layout()
    fig.savefig(out / "time_breakdown.png", dpi=200)
    plt.close(fig)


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


def plot_complexity_drop_averages(rows, out: Path) -> None:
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
    fig.suptitle("Complexity before and after decomposition (averages over all splits)", x=0.01, ha="left",
                 color=INK, fontsize=12)
    fig.tight_layout(rect=(0, 0, 1, 0.96))
    fig.savefig(out / "complexity_drop_averages.png", dpi=200)
    plt.close(fig)


def plot_complexity_drop_per_requirement(rows, out: Path) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(11, 0.45 * max(len(rows), 4) + 1.6), sharey=True)
    ids = [r["requirement_id"] for r in rows]
    y = np.arange(len(rows))
    for ax, form in zip(axes, ("pt", "ft")):
        for i, r in enumerate(rows):
            original = _num(r.get(f"original_ast_size_{form}"))
            parts = [p for p in _nums(r.get(f"decomp_ast_sizes_{form}")) if p is not None]
            if original is None or not parts:
                continue
            ax.plot([min(parts + [original]), max(parts + [original])], [i, i], color=GRID, linewidth=2, zorder=1)
            ax.scatter(parts, [i] * len(parts), s=55, color=SERIES[1], edgecolor="white", linewidth=1.5, zorder=3,
                       label="Part" if i == 0 else None)
            ax.scatter([original], [i], s=70, color=SERIES[0], edgecolor="white", linewidth=1.5, zorder=4,
                       label="Original" if i == 0 else None)
        ax.set_title(f"AST size ({form})", loc="left")
        ax.set_xlabel("Nodes in the syntax tree")
        ax.grid(axis="y", visible=False)
        ax.set_xlim(left=0)
    axes[0].set_yticks(y, ids, fontsize=8)
    axes[0].invert_yaxis()
    axes[1].legend(loc="lower right", bbox_to_anchor=(1, 1.04), ncol=2, fontsize=9)
    fig.suptitle("Original vs. each part, per split requirement", x=0.01, ha="left", color=INK, fontsize=12)
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    fig.savefig(out / "complexity_drop_per_requirement.png", dpi=200)
    plt.close(fig)


def write_summary(out: Path, overall: dict | None, per_tool: dict[str, dict], metric: str, form: str) -> None:
    with (out / "regression_summary.csv").open("w", newline="") as handle:
        w = csv.writer(handle)
        w.writerow(["series", "x", "n", "distinct_x", "linear_a", "linear_b", "linear_r2",
                    "exp_a", "exp_b", "exp_r2", "exp_doubling_x"])
        series = ([("total", metric_label(metric, form), overall)] if overall else []) + [
            (tool, metric_label(metric, TOOL_FORM[tool]), f) for tool, f in per_tool.items()]
        for name, x, f in series:
            lin, exp = f["linear"] or {}, f["exponential"] or {}
            w.writerow([name, x, f["n"], f["distinct_x"], lin.get("a"), lin.get("b"), lin.get("r2"),
                        exp.get("a"), exp.get("b"), exp.get("r2"), exp.get("doubling")])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("csv", nargs="+", type=Path, help="decomposition_evaluations.csv file(s); pooled")
    parser.add_argument("-o", "--out", type=Path, help="output folder (default: plots/ next to the first CSV)")
    parser.add_argument("--metric", choices=("operator", "ast"), default="operator",
                        help="complexity on the x axis of the time plots (default: operator score)")
    parser.add_argument("--form", choices=("pt", "ft"), default="pt",
                        help="which form's complexity time_vs_complexity uses (default: pt)")
    args = parser.parse_args(argv)

    rows = load(args.csv)
    if not rows:
        print("No rows in the given CSV file(s).", file=sys.stderr)
        return 1
    out = args.out or args.csv[0].parent / "plots"
    out.mkdir(parents=True, exist_ok=True)

    overall = plot_time_vs_complexity(rows, args.metric, args.form, out)
    per_tool = plot_tool_regression(rows, args.metric, out) if timed(rows) else {}
    plot_time_breakdown(rows, out)
    plot_complexity_drop_averages(rows, out)
    plot_complexity_drop_per_requirement(rows, out)
    write_summary(out, overall, per_tool, args.metric, args.form)
    print(f"{len(rows)} rows ({len(timed(rows))} with timing) -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

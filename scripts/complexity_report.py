"""Prints a side-by-side table of every complexity metric this project has implemented, over
splitter_complexity_ladder.json's 25 requirements, for comparing them against each other:

  - length: len(ft_formula) -- the original proxy (test_splitter_complexity_ladder.py)
  - ft/pt size, ft/pt depth: ltl_ast.py's hand-rolled-parser AST size and temporal nesting depth
  - spot size, spot class: spot_complexity.py's ltlfilt-backed AST size and Manna-Pnueli
    hierarchy class -- only if Spot (ltlfilt) is actually installed; prints "n/a" otherwise
    rather than failing the whole report.

Run from the project root: `.venv/Scripts/python.exe scripts/complexity_report.py` (or the
equivalent venv path on Linux/macOS).
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from ltlsplitter.core.fret_import import import_fret_file  # noqa: E402
from ltlsplitter.core.ltl_ast import ast_size, parse_ltl, temporal_depth  # noqa: E402
from ltlsplitter.core.realizability import ToolNotFoundError, _find_binary  # noqa: E402
from ltlsplitter.core.spot_complexity import SpotComplexityError, spot_complexity  # noqa: E402

_FIXTURE = Path(__file__).parent.parent / "tests" / "fixtures" / "ladders" / "splitter_complexity_ladder.json"


def _spot_available() -> bool:
    try:
        _find_binary("SPOT_LTLFILT_PATH", "ltlfilt")
        return True
    except ToolNotFoundError:
        return False


def _averages(label: str, values: list[float]) -> str:
    first = sum(values[:5]) / 5
    last = sum(values[-5:]) / 5
    ratio = last / first if first else float("inf")
    return f"{label}: first-5 avg {first:.1f}, last-5 avg {last:.1f}, ratio {ratio:.2f}x"


def main() -> None:
    fi = import_fret_file(_FIXTURE)

    lengths: list[int] = []
    ft_sizes: list[int] = []
    ft_depths: list[int] = []
    pt_sizes: list[int] = []
    pt_depths: list[int] = []
    spot_sizes: list[int] = []
    spot_available = _spot_available()

    header = f"{'reqid':50s} {'len':>5} {'ft_sz':>6} {'ft_dp':>6} {'pt_sz':>6} {'pt_dp':>6} {'spot_sz':>8} {'spot_class':>12}"
    print(header)
    print("-" * len(header))

    for req in fi.requirements:
        ft_node = parse_ltl(req.ft_formula)
        pt_node = parse_ltl(req.pt_formula)
        length = len(req.ft_formula)
        ft_size, ft_depth = ast_size(ft_node), temporal_depth(ft_node)
        pt_size, pt_depth = ast_size(pt_node), temporal_depth(pt_node)

        spot_size_text, spot_class_text = "n/a", "n/a"
        if spot_available:
            try:
                spot_result = spot_complexity(req.ft_formula, fi.variables)
                spot_size_text, spot_class_text = str(spot_result.ast_size), spot_result.hierarchy_class
                spot_sizes.append(spot_result.ast_size)
            except SpotComplexityError as exc:
                spot_class_text = f"error: {exc}"[:12]

        lengths.append(length)
        ft_sizes.append(ft_size)
        ft_depths.append(ft_depth)
        pt_sizes.append(pt_size)
        pt_depths.append(pt_depth)

        print(
            f"{req.reqid:50s} {length:5d} {ft_size:6d} {ft_depth:6d} {pt_size:6d} {pt_depth:6d} "
            f"{spot_size_text:>8} {spot_class_text:>12}"
        )

    print()
    print(_averages("length   ", lengths))
    print(_averages("ft_size  ", ft_sizes))
    print(_averages("ft_depth ", ft_depths))
    print(_averages("pt_size  ", pt_sizes))
    print(_averages("pt_depth ", pt_depths))
    if spot_sizes:
        print(_averages("spot_size", spot_sizes))
    else:
        print("spot_size: Spot (ltlfilt) not installed on this machine -- skipped.")


if __name__ == "__main__":
    main()

"""The AST-based complexity metrics, kept alongside (not replacing) core/complexity.py's
operators + 0.5 x variables score:

  - AST size and temporal depth from ltl_ast.py's own parser, for both the pt and ft forms;
  - Spot's AST size and Manna-Pnueli hierarchy class from spot_complexity.py, ft only (Spot
    can't parse past-time operators).

A metric that can't be computed for a formula (it doesn't parse, Spot isn't installed, Spot
can't represent one of its atoms) is None, never a guessed number."""

from __future__ import annotations

from dataclasses import dataclass

from ltlsplitter.core.ltl_ast import LtlParseError, ast_size, parse_ltl, temporal_depth
from ltlsplitter.core.models import Variable
from ltlsplitter.core.spot_complexity import SpotComplexityError, spot_complexity


@dataclass(frozen=True)
class AstComplexity:
    ast_size_pt: int | None = None
    temporal_depth_pt: int | None = None
    ast_size_ft: int | None = None
    temporal_depth_ft: int | None = None
    spot_size_ft: int | None = None
    spot_class_ft: str | None = None


def _parsed_metrics(formula: str) -> tuple[int | None, int | None]:
    if not formula:
        return None, None
    try:
        node = parse_ltl(formula)
    except LtlParseError:
        return None, None
    return ast_size(node), temporal_depth(node)


def ast_complexity(
    pt_formula: str, ft_formula: str, variables: list[Variable] | None = None, with_spot: bool = True,
) -> AstComplexity:
    """`with_spot=False` skips the Spot call (the parser metrics take about a millisecond;
    Spot's class can take its full 30 s timeout on large bounded formulas)."""
    size_pt, depth_pt = _parsed_metrics(pt_formula)
    size_ft, depth_ft = _parsed_metrics(ft_formula)
    spot_size = spot_class = None
    if ft_formula and with_spot:
        try:
            spot = spot_complexity(ft_formula, variables or [])
            spot_size, spot_class = spot.ast_size, spot.hierarchy_class
        except (SpotComplexityError, OSError, ValueError):
            pass
    return AstComplexity(size_pt, depth_pt, size_ft, depth_ft, spot_size, spot_class)


def _fmt(value) -> str:
    return "n/a" if value is None else str(value)


def describe(c: AstComplexity, with_spot: bool = True) -> str:
    """One line for display, e.g. "pt size 7, depth 1 | ft size 7, depth 1 | Spot size 7, safety"."""
    text = (
        f"pt size {_fmt(c.ast_size_pt)}, depth {_fmt(c.temporal_depth_pt)} | "
        f"ft size {_fmt(c.ast_size_ft)}, depth {_fmt(c.temporal_depth_ft)}"
    )
    if with_spot:
        text += f" | Spot size {_fmt(c.spot_size_ft)}, {_fmt(c.spot_class_ft)}"
    return text

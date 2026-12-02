""""Option 2" of the two academically-grounded complexity metrics discussed as a replacement
for the ladder fixture's current `len(formula)` proxy: rather than parsing the formula by hand
(see ltl_ast.py's "option 1"), shell out to Spot's `ltlfilt` and let Spot's own formula engine
report the formula's AST size (`%s`) and its Manna-Pnueli/Chang-Manna-Pnueli safety-progress
hierarchy class (`%h`: guarantee/safety/obligation/recurrence/persistence/reactivity -- see
https://spot.lre.epita.fr/hierarchy.html) directly, via `--format`.

ft formulas only, same restriction `equivalence_check.py`'s `_check_tautology_spot` already
documents and works around: Spot's LTL parser is future-LTL/omega-automata only and does not
accept this project's past-time (H/O/S/Y) formulas at all ("syntax error, unexpected opening
parenthesis", confirmed against the real binary there). Typed comparisons ("x > 10", "mode = 0")
are quoted as one opaque atomic proposition the same way, reusing `extract_typed_comparisons` --
Spot's grammar only accepts bare-identifier atomic propositions otherwise.

CAVEAT, carried over honestly rather than silently assumed: `%s`/`%h` as format codes for
ltlfilt are not yet confirmed against a real Spot binary from this machine (no Spot install
here -- see splitter_complexity_ladder.json's test module docstring for the same standing
limitation on Strix/Kind2). If either code is wrong, `ltlfilt` itself will say so (a nonzero
exit or an "unknown format sequence" message on stderr, not a silently-wrong number) --
`_run_ltlfilt_format` surfaces that verbatim as a `SpotComplexityError` rather than guessing.
Confirm both codes for real on a machine with Spot installed (e.g. the Linux box referenced in
this project's history) before trusting this module's numbers."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass

from ltlsplitter.core.models import Variable, VariableType
from ltlsplitter.core.realizability import ToolNotFoundError, _find_binary
from ltlsplitter.core.typed_atoms import extract_typed_comparisons

_SUBPROCESS_TIMEOUT_SECONDS = 30
_FIELD_SEPARATOR = "␟"  # unlikely to ever appear in a hierarchy-class name or a number


class SpotComplexityError(RuntimeError):
    """Spot either isn't installed, or `ltlfilt` rejected the formula/format string -- never
    raised for a merely-unexpected-looking (but successfully computed) result."""


@dataclass(frozen=True)
class SpotComplexity:
    ast_size: int
    """Spot's own node count for the formula (`spot::formula::size()` via `ltlfilt --format=%s`).
    Spot formulas are internally a DAG with subformula sharing, not a plain tree, so this can be
    *smaller* than ltl_ast.ast_size's plain-tree count for a formula that repeats a sub-formula
    (e.g. mode-dispatch rungs reusing "(mode = 0)") -- a real, meaningful difference between the
    two options to compare, not a bug in either one."""

    hierarchy_class: str
    """One of Spot's six Manna-Pnueli/Chang-Manna-Pnueli classes (lowercase, as `%h` prints
    them): guarantee, safety, obligation, recurrence, persistence, reactivity."""


def _quote_typed_comparisons(formula: str, variables: list[Variable]) -> str:
    """Mirrors equivalence_check.py's `_check_tautology_spot` quoting exactly: Spot's LTL parser
    only accepts bare-identifier atomic propositions, but does accept a double-quoted string as
    one opaque atomic proposition, so each "variable OP literal"/"variable OP variable"
    comparison is quoted in place."""
    typed_names = {v.name for v in variables if v.type != VariableType.BOOL}
    comparisons, leftover = extract_typed_comparisons(formula, typed_names)
    if leftover:
        raise SpotComplexityError(
            "Spot only supports purely-boolean atomic propositions or simple \"variable OP "
            "literal\"/\"variable OP variable\" comparisons -- couldn't handle: "
            f"{', '.join(leftover)}."
        )
    quoted = formula
    for comparison in comparisons:
        quoted = quoted.replace(comparison.text, f'"{comparison.text}"')
    return quoted


def _run_ltlfilt_format(formula: str, fmt: str) -> str:
    try:
        ltlfilt = _find_binary("SPOT_LTLFILT_PATH", "ltlfilt")
    except ToolNotFoundError as exc:
        raise SpotComplexityError(str(exc)) from exc

    # Deliberately no "-q" here (unlike equivalence_check.py's `_check_tautology_spot`) --
    # "-q" suppresses the very `--format` output this function exists to capture; it only
    # makes sense when a caller cares about the exit code alone.
    result = subprocess.run(
        [str(ltlfilt), "-f", formula, f"--format={fmt}"],
        capture_output=True, text=True, timeout=_SUBPROCESS_TIMEOUT_SECONDS, stdin=subprocess.DEVNULL,
    )
    if result.returncode not in (0, 1) or result.stderr.strip():
        output = (result.stdout + result.stderr).strip()
        raise SpotComplexityError(f"ltlfilt failed on format {fmt!r}:\n{output[-1500:]}")
    return result.stdout.strip()


def spot_complexity(ft_formula: str, variables: list[Variable]) -> SpotComplexity:
    """Computes both metrics in a single `ltlfilt` call. Raises `SpotComplexityError` if Spot
    isn't installed, if the formula uses anything Spot's boolean-only atomic-proposition model
    can't represent, or if `ltlfilt` itself rejects the `%s`/%h` format codes (see the module
    docstring's caveat) -- never returns a silently-wrong number."""
    quoted = _quote_typed_comparisons(ft_formula, variables)
    output = _run_ltlfilt_format(quoted, f"%s{_FIELD_SEPARATOR}%h")
    try:
        size_text, hierarchy_class = output.split(_FIELD_SEPARATOR)
        return SpotComplexity(ast_size=int(size_text), hierarchy_class=hierarchy_class.strip())
    except ValueError as exc:
        raise SpotComplexityError(f"couldn't parse ltlfilt's output: {output!r}") from exc

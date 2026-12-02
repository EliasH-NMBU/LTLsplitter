"""Tests for spot_complexity.py -- "option 2" of the two complexity metrics implemented to
compare against each other (see ltl_ast.py/test_ltl_ast.py and
test_splitter_complexity_ladder.py's test_ast_size_increases_monotonically for "option 1", the
hand-rolled parser). All marked @requires_spot and SKIPPED on this machine (no Spot install
here) -- written to be run for real on a machine that has Spot (e.g. the Linux box this
project's history already used to confirm Strix/Kind2 behavior). See spot_complexity.py's
module docstring for the standing caveat: the `%s`/`%h` ltlfilt format codes this module relies
on are not yet confirmed against a real binary from anywhere in this project's history, unlike
most of this project's other tool integrations."""

from pathlib import Path

from .conftest import requires_spot

from ltlsplitter.core.fret_import import import_fret_file
from ltlsplitter.core.models import Variable, VariableRole, VariableType
from ltlsplitter.core.spot_complexity import SpotComplexityError, spot_complexity

_FIXTURE = Path(__file__).parent / "fixtures" / "ladders" / "splitter_complexity_ladder.json"


@requires_spot
def test_simplest_requirement_has_a_small_guarantee_or_safety_hierarchy_class():
    """SC01 ("G (a -> (e & f))") is a plain safety/guarantee-shaped implication -- the floor of
    the ladder should land in one of Spot's two least-complex hierarchy classes, not something
    exotic like reactivity."""
    fi = import_fret_file(_FIXTURE)
    req = fi.requirement("SC01_shared_trigger_pair")

    result = spot_complexity(req.ft_formula, fi.variables)

    assert result.hierarchy_class in ("guarantee", "safety")


@requires_spot
def test_hardest_requirement_is_at_least_as_complex_as_the_simplest():
    """Not a strict hierarchy-ordering assertion (several of this ladder's intermediate rungs
    mix safety-shaped mode-dispatch with recurrence-shaped until/bounded-response obligations,
    so the hierarchy class alone isn't a total order this fixture is guaranteed to climb
    smoothly through) -- just a floor-vs-ceiling sanity check that SC25 isn't somehow reported
    as *simpler* than SC01."""
    fi = import_fret_file(_FIXTURE)
    simplest = spot_complexity(fi.requirement("SC01_shared_trigger_pair").ft_formula, fi.variables)
    hardest = spot_complexity(fi.requirement("SC25_everything_intertwined").ft_formula, fi.variables)

    assert hardest.ast_size >= simplest.ast_size


@requires_spot
def test_spot_ast_size_increases_monotonically():
    """Spot's own node count, same shape of assertion as ltl_ast.ast_size's. Run this
    side-by-side with that test once Spot is actually installed somewhere -- see
    SpotComplexity.ast_size's docstring for why Spot's DAG-sharing can legitimately report a
    *smaller* number than the hand-rolled parser's plain-tree count for formulas that repeat a
    sub-formula (several of this ladder's mode-dispatch rungs do, e.g. "(mode = 0)" recurring)."""
    fi = import_fret_file(_FIXTURE)
    sizes = [spot_complexity(req.ft_formula, fi.variables).ast_size for req in fi.requirements]

    first_quarter_avg = sum(sizes[:5]) / 5
    last_quarter_avg = sum(sizes[-5:]) / 5
    assert last_quarter_avg > first_quarter_avg


@requires_spot
def test_typed_comparison_is_quoted_not_rejected():
    """Regression guard for the quoting this module borrows from
    equivalence_check.py's _check_tautology_spot -- "(mode = 0)" must be accepted as one opaque
    atomic proposition, not raise SpotComplexityError."""
    variables = [
        Variable(name="mode", type=VariableType.INT, role=VariableRole.INPUT),
        Variable(name="e", type=VariableType.BOOL, role=VariableRole.OUTPUT),
    ]
    try:
        result = spot_complexity("(G ((mode = 0) -> e))", variables)
    except SpotComplexityError as exc:
        raise AssertionError(f"typed comparison should have been quoted, not rejected: {exc}") from exc
    assert result.ast_size > 0

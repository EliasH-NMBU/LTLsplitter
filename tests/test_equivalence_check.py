import subprocess

import pytest

from .conftest import requires_kind2, requires_nuxmv, requires_spin, requires_spot

from ltlsplitter.core.equivalence_check import (
    _check_tautology_nuxmv,
    _check_tautology_spin,
    _check_tautology_spot,
    _is_trivial_tautology,
    _substitute_internal_variables,
    _TautologyCheck,
    validate_decomposition,
)
from ltlsplitter.core.models import SubFormula, Variable, VariableRole, VariableType

_XY = [Variable(name="x", type=VariableType.BOOL), Variable(name="y", type=VariableType.BOOL)]


def test_substitute_internal_variables_replaces_bare_name_with_parenthesized_expression():
    dgt_3 = Variable(name="dgt_3", type=VariableType.BOOL, role=VariableRole.INTERNAL, assignment="distance > 3")
    result = _substitute_internal_variables("(G dgt_3) <-> (G (distance > 3))", [dgt_3])
    assert result == "(G (distance > 3)) <-> (G (distance > 3))"


def test_substitute_internal_variables_does_not_touch_unrelated_identifiers():
    # "dgt_3" must not match inside "dgt_30" or similar -- word-boundary matching, not a substring one.
    dgt_3 = Variable(name="dgt_3", type=VariableType.BOOL, role=VariableRole.INTERNAL, assignment="x")
    result = _substitute_internal_variables("dgt_30 & dgt_3", [dgt_3])
    assert result == "dgt_30 & (x)"


def test_substitute_internal_variables_leaves_formula_unchanged_with_no_internal_variables():
    a = Variable(name="a", type=VariableType.BOOL, role=VariableRole.INPUT)
    formula = "(G (a -> a))"
    assert _substitute_internal_variables(formula, [a]) == formula


def test_substitute_internal_variables_handles_a_chain_of_internal_variables():
    # Not confirmed in any real FRET export, but not ruled out: an Internal variable defined in
    # terms of another Internal variable.
    base = Variable(name="dgt_3", type=VariableType.BOOL, role=VariableRole.INTERNAL, assignment="distance > 3")
    derived = Variable(name="far", type=VariableType.BOOL, role=VariableRole.INTERNAL, assignment="dgt_3 & other")
    result = _substitute_internal_variables("far", [base, derived])
    assert result == "((distance > 3) & other)"


def test_is_trivial_tautology_detects_identical_sides():
    assert _is_trivial_tautology("(G (x -> y)) <-> (G (x -> y))") is True


def test_is_trivial_tautology_rejects_different_sides():
    assert _is_trivial_tautology("(G (x -> y)) <-> (G x)") is False


def test_is_trivial_tautology_ignores_repeated_whitespace_differences():
    # Collapses repeated whitespace (not full removal -- that would risk merging adjacent
    # tokens, e.g. "G a" and "Ga" comparing equal, which isn't the intent).
    assert _is_trivial_tautology("(G (x -> y)) <-> (G  (x  ->   y))") is True


def test_is_trivial_tautology_does_not_merge_adjacent_tokens():
    assert _is_trivial_tautology("(G a) <-> (Ga)") is False


def test_spot_rejects_unsupported_compound_arithmetic_upfront_without_needing_the_binary():
    # No @requires_spot -- this guard runs before any subprocess call, so it's testable
    # regardless of whether Spot happens to be installed. "distance + 1 > 3" isn't a simple
    # "variable OP literal" comparison, so it's still out of scope.
    distance = [Variable(name="distance", type=VariableType.INT)]
    result = _check_tautology_spot("G (distance + 1 > 3)", distance)
    assert result.status == "error"
    assert "distance" in result.details


def test_spin_rejects_unsupported_compound_arithmetic_upfront_without_needing_the_binary():
    distance = [Variable(name="distance", type=VariableType.INT)]
    result = _check_tautology_spin("G (distance + 1 > 3)", distance)
    assert result.status == "error"
    assert "distance" in result.details


@requires_nuxmv
def test_nuxmv_recognizes_tautology():
    result = _check_tautology_nuxmv("(G (x -> y)) <-> (G (x -> y))", _XY)
    assert result.status == "tautology"


@requires_nuxmv
def test_nuxmv_recognizes_non_tautology():
    result = _check_tautology_nuxmv("(G (x -> y)) <-> (F x)", _XY)
    assert result.status == "not_tautology"


@requires_nuxmv
def test_nuxmv_substitutes_internal_variable_via_define():
    distance = Variable(name="distance", type=VariableType.INT, role=VariableRole.INPUT, min_value=0, max_value=10)
    dgt_3 = Variable(
        name="dgt_3", type=VariableType.BOOL, role=VariableRole.INTERNAL, assignment="distance > 3",
    )
    # dgt_3 is wired to mean "distance > 3", so (G dgt_3) should be equivalent to (G (distance > 3)).
    result = _check_tautology_nuxmv("(G dgt_3) <-> (G (distance > 3))", [distance, dgt_3])
    assert result.status == "tautology"


@requires_nuxmv
def test_nuxmv_missing_binary_is_an_error_not_a_logical_result(monkeypatch):
    monkeypatch.setenv("NUXMV_PATH", "/definitely/not/a/real/path/nuXmv")
    # Not a self-identical formula -- that would hit the _is_trivial_tautology fast path before
    # ever looking for the binary, which isn't what this test means to exercise.
    result = _check_tautology_nuxmv("(G x) <-> (F x)", _XY)
    assert result.status == "error"


def _raise_timeout(*_args, **_kwargs):
    raise subprocess.TimeoutExpired(cmd="tool", timeout=120)


@requires_nuxmv
def test_nuxmv_timeout_is_an_error_not_an_uncaught_crash(monkeypatch):
    # Regression test: an uncaught subprocess.TimeoutExpired used to propagate all the way out
    # of validate_decomposition, discarding Spot/SPIN's already-computed results too, not just
    # nuXmv's -- confirmed by hand against a real formula shape that makes `spin -f` itself
    # (translating the formula, before any model-checking) hang for minutes. Mocked here rather
    # than waiting out a real 120s timeout.
    monkeypatch.setattr("ltlsplitter.core.equivalence_check._run", _raise_timeout)
    result = _check_tautology_nuxmv("(G x) <-> (F x)", _XY)
    assert result.status == "error"
    assert "timed out" in result.details.lower()


@requires_spot
def test_spot_timeout_is_an_error_not_an_uncaught_crash(monkeypatch):
    monkeypatch.setattr("ltlsplitter.core.equivalence_check._run", _raise_timeout)
    result = _check_tautology_spot("(G x) <-> (F x)", _XY)
    assert result.status == "error"
    assert "timed out" in result.details.lower()


@requires_spin
def test_spin_timeout_during_spin_f_is_an_error_not_an_uncaught_crash(monkeypatch):
    # This is the real case: `spin -f` (the never-claim translation step, before any model or
    # pan subprocess is even built) is what hung for minutes on the real formula this was found
    # with -- confirmed by hand, not a synthetic worry.
    monkeypatch.setattr("ltlsplitter.core.equivalence_check._run", _raise_timeout)
    result = _check_tautology_spin("(G x) <-> (F x)", _XY)
    assert result.status == "error"
    assert "timed out" in result.details.lower()


@requires_spot
def test_spot_recognizes_tautology():
    # Spot's LTL parser doesn't support past-time operators (H/O/S/Y) -- confirmed against the
    # real binary, not assumed -- so, unlike nuXmv, Spot validates future-time formulas.
    result = _check_tautology_spot("(G (x -> y)) <-> (G (x -> y))", _XY)
    assert result.status == "tautology"


@requires_spot
def test_spot_recognizes_non_tautology():
    result = _check_tautology_spot("(G (x -> y)) <-> (F x)", _XY)
    assert result.status == "not_tautology"


@requires_spot
def test_spot_handles_typed_comparisons_via_quoting():
    # Spot's LTL grammar rejects "state = 1" as a bare token, but accepts a double-quoted
    # string as one opaque atomic proposition -- confirmed against the real binary -- so a
    # typed comparison no longer needs to be rejected outright the way it used to be.
    state = [Variable(name="state", type=VariableType.INT)]
    result = _check_tautology_spot("(G (state = 1)) <-> (G (state = 1))", state)
    assert result.status == "tautology"
    result = _check_tautology_spot("(G (state = 1)) <-> (G (state = 2))", state)
    assert result.status == "not_tautology"


@requires_spot
def test_spot_handles_variable_to_variable_comparisons_via_quoting():
    # Regression test: "y = mode" (both sides typed variables, not "variable OP literal") used
    # to be left out of extract_typed_comparisons's match entirely, so both "y" and "mode"
    # leaked through as unmatched leftover tokens and the check errored out -- confirmed by hand
    # nuXmv passes this exact case already (it models typed variables natively), so Spot
    # erroring on it was a real, avoidable gap, not a fundamental limitation.
    mode = Variable(name="mode", type=VariableType.INT)
    y = Variable(name="y", type=VariableType.INT)
    result = _check_tautology_spot("(G (y = mode)) <-> (G (y = mode))", [mode, y])
    assert result.status == "tautology"
    f = Variable(name="f", type=VariableType.BOOL)
    result = _check_tautology_spot("(G (y = mode)) <-> (G ((y = mode) & (F f)))", [mode, y, f])
    assert result.status == "not_tautology"


@requires_spot
def test_spot_substitutes_internal_variable():
    # Regression test: neither Spot nor SPIN have a model/DEFINE concept of their own, so
    # without substituting an Internal variable's defining expression first, both treated it as
    # an *independent* free proposition, decoupled from the real variable it's derived from --
    # confirmed by hand this produced a false "not tautology" for exactly this case, which
    # nuXmv's DEFINE-based substitution (test_nuxmv_substitutes_internal_variable_via_define)
    # already got right.
    distance = Variable(name="distance", type=VariableType.INT, role=VariableRole.INPUT)
    dgt_3 = Variable(name="dgt_3", type=VariableType.BOOL, role=VariableRole.INTERNAL, assignment="distance > 3")
    result = _check_tautology_spot("(G dgt_3) <-> (G (distance > 3))", [distance, dgt_3])
    assert result.status == "tautology"
    # dgt_3 means "distance > 3", not "distance > 5" -- the fix must not make every comparison
    # involving dgt_3 trivially pass.
    result = _check_tautology_spot("(G dgt_3) <-> (G (distance > 5))", [distance, dgt_3])
    assert result.status == "not_tautology"


@requires_spin
def test_spin_substitutes_internal_variable():
    distance = Variable(name="distance", type=VariableType.INT, role=VariableRole.INPUT)
    dgt_3 = Variable(name="dgt_3", type=VariableType.BOOL, role=VariableRole.INTERNAL, assignment="distance > 3")
    result = _check_tautology_spin("(G dgt_3) <-> (G (distance > 3))", [distance, dgt_3])
    assert result.status == "tautology"
    result = _check_tautology_spin("(G dgt_3) <-> (G (distance > 5))", [distance, dgt_3])
    assert result.status == "not_tautology"


@requires_spin
def test_spin_recognizes_tautology():
    result = _check_tautology_spin("(G (x -> y)) <-> (G (x -> y))", _XY)
    assert result.status == "tautology"


@requires_spin
def test_spin_recognizes_non_tautology():
    result = _check_tautology_spin("(G (x -> y)) <-> (F x)", _XY)
    assert result.status == "not_tautology"


@requires_spin
def test_spin_handles_typed_comparisons_with_a_properly_ranged_domain():
    # SPIN's own LTL parser actually accepts "state = 1" as a literal atomic proposition
    # (confirmed against the real binary) -- the bug this project had was never SPIN's parser,
    # it was this project's own Promela model generator declaring every variable as `bool`
    # regardless, silently collapsing a typed variable's real range.
    state = [Variable(name="state", type=VariableType.INT)]
    result = _check_tautology_spin("(G (state = 1)) <-> (G (state = 2))", state)
    assert result.status == "not_tautology"


@requires_spin
def test_spin_handles_xor():
    # Regression test: spin -f carries "xor" through verbatim into the never claim's guards,
    # the same way it does with comparisons -- but unlike "=" (rewritten to "=="), nothing
    # rewrote "xor" into valid Promela (which has no "xor" keyword), so spin -a rejected the
    # generated model with a syntax error ("near 'xor'") for any formula using a mutual-
    # exclusivity clause like "(mode = 0) xor (mode = 1)". Fixed by rewriting "xor" to "!="
    # (the same boolean function for boolean-valued operands) in the never-claim text.
    mode = Variable(name="mode", type=VariableType.INT, role=VariableRole.INPUT)
    formula = "(G (((mode = 0) xor (mode = 1)) xor (mode = 2)))"
    result = _check_tautology_spin(f"{formula} <-> {formula}", [mode])
    assert result.status == "tautology"

    result = _check_tautology_spin(f"{formula} <-> (G ((mode = 0) xor (mode = 1)))", [mode])
    assert result.status == "not_tautology"


@requires_spin
def test_spin_handles_variable_to_variable_comparisons_with_a_widened_domain():
    # Regression test: "y = mode" (both sides typed, not "variable OP literal") used to be
    # rejected outright as an unsupported shape. Fixed via `_promela_model` widening each
    # linked variable's domain to include the values the OTHER side is known to take (e.g. "y"
    # here gets mode's {0,1,2} too, not just its own, otherwise narrower side) -- confirmed by
    # hand that without the widening, SPIN's search can stay too narrow to ever find a real
    # counterexample, which would have made the non-tautology case below silently misreport
    # "tautology" instead.
    mode = Variable(name="mode", type=VariableType.INT)
    y = Variable(name="y", type=VariableType.INT)
    f = Variable(name="f", type=VariableType.BOOL)
    formula_with_mode_domain = "(G (y = mode)) <-> (G (y = mode))"
    result = _check_tautology_spin(formula_with_mode_domain, [mode, y])
    assert result.status == "tautology"

    result = _check_tautology_spin(
        "(G ((y = mode) & ((mode = 0) | (mode = 1) | (mode = 2)))) <-> "
        "(G (((y = mode) & (F f)) & ((mode = 0) | (mode = 1) | (mode = 2))))",
        [mode, y, f],
    )
    assert result.status == "not_tautology"


@requires_spin
def test_spin_non_tautology_unrelated_boolean_atoms():
    # Regression test: confirmed empirically that without trying more than one starting-value
    # combination, SPIN's never claim can get stuck at the very first (Promela-default) state
    # and silently misreport "tautology" for genuinely different formulas -- reproduced with
    # both unrelated atoms and negated atoms, which need opposite starting points.
    ab = [Variable(name="a", type=VariableType.BOOL), Variable(name="b", type=VariableType.BOOL)]
    assert _check_tautology_spin("(G a) <-> (G b)", ab).status == "not_tautology"
    assert _check_tautology_spin("(G (!a)) <-> (G (!b))", ab).status == "not_tautology"
    assert _check_tautology_spin("(G (a & b)) <-> (G b)", ab).status == "not_tautology"


@requires_kind2
def test_validate_decomposition_module_imports_cleanly():
    # kind2_check isn't exercised by this file directly, but requires_kind2 confirms the
    # project's conftest marker set stays consistent as tools are added.
    assert True


def test_validate_decomposition_builds_conjunction_and_nondegeneracy_checks(monkeypatch):
    """Orchestration-only test: each tool's tautology check is stubbed so this exercises
    validate_decomposition's formula-building and result-aggregation logic independent of
    which tools happen to be installed."""
    seen_formulas = []

    def fake_check(formula, variables):
        seen_formulas.append(formula)
        return _TautologyCheck("tautology")

    monkeypatch.setattr("ltlsplitter.core.equivalence_check._check_tautology_nuxmv", fake_check)
    monkeypatch.setattr("ltlsplitter.core.equivalence_check._check_tautology_spot", fake_check)
    monkeypatch.setattr("ltlsplitter.core.equivalence_check._check_tautology_spin", fake_check)

    sub_formulas = [
        SubFormula(id="r1.1", pt_formula="(H a)", ft_formula="(G a)"),
        SubFormula(id="r1.2", pt_formula="(H b)", ft_formula="(G b)"),
    ]
    result = validate_decomposition("(H (a & b))", "(G (a & b))", sub_formulas, [])

    assert len(result.equivalence) == 3
    assert all(r.passed for r in result.equivalence)
    assert set(result.nondegeneracy.keys()) == {"r1.1", "r1.2"}
    # all stubbed "tautology" -> every sub-formula looks (wrongly, per the stub) equivalent to
    # the original, so non-degeneracy should report that as a FAIL (passed=False), not a pass.
    assert all(not r.passed for results in result.nondegeneracy.values() for r in results)
    conjunction_check = next(f for f in seen_formulas if "<->" in f and "&" in f.split("<->")[1])
    assert "(H (a & b))" in conjunction_check
    assert "(H a)" in conjunction_check and "(H b)" in conjunction_check


def test_validate_decomposition_skips_nondegeneracy_for_single_formula(monkeypatch):
    monkeypatch.setattr(
        "ltlsplitter.core.equivalence_check._check_tautology_nuxmv", lambda f, v: _TautologyCheck("tautology")
    )
    monkeypatch.setattr(
        "ltlsplitter.core.equivalence_check._check_tautology_spot", lambda f, v: _TautologyCheck("tautology")
    )
    monkeypatch.setattr(
        "ltlsplitter.core.equivalence_check._check_tautology_spin", lambda f, v: _TautologyCheck("tautology")
    )

    sub_formulas = [SubFormula(id="r1", pt_formula="(H a)", ft_formula="(G a)")]
    result = validate_decomposition("(H a)", "(G a)", sub_formulas, [])

    assert result.nondegeneracy == {}
    # nothing to check non-degeneracy against with a single (unsplit) formula, so all_passed
    # depends only on equivalence here.
    assert result.all_passed is True


def test_validate_decomposition_fast_path_for_literally_unchanged_single_formula():
    """When a single sub-formula is an exact textual copy of the original (the common
    "no split happened" case), the equivalence check should short-circuit via
    `_is_trivial_tautology` rather than invoking any external tool -- this is what makes that
    common case immune to SPIN's "stuck at the first state" ambiguity. No @requires_* markers:
    nothing here should touch a subprocess at all."""
    sub_formulas = [SubFormula(id="r1", pt_formula="(H a)", ft_formula="(G a)")]
    result = validate_decomposition("(H a)", "(G a)", sub_formulas, [])

    assert all(r.passed for r in result.equivalence)


# -- UseCase6 regressions: checks that only looked at the first step ---------------------------

_UC6_VARS = [Variable(name="u", type=VariableType.BOOL), Variable(name="d", type=VariableType.BOOL)]
_UC6_PT = "((H (! u)) | (! ((! d) S ((! d) & (u & ((Y (! u)) | (! (Y TRUE))))))))"
_UC6_FT = "((G (((! u) & (X u)) -> (X (F d)))) & (u -> (F d)))"
_UC6_EDGE = SubFormula("r.1", "(! ((! d) S ((! d) & (u & (Y (! u))))))", "(G (((! u) & (X u)) -> (X (F d))))")
_UC6_INIT = SubFormula("r.2", "(! ((! d) S ((! d) & (u & (! (Y TRUE))))))", "(u -> (F d))")


@requires_nuxmv
@requires_spot
@requires_spin
def test_fret_when_pattern_split_into_edge_and_initial_case_validates_on_every_tool():
    """UC6_R_16's real split. nuXmv used to compare the pt forms only at step 0 (calling the
    initial-case part alone equivalent to the whole), and SPIN's model only ever started from
    all-true/all-false (calling the edge-case part alone equivalent)."""
    result = validate_decomposition(_UC6_PT, _UC6_FT, [_UC6_EDGE, _UC6_INIT], _UC6_VARS)

    assert [(r.tool, r.passed) for r in result.equivalence] == [("nuXmv", True), ("Spot", True), ("SPIN", True)]
    for sub_id, results in result.nondegeneracy.items():
        assert all(r.passed for r in results), (sub_id, [(r.tool, r.details[:200]) for r in results])
    assert result.all_passed


@requires_nuxmv
def test_nuxmv_checks_pt_equivalence_at_every_step_not_only_the_first():
    """Equal at step 0 (both say "u held at the first step implies d since"), different later."""
    result = validate_decomposition(_UC6_PT, _UC6_FT, [_UC6_INIT], _UC6_VARS)
    assert next(r for r in result.equivalence if r.tool == "nuXmv").passed is False


@requires_spin
def test_spin_finds_counterexamples_at_the_first_step():
    # Fails only at step 0 with u true and d false forever -- not reachable from a fixed
    # all-true or all-false start.
    assert _check_tautology_spin("(u -> (F d)) <-> (G (((! u) & (X u)) -> (X (F d))))", _UC6_VARS).status == "not_tautology"
    assert _check_tautology_spin("u", _UC6_VARS).status == "not_tautology"
    assert _check_tautology_spin("(! u) | u", _UC6_VARS).status == "tautology"


@requires_nuxmv
def test_numeric_declared_variable_used_as_boolean_gives_a_readable_nuxmv_error():
    check = _check_tautology_nuxmv("(! d) <-> (! d & TRUE)", [Variable(name="d", type=VariableType.INT)])
    assert check.status == "error"
    assert "declared as a number" in check.details


@requires_spin
def test_spin_handles_capitalised_variable_names():
    """SPIN's LTL parser rejects propositions starting with an uppercase letter (UseCase6's
    IMUFail, ParallelGuidanceMode, ...) -- they're aliased for SPIN only."""
    variables = [Variable(name="IMUFail", type=VariableType.BOOL), Variable(name="stop", type=VariableType.BOOL)]
    original = "((G (((! IMUFail) & (X IMUFail)) -> (X (F stop)))) & (IMUFail -> (F stop)))"

    assert _check_tautology_spin(f"({original}) <-> ((IMUFail -> (F stop)))", variables).status == "not_tautology"
    assert _check_tautology_spin("(! IMUFail) | IMUFail", variables).status == "tautology"


def test_validate_decomposition_times_each_tool_and_the_whole_run(monkeypatch):
    from ltlsplitter.core import equivalence_check as ec
    from ltlsplitter.core.models import SubFormula

    monkeypatch.setattr(ec, "_check_tautology_nuxmv", lambda f, v: ec._TautologyCheck("error", "nuXmv timed out after 120s."))
    monkeypatch.setattr(ec, "_check_tautology_spot", lambda f, v: ec._TautologyCheck("tautology", ""))
    monkeypatch.setattr(ec, "_check_tautology_spin", lambda f, v: ec._TautologyCheck("not_tautology", ""))
    subs = [SubFormula("r1.1", "(H a)", "(G a)"), SubFormula("r1.2", "(H b)", "(G b)")]

    v = ec.validate_decomposition("(H (a & b))", "(G (a & b))", subs, [])

    assert v.seconds is not None and v.seconds >= 0
    assert all(r.seconds is not None for r in v.equivalence)
    assert [r.timed_out for r in v.equivalence] == [True, False, False]
    assert all(r.seconds is not None for rs in v.nondegeneracy.values() for r in rs)


def test_budget_kills_the_whole_process_group_even_when_a_grandchild_holds_the_pipe():
    """The hang this replaces: run(timeout=) killed only `sh`, then waited forever for the
    pipe a backgrounded grandchild still held open."""
    import time as _time
    from ltlsplitter.core import equivalence_check as ec

    token = ec._budget.set(ec._Budget.start(0.5))
    start = _time.monotonic()
    try:
        with pytest.raises(subprocess.TimeoutExpired):
            ec._run(["sh", "-c", "sleep 30 & sleep 30"])
    finally:
        ec._budget.reset(token)
    assert _time.monotonic() - start < 5


def test_budget_is_shared_by_every_process_of_one_check():
    import time as _time
    from ltlsplitter.core import equivalence_check as ec

    token = ec._budget.set(ec._Budget.start(1.0))
    start = _time.monotonic()
    try:
        ec._run(["sleep", "0.6"])
        with pytest.raises(subprocess.TimeoutExpired):
            ec._run(["sleep", "0.6"])  # would fit on its own, not in what's left
    finally:
        ec._budget.reset(token)
    assert _time.monotonic() - start < 3


def test_cancel_stops_a_running_tool_and_the_validation():
    import threading
    import time as _time
    from ltlsplitter.core import equivalence_check as ec

    cancel = threading.Event()
    threading.Timer(0.3, cancel.set).start()
    token = ec._budget.set(ec._Budget.start(60, cancel))
    start = _time.monotonic()
    try:
        with pytest.raises(ec.ValidationCancelled):
            ec._run(["sleep", "30"])
    finally:
        ec._budget.reset(token)
    assert _time.monotonic() - start < 5

    with pytest.raises(ec.ValidationCancelled):
        ec.validate_decomposition("(H a)", "(G a)", [], [], cancel=cancel)


def test_validate_decomposition_hands_the_timeout_to_every_tool_check(monkeypatch):
    from ltlsplitter.core import equivalence_check as ec
    from ltlsplitter.core.models import SubFormula

    seen = []

    def fake(f, v):
        seen.append(ec._budget.get().seconds)
        return ec._TautologyCheck("not_tautology", "")

    for name in ("_check_tautology_nuxmv", "_check_tautology_spot", "_check_tautology_spin"):
        monkeypatch.setattr(ec, name, fake)
    subs = [SubFormula("r1.1", "(H a)", "(G a)"), SubFormula("r1.2", "(H b)", "(G b)")]
    v = ec.validate_decomposition("(H (a & b))", "(G (a & b))", subs, [], timeout_seconds=7)

    assert seen == [7] * 9 and v.timeouts == {"nuXmv": 7, "Spot": 7, "SPIN": 7}

    seen.clear()
    ec.validate_decomposition("(H (a & b))", "(G (a & b))", subs, [],
                              timeout_seconds={"nuXmv": 300, "Spot": 30, "SPIN": 60})
    assert seen == [300, 30, 60] * 3  # soundness + 2 parts, tools in order


def test_nuxmv_model_declares_only_the_variables_the_check_needs():
    from ltlsplitter.core import equivalence_check as ec
    from ltlsplitter.core.models import Variable, VariableRole, VariableType

    variables = [
        Variable("a", VariableType.BOOL), Variable("a", VariableType.BOOL),  # duplicate name
        Variable("displayO2%", VariableType.BOOL),                           # unusable, unused
        Variable("ok", VariableType.BOOL, role=VariableRole.INTERNAL, assignment="c"),
        Variable("c", VariableType.BOOL), Variable("unused", VariableType.BOOL),
    ]
    model = ec._nuxmv_model(variables, "G (a -> ok)")
    assert model.count("  a : boolean;") == 1
    assert "c : boolean" in model and "ok := c" in model
    assert "displayO2%" not in model and "unused" not in model


@requires_spot
def test_spot_reads_names_starting_with_an_operator_letter_as_one_variable():
    # Unquoted, Spot parses "FinalState" as F(inalState): the Ventilator's CONT11_1.2 then looked
    # equivalent to all of CONT11_1, which nuXmv and SPIN correctly denied.
    final = [Variable(name="FinalState", type=VariableType.BOOL), Variable(name="done", type=VariableType.BOOL)]
    part = "(FinalState -> ((! ((FinalState) & (X (! FinalState)))) U done))"
    whole = f"(G ((! ((! FinalState) & (X FinalState))) | (X ((! ((FinalState) & (X (! FinalState)))) U done)))) & {part}"
    result = _check_tautology_spot(f"({part}) <-> ({whole})", final)
    assert result.status == "not_tautology"


def _fake_checks(monkeypatch, fake):
    from ltlsplitter.core import equivalence_check as ec

    monkeypatch.setattr(ec, "_check_tautology_nuxmv", lambda f, v: fake("nuXmv", f))
    monkeypatch.setattr(ec, "_check_tautology_spot", lambda f, v: fake("Spot", f))
    monkeypatch.setattr(ec, "_check_tautology_spin", lambda f, v: fake("SPIN", f))


def test_parallel_runs_the_checks_side_by_side_with_the_same_results(monkeypatch):
    import time as _time
    from ltlsplitter.core import equivalence_check as ec
    from ltlsplitter.core.models import SubFormula

    def fake(tool, formula):
        ec._run(["sleep", "0.4"])  # a real process, under the check's own budget
        verdict = "tautology" if "(a & b)) <-> ((G a) & (G b))" in formula or "& (H b)" in formula else "not_tautology"
        return ec._TautologyCheck(verdict, tool)

    _fake_checks(monkeypatch, fake)
    subs = [SubFormula("r1.1", "(H a)", "(G a)"), SubFormula("r1.2", "(H b)", "(G b)")]
    args = ("(H (a & b))", "(G (a & b))", subs, [])

    start = _time.monotonic()
    parallel = ec.validate_decomposition(*args, workers=9)
    parallel_time = _time.monotonic() - start
    sequential = ec.validate_decomposition(*args, workers=1)

    assert parallel_time < 2  # 9 checks of 0.4 s each: about 0.4 s side by side, 3.6 s in a row
    assert parallel.workers == 9 and sequential.workers == 1
    as_tuples = lambda v: (
        [(r.tool, r.passed) for r in v.equivalence],
        {k: [(r.tool, r.passed) for r in rs] for k, rs in v.nondegeneracy.items()},
    )
    assert as_tuples(parallel) == as_tuples(sequential)
    assert [r.tool for r in parallel.equivalence] == ["nuXmv", "Spot", "SPIN"]
    assert list(parallel.nondegeneracy) == ["r1.1", "r1.2"]


def test_parallel_checks_each_keep_their_own_timeout(monkeypatch):
    from ltlsplitter.core import equivalence_check as ec
    from ltlsplitter.core.models import SubFormula

    seen = []

    def fake(tool, formula):
        seen.append((tool, ec._budget.get().seconds))
        return ec._TautologyCheck("not_tautology", "")

    _fake_checks(monkeypatch, fake)
    subs = [SubFormula("r1.1", "(H a)", "(G a)"), SubFormula("r1.2", "(H b)", "(G b)")]
    ec.validate_decomposition("(H (a & b))", "(G (a & b))", subs, [],
                              timeout_seconds={"nuXmv": 300, "Spot": 30, "SPIN": 60}, workers=4)

    assert sorted(seen) == sorted([("nuXmv", 300), ("Spot", 30), ("SPIN", 60)] * 3)


def test_parallel_timeout_starts_when_the_check_starts_not_when_queued(monkeypatch):
    """Two workers, four 0.6 s checks with a 1 s limit: the last two wait ~0.6 s for a free
    worker and must still get their full second."""
    from ltlsplitter.core import equivalence_check as ec

    def fake(tool, formula):
        ec._run(["sleep", "0.6"])
        return ec._TautologyCheck("not_tautology", "")

    jobs = [("Spot", lambda: fake("Spot", "")) for _ in range(4)]
    results = ec._run_checks(jobs, 1.0, None, workers=2)
    assert all(check.status == "not_tautology" for check, _ in results)


def test_stop_during_a_parallel_run_kills_every_running_check():
    import threading
    import time as _time
    from ltlsplitter.core import equivalence_check as ec

    cancel = threading.Event()
    threading.Timer(0.3, cancel.set).start()
    jobs = [("Spot", lambda: ec._run(["sleep", "30"])) for _ in range(6)]
    start = _time.monotonic()
    with pytest.raises(ec.ValidationCancelled):
        ec._run_checks(jobs, 60, cancel, workers=6)
    assert _time.monotonic() - start < 5


def test_an_unexpected_error_in_one_parallel_check_stops_the_others():
    import time as _time
    from ltlsplitter.core import equivalence_check as ec

    def boom():
        _time.sleep(0.2)
        raise RuntimeError("tool crashed")

    jobs = [("Spot", boom)] + [("SPIN", lambda: ec._run(["sleep", "30"])) for _ in range(3)]
    start = _time.monotonic()
    with pytest.raises(RuntimeError, match="tool crashed"):
        ec._run_checks(jobs, 60, None, workers=4)
    assert _time.monotonic() - start < 5

import subprocess

import pytest

from ltlsplitter.core import equivalence_check as ec
from ltlsplitter.core.counterexample import holds_on_lasso, parse_spin_replay
from ltlsplitter.core.models import SubFormula, Variable, VariableRole, VariableType

from .conftest import requires_spin

_AB = [Variable(name="a", type=VariableType.BOOL), Variable(name="b", type=VariableType.BOOL)]


def _replay(*lines: str) -> str:
    """`spin -t -p` output in SPIN 6's format around the given trail lines."""
    return "\n".join(["using statement merging", *lines,
                      "spin: trail ends after 9 steps", "#processes: 1", "\t\ta = 1", "\t\tb = 0",
                      "  9:\tproc  0 (system:1) model.pml:4 (state 5)",
                      "  9:\tproc  - (never_0:1) model.pml:17 (state 9)", "2 processes created"])


def _set(step: int, name: str, value: str) -> str:
    return f"  {step}:\tproc  0 (system:1) model.pml:7 (state 2)\t[{name} = {value}]"


def _claim(step: int, guard: str = "(1)") -> str:
    return f"  {step}:\tproc  - (never_0:1) model.pml:15 (state 3)\t[{guard}]"


# -- reading SPIN's trail replay ---------------------------------------------------------------


def test_replay_with_a_cycle_gives_the_prefix_and_the_repeating_steps():
    output = _replay(
        _claim(1), _set(2, "a", "1"), _set(3, "b", "1"), _claim(4, "((a&&b))"),
        "  <<<<<START OF CYCLE>>>>>",
        _set(5, "a", "1"), _set(6, "b", "0"), _claim(7, "(!(b))"),
        _set(8, "a", "1"), _set(9, "b", "1"),
    )
    steps, loop_start = parse_spin_replay(output, ["a", "b"])
    # The trail closes back on the step where the cycle began, so that step isn't repeated.
    assert steps == [{"a": 1, "b": 1}, {"a": 1, "b": 0}]
    assert loop_start == 0


def test_replay_reads_true_false_and_negative_values_and_ignores_the_final_state_block():
    output = _replay(_set(1, "x", "-2"), _set(2, "flag", "true"), _set(3, "x", "4"), _set(4, "flag", "false"))
    steps, loop_start = parse_spin_replay(output, ["x", "flag"])
    assert steps == [{"x": -2, "flag": 1}, {"x": 4, "flag": 0}]
    assert loop_start is None  # no cycle: SPIN's never claim terminated


def test_replay_with_the_cycle_starting_mid_step_keeps_whole_steps_only():
    output = _replay(
        _set(1, "a", "0"), _set(2, "b", "0"),
        _set(3, "a", "1"), "  <<<<<START OF CYCLE>>>>>", _set(4, "b", "1"),
        _set(5, "a", "0"), _set(6, "b", "1"),
        _set(7, "a", "1"),
    )
    steps, loop_start = parse_spin_replay(output, ["a", "b"])
    assert steps == [{"a": 0, "b": 0}, {"a": 1, "b": 1}, {"a": 0, "b": 1}]
    assert loop_start == 1


def test_replay_that_does_not_have_the_models_shape_is_not_guessed_at():
    assert parse_spin_replay(_replay(_set(1, "b", "1"), _set(2, "a", "1")), ["a", "b"]) is None
    assert parse_spin_replay(_replay(_claim(1)), ["a", "b"]) is None
    assert parse_spin_replay("anything", []) is None


# -- evaluating LTL on a lasso -----------------------------------------------------------------


def _run(*values: tuple[int, int]) -> list[dict]:
    return [{"a": bool(a), "b": bool(b)} for a, b in values]


def test_lasso_evaluation_of_the_future_time_operators():
    run = _run((1, 0), (0, 0), (1, 1))  # then step 1 and 2 repeat: a alternates, b too
    assert holds_on_lasso("a", run, 1) and not holds_on_lasso("X a", run, 1)
    assert holds_on_lasso("G F a", run, 1) and not holds_on_lasso("F G a", run, 1)
    assert not holds_on_lasso("G a", run, 1) and holds_on_lasso("F b", run, 1)
    assert holds_on_lasso("a U b", _run((1, 0), (1, 0), (0, 1)), 2)
    assert not holds_on_lasso("a U b", _run((1, 0), (1, 0)), 1)  # b never comes
    assert holds_on_lasso("a W b", _run((1, 0), (1, 0)), 1)
    assert holds_on_lasso("b V a", _run((1, 0), (1, 0)), 1) and holds_on_lasso("b R a", _run((1, 0), (1, 0)), 1)
    assert not holds_on_lasso("b V a", _run((1, 0), (0, 0)), 1)
    assert holds_on_lasso("(a xor b) & (b -> a) & !(a <-> b)", _run((1, 0)), 0)


def test_lasso_evaluation_of_comparisons():
    run = [{"state": 1, "mode": 1}, {"state": 3, "mode": 2}]
    assert holds_on_lasso("(state = 1) & (state != 2) & (state <= 1) & (state < 2)", run, 1)
    assert holds_on_lasso("F ((state > 2) & (state >= 3))", run, 1)
    assert holds_on_lasso("state = mode", run, 1) and not holds_on_lasso("G (state = mode)", run, 1)


def test_lasso_evaluation_refuses_what_it_cannot_evaluate():
    run = _run((1, 1))
    for formula in ("H a", "a S b", "F[0,3] a", "c"):
        with pytest.raises(ValueError):
            holds_on_lasso(formula, run, 0)


# -- SPIN counterexamples in the equivalence check ---------------------------------------------


def _fake_replay(monkeypatch, output: str) -> list:
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        return subprocess.CompletedProcess(cmd, 0, output, "")

    monkeypatch.setattr(ec, "_run", fake_run)
    return calls


def test_spin_counterexample_maps_names_back_converts_booleans_and_confirms_the_run(monkeypatch, tmp_path):
    variables = [Variable(name="IMUFail", type=VariableType.BOOL), Variable(name="state", type=VariableType.INT)]
    formula = "(G ((state = 1) -> IMUFail)) <-> (G IMUFail)"
    spin_formula, spin_vars = ec._spin_safe_names(formula, variables)
    names = {renamed.name: v.name for v, renamed in zip(variables, spin_vars)}
    free = ec._promela_free_vars(spin_formula, spin_vars)
    calls = _fake_replay(monkeypatch, _replay(
        _set(1, "v_IMUFail", "0"), _set(2, "state", "2"), "  <<<<<START OF CYCLE>>>>>",
        _set(3, "v_IMUFail", "0"), _set(4, "state", "2"),
    ))

    cx = ec._spin_counterexample(tmp_path, tmp_path, formula, formula, free, names)

    assert calls[0][0][1:] == ["-t", "-p", "model.pml"] and calls[0][1]["cwd"] == tmp_path
    assert cx.variables == ["IMUFail", "state"]
    assert cx.steps == [{"IMUFail": False, "state": 2}] and cx.loop_start == 0
    assert (cx.left, cx.right) == ("G ((state = 1) -> IMUFail)", "G IMUFail")
    assert cx.left_holds is True and cx.right_holds is False and cx.confirmed


def test_spin_counterexample_without_a_cycle_is_checked_with_its_last_step_repeating(monkeypatch, tmp_path):
    _fake_replay(monkeypatch, _replay(_set(1, "a", "1"), _set(2, "b", "0")))
    cx = ec._spin_counterexample(tmp_path, tmp_path, "a <-> b", "a <-> b", _AB, {})
    assert cx.loop_start is None and cx.confirmed


def test_spin_counterexample_evaluates_internal_variables_through_their_definitions(monkeypatch, tmp_path):
    distance = Variable(name="distance", type=VariableType.INT)
    dgt_3 = Variable(name="dgt_3", type=VariableType.BOOL, role=VariableRole.INTERNAL, assignment="distance > 3")
    shown = "(G dgt_3) <-> (G (distance > 5))"
    checked = ec._substitute_internal_variables(shown, [distance, dgt_3])
    _fake_replay(monkeypatch, _replay(_set(1, "distance", "4"), "  <<<<<START OF CYCLE>>>>>", _set(2, "distance", "4")))

    cx = ec._spin_counterexample(tmp_path, tmp_path, shown, checked, [distance], {})

    assert cx.left == "G dgt_3" and cx.variables == ["distance"]
    assert cx.left_holds is True and cx.right_holds is False


def test_spin_counterexample_that_cannot_be_read_keeps_spins_output(monkeypatch, tmp_path):
    _fake_replay(monkeypatch, "spin: something unexpected")
    cx = ec._spin_counterexample(tmp_path, tmp_path, "a <-> b", "a <-> b", _AB, {})
    assert cx.steps == [] and "something unexpected" in cx.raw and not cx.confirmed


def test_spin_counterexample_replay_out_of_time_gives_none(monkeypatch, tmp_path):
    def out_of_time(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, 1)

    monkeypatch.setattr(ec, "_run", out_of_time)
    assert ec._spin_counterexample(tmp_path, tmp_path, "a <-> b", "a <-> b", _AB, {}) is None


def test_counterexamples_reach_the_soundness_and_spread_results(monkeypatch):
    from ltlsplitter.core.models import Counterexample

    cx = Counterexample(variables=["a"], steps=[{"a": True}], loop_start=0)
    monkeypatch.setattr(ec, "_check_tautology_nuxmv", lambda f, v: ec._TautologyCheck("tautology"))
    monkeypatch.setattr(ec, "_check_tautology_spot", lambda f, v: ec._TautologyCheck("tautology"))
    monkeypatch.setattr(ec, "_check_tautology_spin", lambda f, v: ec._TautologyCheck("not_tautology", "", cx))
    subs = [SubFormula("r.1", "H a", "G a"), SubFormula("r.2", "H b", "G b")]

    v = ec.validate_decomposition("H (a & b)", "G (a & b)", subs, _AB)

    spin = [r for r in v.equivalence if r.tool == "SPIN"][0]
    assert spin.status == "fail" and spin.counterexample is cx
    assert all(r.counterexample is cx and r.status == "pass" for r in v.nondegeneracy["r.1"] if r.tool == "SPIN")


# -- against the real SPIN -----------------------------------------------------------------------


@requires_spin
def test_real_spin_counterexample_is_read_and_confirmed():
    result = ec._check_tautology_spin("(G a) <-> (G b)", _AB)
    assert result.status == "not_tautology"
    cx = result.counterexample
    assert cx is not None and cx.steps, cx.raw if cx else None
    assert cx.variables == ["a", "b"] and cx.confirmed, (cx.steps, cx.loop_start, cx.raw)


@requires_spin
def test_real_spin_counterexample_for_a_liveness_difference_has_a_loop():
    result = ec._check_tautology_spin("(G (a -> (F b))) <-> (G (a -> b))", _AB)
    cx = result.counterexample
    assert cx is not None and cx.confirmed, (cx.steps, cx.loop_start, cx.raw) if cx else None


@requires_spin
def test_real_spin_counterexample_with_typed_and_capitalised_variables():
    variables = [Variable(name="IMUFail", type=VariableType.BOOL), Variable(name="state", type=VariableType.INT)]
    result = ec._check_tautology_spin("(G ((state = 1) -> IMUFail)) <-> (G IMUFail)", variables)
    cx = result.counterexample
    assert cx is not None and cx.variables == ["IMUFail", "state"]
    assert cx.confirmed, (cx.steps, cx.loop_start, cx.raw)
    assert all(isinstance(step["IMUFail"], bool) and isinstance(step["state"], int) for step in cx.steps)


@requires_spin
def test_real_spin_tautology_has_no_counterexample():
    assert ec._check_tautology_spin("(G (a & b)) <-> ((G a) & (G b))", _AB).counterexample is None

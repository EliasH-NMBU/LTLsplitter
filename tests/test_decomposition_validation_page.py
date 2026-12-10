from PySide6.QtWidgets import QMessageBox

from ltlsplitter.core.models import (
    DecompositionValidation,
    FretImport,
    FretRequirement,
    SubFormula,
    ToolCheckResult,
    Variable,
    VariableType,
)
from ltlsplitter.core.project_state import ProjectState
from ltlsplitter.gui.pages.decomposition_validation import DecompositionValidationPage


def _state_with_import() -> ProjectState:
    fret_import = FretImport(
        project="demo",
        requirements=[
            FretRequirement(reqid="r1", fulltext="...", pt_formula="(H (a -> b))", ft_formula="(G (a -> b))"),
        ],
        variables=[Variable(name="a", type=VariableType.BOOL), Variable(name="b", type=VariableType.BOOL)],
    )
    return ProjectState(fret_import=fret_import, selected_requirement_id="r1")


def test_validate_without_selection_shows_message(qtbot, monkeypatch):
    called = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **kw: called.append(True))
    page = DecompositionValidationPage(ProjectState())
    qtbot.addWidget(page)

    page._on_validate_clicked()
    qtbot.waitUntil(lambda: page._validation_thread is None, timeout=5000)

    assert called == [True]


def test_validate_runs_check_and_renders_results(qtbot, monkeypatch):
    validation = DecompositionValidation(
        equivalence=[ToolCheckResult(tool="nuXmv", passed=True)],
        nondegeneracy={},
    )
    monkeypatch.setattr(
        "ltlsplitter.gui.pages.decomposition_validation.validate_decomposition",
        lambda original_pt, original_ft, subs, variables, **_kw: validation,
    )
    state = _state_with_import()
    page = DecompositionValidationPage(state)
    qtbot.addWidget(page)

    page._on_validate_clicked()
    qtbot.waitUntil(lambda: page._validation_thread is None, timeout=5000)

    assert state.validation is validation
    assert "nuxmv: pass" in page.equivalence_label.text().lower()


def test_what_is_tested_shows_placeholder_without_selection(qtbot):
    page = DecompositionValidationPage(ProjectState())
    qtbot.addWidget(page)

    page.on_show()

    assert "select a requirement" in page.what_is_tested_label.text().lower()


def test_what_is_tested_shows_not_split_message_for_an_unsplit_requirement(qtbot):
    page = DecompositionValidationPage(_state_with_import())
    qtbot.addWidget(page)

    page.on_show()

    assert "not split" in page.what_is_tested_label.text().lower()


def test_what_is_tested_shows_original_and_sub_formulas_and_what_each_check_compares(qtbot):
    state = _state_with_import()
    state.split_accepted = True
    state.sub_formulas = [
        SubFormula(id="r1.1", pt_formula="(H a)", ft_formula="(G a)"),
        SubFormula(id="r1.2", pt_formula="(H (a -> b))", ft_formula="(G (a -> b))"),
    ]
    page = DecompositionValidationPage(state)
    qtbot.addWidget(page)

    page.on_show()

    text = page.what_is_tested_label.text()
    # the original and every sub-formula's own text must be shown, not just PASS/FAIL
    assert "(G (a -> b))" in text  # original's ft formula
    assert "r1.1" in text and "(G a)" in text
    assert "r1.2" in text
    # the checks are listed by name, not by re-printing every formula
    assert "r1.1 & r1.2  ≡  original" in text and "?" not in text
    assert "  r1.1  ≡  original" in text and "  r1.2  ≡  original" in text
    assert "(G a) & (G (a -> b))" not in text


def test_on_show_with_no_prior_validation_shows_placeholder(qtbot):
    page = DecompositionValidationPage(ProjectState())
    qtbot.addWidget(page)

    page.on_show()

    assert "not validated" in page.equivalence_label.text().lower()


def test_retry_without_prior_validation_shows_message(qtbot, monkeypatch):
    called = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **kw: called.append(True))
    page = DecompositionValidationPage(_state_with_import())
    qtbot.addWidget(page)

    page._on_retry_clicked()

    assert called == [True]


def test_retry_calls_decompose_and_resets_validation(qtbot, monkeypatch):
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **kw: None)
    new_subs = [SubFormula(id="r1.1", pt_formula="(H a)", ft_formula="(G a)")]
    captured = {}

    def fake_decompose(parent_id, pt, ft, count, api_key=None, feedback=None, strength=0):
        captured["feedback"] = feedback
        return new_subs

    monkeypatch.setattr("ltlsplitter.gui.pages.decomposition_validation.decompose", fake_decompose)

    state = _state_with_import()
    state.validation = DecompositionValidation(equivalence=[ToolCheckResult(tool="nuXmv", passed=False, details="boom")])
    page = DecompositionValidationPage(state)
    qtbot.addWidget(page)

    page._on_retry_clicked()

    assert state.sub_formulas == new_subs
    assert state.split_accepted is True
    assert state.validation is None
    assert "boom" in captured["feedback"]


def test_failure_details_are_shortened_on_screen_but_not_for_retry():
    from ltlsplitter.core.models import ToolCheckResult
    long = "first line " + "x" * 300 + "\nsecond line"
    results = [ToolCheckResult("nuXmv", False, details=long)]
    shown = DecompositionValidationPage._format_results(results)
    assert "second line" not in shown and "…" in shown
    assert "second line" in DecompositionValidationPage._format_results(results, full_details=True)


def _state_with_two_saved_splits() -> ProjectState:
    reqs = [
        FretRequirement(reqid="r1", fulltext="...", pt_formula="(H (a & b))", ft_formula="(G (a & b))"),
        FretRequirement(reqid="r1.1", fulltext="...", pt_formula="(H a)", ft_formula="(G a)", parent_reqid="r1"),
        FretRequirement(reqid="r1.2", fulltext="...", pt_formula="(H b)", ft_formula="(G b)", parent_reqid="r1"),
        FretRequirement(reqid="r2", fulltext="...", pt_formula="(H (a | b))", ft_formula="(G (a | b))"),
        FretRequirement(reqid="r2.1", fulltext="...", pt_formula="(H a)", ft_formula="(G a)", parent_reqid="r2"),
        FretRequirement(reqid="r2.2", fulltext="...", pt_formula="(H b)", ft_formula="(G b)", parent_reqid="r2"),
    ]
    variables = [Variable(name="a", type=VariableType.BOOL), Variable(name="b", type=VariableType.BOOL)]
    return ProjectState(fret_import=FretImport(project="demo", requirements=reqs, variables=variables), selected_requirement_id="r1")


def test_results_belong_to_their_decomposition_and_come_back_when_reselected(qtbot, monkeypatch, tmp_path):
    validation = DecompositionValidation(equivalence=[ToolCheckResult(tool="nuXmv", passed=True)], nondegeneracy={})
    monkeypatch.setattr(
        "ltlsplitter.gui.pages.decomposition_validation.validate_decomposition",
        lambda original_pt, original_ft, subs, variables, **_kw: validation,
    )
    monkeypatch.setattr(
        "ltlsplitter.gui.pages.decomposition_validation.append_evaluation",
        lambda use_case_dir, row: tmp_path / "decomposition_evaluations.csv",
    )
    state = _state_with_two_saved_splits()
    state.use_case_dir = str(tmp_path)
    page = DecompositionValidationPage(state)
    qtbot.addWidget(page)
    page.on_show()
    page._on_validate_clicked()
    qtbot.waitUntil(lambda: page._validation_thread is None, timeout=5000)
    assert "logged to" in page.log_label.text().lower()

    state.selected_requirement_id = "r2"
    page.on_show()
    assert state.validation is None
    assert page.equivalence_label.text() == "(not validated yet)"
    assert page.log_label.text() == ""

    state.selected_requirement_id = "r1"
    page.on_show()
    assert state.validation is validation
    assert "nuxmv: pass" in page.equivalence_label.text().lower()


def test_editing_a_formula_hides_the_old_result():
    state = _state_with_two_saved_splits()
    state.validation = DecompositionValidation(equivalence=[ToolCheckResult(tool="nuXmv", passed=True)])
    state.fret_import.requirement("r1.2").ft_formula = "(G (b & a))"

    assert state.validation is None


def test_retry_button_only_shows_after_a_failed_validation(qtbot, monkeypatch):
    results = iter([
        DecompositionValidation(equivalence=[ToolCheckResult(tool="nuXmv", passed=True)]),
        DecompositionValidation(equivalence=[ToolCheckResult(tool="nuXmv", passed=False)]),
    ])
    monkeypatch.setattr(
        "ltlsplitter.gui.pages.decomposition_validation.validate_decomposition",
        lambda original_pt, original_ft, subs, variables, **_kw: next(results),
    )
    page = DecompositionValidationPage(_state_with_import())
    qtbot.addWidget(page)
    page.show()
    page.on_show()
    assert not page.retry_button.isVisible()

    page._on_validate_clicked()
    qtbot.waitUntil(lambda: page._validation_thread is None, timeout=5000)
    assert not page.retry_button.isVisible()

    page._on_validate_clicked()
    qtbot.waitUntil(lambda: page._validation_thread is None, timeout=5000)
    assert page.retry_button.isVisible()


def _isolated_settings(tmp_path):
    from PySide6.QtCore import QSettings
    QSettings.setPath(QSettings.Format.NativeFormat, QSettings.Scope.UserScope, str(tmp_path))
    settings = QSettings("LTLsplitter", "LTLsplitter")
    settings.remove("validation/timeout_seconds")
    for tool in ("nuxmv", "spot", "spin"):
        settings.remove(f"validation/timeout_seconds_{tool}")
    settings.remove("validation/parallel")


def test_timeout_setting_reaches_the_validation(qtbot, monkeypatch, tmp_path):
    _isolated_settings(tmp_path)
    seen = {}

    def fake(original_pt, original_ft, subs, variables, timeout_seconds=None, cancel=None, workers=1):
        seen["timeout"] = timeout_seconds
        return DecompositionValidation(equivalence=[ToolCheckResult(tool="nuXmv", passed=True)])

    monkeypatch.setattr("ltlsplitter.gui.pages.decomposition_validation.validate_decomposition", fake)
    page = DecompositionValidationPage(_state_with_import())
    qtbot.addWidget(page)
    assert all(spin.value() == 120 for spin in page.timeout_spins.values())
    page.timeout_spins["nuXmv"].setValue(300)
    page.timeout_spins["Spot"].setValue(30)

    page._on_validate_clicked()
    qtbot.waitUntil(lambda: page._validation_thread is None, timeout=5000)

    assert seen["timeout"] == {"nuXmv": 300, "Spot": 30, "SPIN": 120}


def test_worst_case_spells_out_each_tools_maximum(qtbot, tmp_path):
    _isolated_settings(tmp_path)
    state = _state_with_two_saved_splits()
    page = DecompositionValidationPage(state)
    qtbot.addWidget(page)
    page.timeout_spins["nuXmv"].setValue(300)
    page.parallel_check.setChecked(False)
    page.on_show()

    text = page.worst_case_label.text()
    assert "3 checks per tool (soundness + 2 parts)" in text
    assert "nuXmv 3 × 300 s = 15 min" in text and "Spot 3 × 120 s = 6 min" in text
    assert "at most 27 min" in text


def test_stop_cancels_a_running_validation_and_logs_nothing(qtbot, monkeypatch, tmp_path):
    from ltlsplitter.core.equivalence_check import ValidationCancelled

    def slow(original_pt, original_ft, subs, variables, timeout_seconds=None, cancel=None, workers=1):
        assert cancel.wait(5)
        raise ValidationCancelled()

    monkeypatch.setattr("ltlsplitter.gui.pages.decomposition_validation.validate_decomposition", slow)
    appended = []
    monkeypatch.setattr("ltlsplitter.gui.pages.decomposition_validation.append_evaluation",
                        lambda *a: appended.append(a))
    state = _state_with_import()
    state.use_case_dir = str(tmp_path)
    page = DecompositionValidationPage(state)
    qtbot.addWidget(page)
    page.show()

    page._on_validate_clicked()
    assert page.stop_button.isVisible() and not page.validate_button.isEnabled()
    page.stop_button.click()
    qtbot.waitUntil(lambda: page._validation_thread is None, timeout=5000)

    assert "stopped" in page.progress_label.text().lower()
    assert not page.stop_button.isVisible() and page.validate_button.isEnabled()
    assert appended == [] and state.validation is None


def test_a_tool_error_is_shown_as_error_not_fail():
    text = DecompositionValidationPage._format_results([
        ToolCheckResult(tool="nuXmv", passed=False, status="error", details="nuXmv timed out after 120s."),
        ToolCheckResult(tool="Spot", passed=False, status="fail"),
    ])
    assert "nuXmv: ERROR" in text and "Spot: FAIL" in text


def test_parallel_is_on_by_default_and_reaches_the_validation(qtbot, monkeypatch, tmp_path):
    from ltlsplitter.core.equivalence_check import default_workers

    _isolated_settings(tmp_path)
    seen = []

    def fake(original_pt, original_ft, subs, variables, timeout_seconds=None, cancel=None, workers=1):
        seen.append(workers)
        return DecompositionValidation(equivalence=[ToolCheckResult(tool="nuXmv", passed=True)])

    monkeypatch.setattr("ltlsplitter.gui.pages.decomposition_validation.validate_decomposition", fake)
    page = DecompositionValidationPage(_state_with_import())
    qtbot.addWidget(page)
    assert page.parallel_check.isChecked()

    page._on_validate_clicked()
    qtbot.waitUntil(lambda: page._validation_thread is None, timeout=5000)
    page.parallel_check.setChecked(False)
    page._on_validate_clicked()
    qtbot.waitUntil(lambda: page._validation_thread is None, timeout=5000)

    assert seen == [default_workers(), 1]


def test_worst_case_in_parallel_is_the_longest_check_when_every_check_has_a_core(qtbot, monkeypatch, tmp_path):
    _isolated_settings(tmp_path)
    monkeypatch.setattr("ltlsplitter.gui.pages.decomposition_validation.default_workers", lambda: 32)
    page = DecompositionValidationPage(_state_with_two_saved_splits())
    qtbot.addWidget(page)
    page.timeout_spins["nuXmv"].setValue(300)
    page.on_show()

    assert "takes at most 5 min" in page.worst_case_label.text()


def _counterexample(loop_start=1):
    from ltlsplitter.core.models import Counterexample

    return Counterexample(
        variables=["a", "state"],
        steps=[{"a": True, "state": 1}, {"a": False, "state": 2}, {"a": False, "state": 3}],
        loop_start=loop_start, left="G a", right="(G a) & (G (state = 1))",
        left_holds=False, right_holds=False, raw="spin replay text",
    )


def _buttons(layout) -> list[str]:
    from PySide6.QtWidgets import QPushButton

    return [layout.itemAt(i).widget().text() for i in range(layout.count())
            if isinstance(layout.itemAt(i).widget(), QPushButton)]


def test_counterexample_buttons_appear_only_where_a_tool_found_one(qtbot):
    cx = _counterexample()
    state = _state_with_two_saved_splits()
    state.validation = DecompositionValidation(
        equivalence=[ToolCheckResult("nuXmv", False, status="fail"),
                     ToolCheckResult("SPIN", False, status="fail", counterexample=cx)],
        nondegeneracy={
            "r1.1": [ToolCheckResult("SPIN", True, status="pass", counterexample=cx)],
            "r1.2": [ToolCheckResult("SPIN", False, status="fail")],
        },
    )
    page = DecompositionValidationPage(state)
    qtbot.addWidget(page)
    page.on_show()

    assert _buttons(page.equivalence_cx_row) == ["Show SPIN counterexample"]
    assert _buttons(page.spread_cx_row) == ["r1.1 (SPIN)"]

    state.validation = DecompositionValidation(equivalence=[ToolCheckResult("SPIN", True, status="pass")])
    page.on_show()
    assert _buttons(page.equivalence_cx_row) == [] and page.spread_cx_row.count() == 0


def test_counterexample_button_opens_the_run_as_a_table(qtbot):
    cx = _counterexample()
    cx.left_holds = True
    state = _state_with_two_saved_splits()
    state.validation = DecompositionValidation(
        equivalence=[ToolCheckResult("SPIN", False, status="fail", counterexample=cx)],
    )
    page = DecompositionValidationPage(state)
    qtbot.addWidget(page)
    page.on_show()

    page.equivalence_cx_row.itemAt(0).widget().click()

    dialog = page.counterexample_dialog
    qtbot.addWidget(dialog)
    assert dialog.windowTitle() == "SPIN counterexample"
    assert (dialog.table.rowCount(), dialog.table.columnCount()) == (2, 3)
    assert dialog.table.verticalHeaderItem(1).text() == "state"
    assert dialog.table.item(0, 0).text() == "true" and dialog.table.item(1, 2).text() == "3"
    assert "Steps 1–2 (shaded) then repeat forever" in dialog.loop_label.text()
    assert dialog.verdict_label.text() == (
        "On this run, Original holds, but Parts together (r1.1 & r1.2) is violated."
    )
    assert dialog.raw_text.isHidden()
    dialog.raw_button.click()
    assert not dialog.raw_text.isHidden() and dialog.raw_text.toPlainText() == "spin replay text"


def test_counterexample_dialog_says_when_the_run_could_not_be_confirmed_or_read(qtbot):
    from ltlsplitter.core.models import Counterexample
    from ltlsplitter.gui.counterexample_dialog import CounterexampleDialog

    unconfirmed = CounterexampleDialog(_counterexample(), "SPIN", "", "Original", "r1.1")
    qtbot.addWidget(unconfirmed)
    assert "read wrongly" in unconfirmed.verdict_label.text()

    finite = CounterexampleDialog(_counterexample(loop_start=None), "SPIN", "", "Original", "r1.1")
    qtbot.addWidget(finite)
    assert "ends at step 2" in finite.loop_label.text()

    unread = CounterexampleDialog(Counterexample(variables=["a"], raw="odd output"), "SPIN", "", "Original", "r1.1")
    qtbot.addWidget(unread)
    assert "Couldn't read the run" in unread.loop_label.text()
    assert not unread.raw_text.isHidden() and unread.table.isHidden()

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

    assert called == [True]


def test_validate_runs_check_and_renders_results(qtbot, monkeypatch):
    validation = DecompositionValidation(
        equivalence=[ToolCheckResult(tool="nuXmv", passed=True)],
        nondegeneracy={},
    )
    monkeypatch.setattr(
        "ltlsplitter.gui.pages.decomposition_validation.validate_decomposition",
        lambda original_pt, original_ft, subs, variables: validation,
    )
    state = _state_with_import()
    page = DecompositionValidationPage(state)
    qtbot.addWidget(page)

    page._on_validate_clicked()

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
    assert "r1.1 & r1.2  ≡  original ?" in text
    assert "r1.1  ≡  original ?" in text and "r1.2  ≡  original ?" in text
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

    def fake_decompose(parent_id, pt, ft, count, api_key=None, feedback=None):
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
        lambda original_pt, original_ft, subs, variables: validation,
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

import json

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

from ltlsplitter.core.fret_import import import_fret_file
from ltlsplitter.core.models import FretImport, FretRequirement, SplitSuggestion, SubFormula, Variable, VariableType
from ltlsplitter.core.project_state import ProjectState
from ltlsplitter.gui.pages.import_split import ImportSplitPage


def _wait_for_llm(qtbot, page) -> None:
    """LLM calls run on a worker thread; block until the reply has been handled."""
    qtbot.waitUntil(lambda: page._llm_thread is None, timeout=5000)


def _state_with_import() -> ProjectState:
    """No fret_import_path -- _save_split's guard no-ops on this, so tests using it never hit
    the QInputDialog/file-I/O save flow (that's exercised separately, with a real temp file)."""
    fret_import = FretImport(
        project="demo",
        requirements=[
            FretRequirement(
                reqid="r1", fulltext="the system shall...",
                pt_formula="(H (a -> b))", ft_formula="(G (a -> b))", variable_names=["a", "b"],
            ),
        ],
        variables=[Variable(name="a", type=VariableType.BOOL), Variable(name="b", type=VariableType.BOOL)],
    )
    return ProjectState(fret_import=fret_import)


def _is_painted_highlighted(page: ImportSplitPage, reqid: str) -> bool:
    """What _SearchHighlightDelegate.paint() actually decides for this reqid -- not
    item.background(), which QTreeWidgetItem.setBackground() can no longer be used to drive at
    all (theme.py's global stylesheet makes Qt ignore Qt::BackgroundRole once any rule matches
    QTreeWidget::item, confirmed by rendering the real widget off-screen and sampling pixels --
    item.background() would keep "working" and silently test nothing)."""
    return page.requirement_tree.itemDelegate()._is_highlighted(reqid)


def _write_fret_file(tmp_path, reqid="r1", fulltext="the system shall...") -> str:
    data = {
        "requirements": [{
            "reqid": reqid, "fulltext": fulltext, "project": "demo",
            "semantics": {"pt": "(H (a -> b))", "ft": "(G (a -> b))", "variables": ["a", "b"]},
        }],
        "variables": [
            {"variable_name": "a", "dataType": "boolean", "idType": "Input"},
            {"variable_name": "b", "dataType": "boolean", "idType": "Output"},
        ],
    }
    path = tmp_path / "source.json"
    path.write_text(json.dumps(data))
    return str(path)


def _select(page: ImportSplitPage, reqid: str) -> None:
    page._select_requirement_item(reqid)


def _isolated_page(monkeypatch, tmp_path, state=None) -> ImportSplitPage:
    """Points the page's QSettings at a throwaway ini file instead of this machine's real,
    persisted LTLsplitter settings -- without this, the API key toggle tests below would depend
    on whatever key (if any) a real user previously saved outside of tests. Also shows the page:
    isVisible() only reflects setVisible() once a widget's ancestor chain has actually been
    shown (same reason test_force_split_button_hidden_* below call page.show()), not just after
    being registered with qtbot.addWidget."""
    monkeypatch.setattr(
        "ltlsplitter.gui.pages.import_split.QSettings",
        lambda *a, **kw: QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat),
    )
    page = ImportSplitPage(state if state is not None else ProjectState())
    page.show()
    return page


# -- API key visibility toggle --------------------------------------------------------------


def test_api_key_field_starts_visible_with_no_saved_key(qtbot, monkeypatch, tmp_path):
    page = _isolated_page(monkeypatch, tmp_path)
    qtbot.addWidget(page)

    assert page.api_key_edit.isVisible()
    assert not page.api_key_status_label.isVisible()
    assert not page.api_key_change_button.isVisible()
    assert page.api_key_status_label.text() == "No API key set"


def test_api_key_field_collapses_once_a_key_is_entered(qtbot, monkeypatch, tmp_path):
    page = _isolated_page(monkeypatch, tmp_path)
    qtbot.addWidget(page)

    page.api_key_edit.setText("sk-ant-test123")
    page._on_api_key_editing_finished()

    assert not page.api_key_edit.isVisible()
    assert page.api_key_status_label.isVisible()
    assert page.api_key_status_label.text() == "API key set"
    assert page.api_key_change_button.isVisible()
    assert page.api_key_change_button.text() == "Change"


def test_empty_key_on_editing_finished_stays_in_editing_mode(qtbot, monkeypatch, tmp_path):
    """Nothing to hide behind a "key set" button if the field was left empty."""
    page = _isolated_page(monkeypatch, tmp_path)
    qtbot.addWidget(page)

    page.api_key_edit.setText("")
    page._on_api_key_editing_finished()

    assert page.api_key_edit.isVisible()
    assert not page.api_key_status_label.isVisible()


def test_change_button_reopens_the_edit_field(qtbot, monkeypatch, tmp_path):
    page = _isolated_page(monkeypatch, tmp_path)
    qtbot.addWidget(page)
    page.api_key_edit.setText("sk-ant-test123")
    page._on_api_key_editing_finished()
    assert not page.api_key_edit.isVisible()

    page._on_api_key_change_clicked()

    assert page.api_key_edit.isVisible()
    assert not page.api_key_status_label.isVisible()
    assert page.api_key_edit.text() == "sk-ant-test123"


def test_api_key_field_starts_collapsed_when_a_key_was_already_saved(qtbot, monkeypatch, tmp_path):
    """A key saved in an earlier session (QSettings persists across runs) must not be shown in
    plain/masked form on screen just because the page was freshly constructed."""
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    settings.setValue("anthropic/api_key", "sk-ant-preexisting")
    settings.sync()

    page = _isolated_page(monkeypatch, tmp_path)
    qtbot.addWidget(page)

    assert not page.api_key_edit.isVisible()
    assert page.api_key_status_label.isVisible()
    assert page.api_key_status_label.text() == "API key set"


def test_on_show_lists_imported_requirements(qtbot):
    state = _state_with_import()
    page = ImportSplitPage(state)
    qtbot.addWidget(page)

    page.on_show()

    assert page.requirement_tree.topLevelItemCount() == 1


def test_requirement_list_shows_only_the_id(qtbot):
    state = _state_with_import()
    page = ImportSplitPage(state)
    qtbot.addWidget(page)

    page.on_show()

    item = page.requirement_tree.topLevelItem(0)
    assert item.text(0) == "r1"
    assert item.toolTip(0) == "the system shall..."


def test_selecting_requirement_shows_formula_and_variables(qtbot):
    state = _state_with_import()
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.on_show()

    _select(page, "r1")

    assert state.selected_requirement_id == "r1"
    assert "(H (a -> b))" in page.formula_label.text()
    assert "a" in page.variables_label.text() and "b" in page.variables_label.text()


def test_accept_without_suggestion_shows_message(qtbot, monkeypatch):
    called = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **kw: called.append(True))
    state = _state_with_import()
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.on_show()
    _select(page, "r1")

    page._on_accept_clicked()

    _wait_for_llm(qtbot, page)

    assert called == [True]


def test_suggest_split_populates_suggestion(qtbot, monkeypatch):
    monkeypatch.setattr(
        "ltlsplitter.gui.pages.import_split.suggest_split",
        lambda pt, ft, api_key=None, strength=0: SplitSuggestion(should_split=True, rationale="two obligations", suggested_count=2),
    )
    state = _state_with_import()
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.on_show()
    _select(page, "r1")

    page._on_suggest_clicked()

    _wait_for_llm(qtbot, page)

    assert state.split_suggestion.should_split is True
    assert "two obligations" in page.suggestion_label.text()


def test_accept_decomposes_and_populates_sub_formulas(qtbot, monkeypatch):
    monkeypatch.setattr(
        "ltlsplitter.gui.pages.import_split.decompose",
        lambda parent_id, pt, ft, count, api_key=None, feedback=None, strength=0: [
            SubFormula(id="r1.1", pt_formula="(H a)", ft_formula="(G a)"),
            SubFormula(id="r1.2", pt_formula="(H b)", ft_formula="(G b)"),
        ],
    )
    state = _state_with_import()
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.on_show()
    _select(page, "r1")
    state.split_suggestion = SplitSuggestion(should_split=True, rationale="x", suggested_count=2)

    page._on_accept_clicked()

    _wait_for_llm(qtbot, page)

    assert state.split_accepted is True
    assert len(state.sub_formulas) == 2
    assert page.sub_formula_list.count() == 2


def test_force_split_button_hidden_until_llm_recommends_against_splitting(qtbot, monkeypatch):
    monkeypatch.setattr(
        "ltlsplitter.gui.pages.import_split.suggest_split",
        lambda pt, ft, api_key=None, strength=0: SplitSuggestion(should_split=False, rationale="already atomic", suggested_count=1),
    )
    state = _state_with_import()
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.show()
    page.on_show()
    _select(page, "r1")
    assert not page.force_split_button.isVisible()

    page._on_suggest_clicked()

    _wait_for_llm(qtbot, page)

    assert page.force_split_button.isVisible()


def test_force_split_button_hidden_when_llm_recommends_splitting(qtbot, monkeypatch):
    monkeypatch.setattr(
        "ltlsplitter.gui.pages.import_split.suggest_split",
        lambda pt, ft, api_key=None, strength=0: SplitSuggestion(should_split=True, rationale="two obligations", suggested_count=2),
    )
    state = _state_with_import()
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.show()
    page.on_show()
    _select(page, "r1")

    page._on_suggest_clicked()

    _wait_for_llm(qtbot, page)

    assert not page.force_split_button.isVisible()


def test_force_split_requests_a_split_from_the_llm_even_though_none_was_recommended(qtbot, monkeypatch):
    captured = {}

    def fake_decompose(parent_id, pt, ft, count, api_key=None, feedback=None, strength=0):
        captured["count"] = count
        return [
            SubFormula(id="r1.1", pt_formula="(H a)", ft_formula="(G a)"),
            SubFormula(id="r1.2", pt_formula="(H b)", ft_formula="(G b)"),
        ]

    monkeypatch.setattr("ltlsplitter.gui.pages.import_split.decompose", fake_decompose)
    state = _state_with_import()
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.on_show()
    _select(page, "r1")
    state.split_suggestion = SplitSuggestion(should_split=False, rationale="already atomic", suggested_count=1)

    page._on_force_split_clicked()

    _wait_for_llm(qtbot, page)

    assert captured["count"] is None  # no fixed target -- the LLM decides how many parts
    assert state.split_accepted is True
    assert len(state.sub_formulas) == 2


def test_reject_keeps_original_as_active_formula(qtbot):
    state = _state_with_import()
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.on_show()
    _select(page, "r1")
    state.split_accepted = True
    state.sub_formulas = [SubFormula(id="r1.1", pt_formula="(H a)", ft_formula="(G a)")]

    page._on_reject_clicked()

    assert state.split_accepted is False
    assert [s.id for s in state.active_sub_formulas()] == ["r1"]


# -- assumption checkbox ------------------------------------------------------------------


def _state_with_two_requirements() -> ProjectState:
    fret_import = FretImport(
        project="demo",
        requirements=[
            FretRequirement(reqid="r1", fulltext="...", pt_formula="(H a)", ft_formula="(G a)"),
            FretRequirement(reqid="r2", fulltext="...", pt_formula="(H b)", ft_formula="(G b)"),
        ],
        variables=[Variable(name="a", type=VariableType.BOOL), Variable(name="b", type=VariableType.BOOL)],
    )
    return ProjectState(fret_import=fret_import)


def test_toggling_assumption_checkbox_updates_the_requirement(qtbot):
    state = _state_with_two_requirements()
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.on_show()

    item = page.requirement_tree.topLevelItem(0)
    item.setCheckState(1, Qt.CheckState.Checked)

    assert state.fret_import.requirement("r1").is_assumption is True
    assert state.fret_import.requirement("r2").is_assumption is False


def test_delete_button_and_suggest_split_only_show_for_the_selected_requirement(qtbot):
    state = _state_with_two_requirements()
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.on_show()
    tree = page.requirement_tree
    r1, r2 = tree.topLevelItem(0), tree.topLevelItem(1)

    assert page.suggest_button.isHidden() and page.edit_requirement_button.isHidden()
    assert tree.itemWidget(r1, 2) is None and tree.itemWidget(r2, 2) is None

    _select(page, "r1")
    assert not page.suggest_button.isHidden() and not page.edit_requirement_button.isHidden()
    assert tree.itemWidget(r1, 2).text() == "×"
    assert tree.itemWidget(r2, 2) is None

    _select(page, "r2")
    assert tree.itemWidget(r1, 2) is None
    assert tree.itemWidget(r2, 2) is not None


def test_the_row_delete_button_deletes_its_requirement(qtbot, monkeypatch):
    state = _state_with_two_requirements()
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.on_show()
    _select(page, "r1")

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.Yes)
    page.requirement_tree.itemWidget(page.requirement_tree.topLevelItem(0), 2).click()

    assert state.fret_import.requirement("r1") is None
    assert page.suggest_button.isHidden() and page.edit_requirement_button.isHidden()


def test_delete_removes_a_leaf_requirement(qtbot, monkeypatch):
    state = _state_with_two_requirements()
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.on_show()
    _select(page, "r1")

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.Yes)
    page._on_delete_clicked()

    assert state.fret_import.requirement("r1") is None
    assert state.fret_import.requirement("r2") is not None
    assert page.requirement_tree.topLevelItemCount() == 1
    assert state.selected_requirement_id is None


def test_delete_cascades_to_a_split_group(qtbot, monkeypatch):
    fret_import = FretImport(
        project="demo",
        requirements=[
            FretRequirement(reqid="r1", fulltext="...", pt_formula="(H (a & b))", ft_formula="(G (a & b))"),
            FretRequirement(reqid="r1.1", fulltext="...", pt_formula="(H a)", ft_formula="(G a)", parent_reqid="r1"),
            FretRequirement(reqid="r1.2", fulltext="...", pt_formula="(H b)", ft_formula="(G b)", parent_reqid="r1"),
            FretRequirement(reqid="r2", fulltext="...", pt_formula="(H c)", ft_formula="(G c)"),
        ],
        variables=[Variable(name="a", type=VariableType.BOOL), Variable(name="b", type=VariableType.BOOL)],
    )
    state = ProjectState(fret_import=fret_import)
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.on_show()
    _select(page, "r1")

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.Yes)
    page._on_delete_clicked()

    assert [r.reqid for r in state.fret_import.requirements] == ["r2"]
    assert page.requirement_tree.topLevelItemCount() == 1


def test_delete_is_a_no_op_when_the_user_cancels_the_confirmation(qtbot, monkeypatch):
    state = _state_with_two_requirements()
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.on_show()
    _select(page, "r1")

    monkeypatch.setattr(QMessageBox, "question", lambda *a, **kw: QMessageBox.StandardButton.No)
    page._on_delete_clicked()

    assert state.fret_import.requirement("r1") is not None
    assert state.fret_import.requirement("r2") is not None


def test_delete_without_a_selection_shows_a_message(qtbot, monkeypatch):
    state = _state_with_two_requirements()
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.on_show()

    calls = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **kw: calls.append(a))
    page._on_delete_clicked()

    assert len(calls) == 1
    assert len(state.fret_import.requirements) == 2


# -- save-as-new-file flow (real temp files, QInputDialog mocked to avoid a real modal) -------


def test_accept_saves_split_as_new_file_nested_under_parent(qtbot, monkeypatch, tmp_path):
    source_path = _write_fret_file(tmp_path)
    state = ProjectState(fret_import=import_fret_file(source_path), fret_import_path=source_path)
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.on_show()
    _select(page, "r1")
    state.split_suggestion = SplitSuggestion(should_split=True, rationale="x", suggested_count=2)

    monkeypatch.setattr(
        "ltlsplitter.gui.pages.import_split.decompose",
        lambda parent_id, pt, ft, count, api_key=None, feedback=None, strength=0: [
            SubFormula(id="r1.1", pt_formula="(H a)", ft_formula="(G a)"),
            SubFormula(id="r1.2", pt_formula="(H b)", ft_formula="(G b)"),
        ],
    )
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **kw: ("r1_split", True))
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **kw: None)

    page._on_accept_clicked()

    _wait_for_llm(qtbot, page)

    export_path = tmp_path / "ltlsplitter_exports" / "r1_split.json"
    assert export_path.is_file()
    assert state.fret_import_path == str(export_path)
    assert len(state.fret_import.requirements) == 3
    child = state.fret_import.requirement("r1.1")
    assert child is not None
    assert child.parent_reqid == "r1"

    parent_item = page.requirement_tree.topLevelItem(0)
    assert parent_item.text(0) == "r1"
    assert parent_item.childCount() == 2

    # the original source file must be untouched
    original = json.loads(open(source_path).read())
    assert len(original["requirements"]) == 1

    # Regression test: _save_split's own success path re-selects the parent requirement,
    # which resets state.sub_formulas/split_accepted via the ordinary "user picked a
    # different requirement" handler -- a split that was JUST successfully saved must still
    # be found (via parent_reqid, now that it's a real persisted requirement) rather than
    # stage 2 reporting "not split" for a split that, in fact, was saved.
    assert [s.id for s in state.active_sub_formulas()] == ["r1.1", "r1.2"]


def test_saving_a_split_keeps_it_accepted_and_the_decision_buttons_hidden(qtbot, monkeypatch, tmp_path):
    # Saving rebuilds the tree and re-selects the parent; that used to reset the split and bring
    # Accept/Reject back, with the LLM's suggestion relabelled as an "LTLsplit search" result.
    source_path = _write_fret_file(tmp_path)
    state = ProjectState(fret_import=import_fret_file(source_path), fret_import_path=source_path)
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.show()
    page.on_show()
    _select(page, "r1")
    suggestion = SplitSuggestion(should_split=True, rationale="x", suggested_count=2)
    state.search_results["r1"] = suggestion
    page._show_suggestion(suggestion)
    monkeypatch.setattr(
        "ltlsplitter.gui.pages.import_split.decompose",
        lambda parent_id, pt, ft, count, api_key=None, feedback=None, strength=0: [
            SubFormula(id="r1.1", pt_formula="(H a)", ft_formula="(G a)"),
            SubFormula(id="r1.2", pt_formula="(H b)", ft_formula="(G b)"),
        ],
    )
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **kw: ("r1_split", True))
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **kw: None)

    page._on_accept_clicked()
    _wait_for_llm(qtbot, page)

    assert state.split_accepted is True
    assert not page.accept_button.isVisible()
    assert not page.reject_button.isVisible()
    assert "LTLsplit search" not in page.suggestion_label.text()


def test_second_split_in_same_session_reuses_the_first_export_without_prompting(qtbot, monkeypatch, tmp_path):
    data = {
        "requirements": [
            {
                "reqid": "r1", "fulltext": "...", "project": "demo",
                "semantics": {"pt": "(H (a -> b))", "ft": "(G (a -> b))", "variables": ["a", "b"]},
            },
            {
                "reqid": "r2", "fulltext": "...", "project": "demo",
                "semantics": {"pt": "(H (c -> d))", "ft": "(G (c -> d))", "variables": ["c", "d"]},
            },
        ],
        "variables": [
            {"variable_name": "a", "dataType": "boolean", "idType": "Input"},
            {"variable_name": "b", "dataType": "boolean", "idType": "Output"},
            {"variable_name": "c", "dataType": "boolean", "idType": "Input"},
            {"variable_name": "d", "dataType": "boolean", "idType": "Output"},
        ],
    }
    source_path = tmp_path / "source.json"
    source_path.write_text(json.dumps(data))
    state = ProjectState(fret_import=import_fret_file(str(source_path)), fret_import_path=str(source_path))
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.on_show()

    monkeypatch.setattr(
        "ltlsplitter.gui.pages.import_split.decompose",
        lambda parent_id, pt, ft, count, api_key=None, feedback=None, strength=0: [
            SubFormula(id=f"{parent_id}.1", pt_formula="(H x)", ft_formula="(G x)"),
            SubFormula(id=f"{parent_id}.2", pt_formula="(H y)", ft_formula="(G y)"),
        ],
    )
    prompt_calls = []
    monkeypatch.setattr(
        QInputDialog, "getText",
        lambda *a, **kw: (prompt_calls.append(1), ("r1_split", True))[1],
    )
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **kw: None)

    _select(page, "r1")
    state.split_suggestion = SplitSuggestion(should_split=True, rationale="x", suggested_count=2)
    page._on_accept_clicked()
    _wait_for_llm(qtbot, page)

    assert len(prompt_calls) == 1
    first_export_path = state.fret_import_path
    assert first_export_path == str(tmp_path / "ltlsplitter_exports" / "r1_split.json")

    _select(page, "r2")
    state.split_suggestion = SplitSuggestion(should_split=True, rationale="x", suggested_count=2)
    page._on_accept_clicked()
    _wait_for_llm(qtbot, page)

    # No second prompt, and it's still the SAME file -- not a second one, and not nested
    # inside itself (Path(".../ltlsplitter_exports/r1_split.json").parent / "ltlsplitter_exports"
    # would have been the old, pre-fix behavior's bug).
    assert len(prompt_calls) == 1
    assert state.fret_import_path == first_export_path
    assert state.session_export_path == first_export_path

    reqids = {r.reqid for r in state.fret_import.requirements}
    assert reqids == {"r1", "r1.1", "r1.2", "r2", "r2.1", "r2.2"}
    assert state.fret_import.requirement("r2.1").parent_reqid == "r2"

    # the original source file must still be untouched
    original = json.loads(source_path.read_text())
    assert len(original["requirements"]) == 2


def test_import_dispatches_smv_files_to_the_smv_importer(qtbot, monkeypatch, tmp_path):
    source_path = tmp_path / "model.smv"
    source_path.write_text("VAR a : boolean;\nLTLSPEC G a;\n")
    page = _isolated_page(monkeypatch, tmp_path)
    qtbot.addWidget(page)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **kw: (str(source_path), ""))

    page._on_import_clicked()

    assert page.state.fret_import is not None
    assert page.state.fret_import.project == "model"
    assert page.state.fret_import.requirement("smv_req_1").ft_formula == "G a"


def test_import_shows_an_error_for_an_invalid_smv_file(qtbot, monkeypatch, tmp_path):
    source_path = tmp_path / "not_really.smv"
    source_path.write_text("this is not NuSMV syntax at all\n")
    page = _isolated_page(monkeypatch, tmp_path)
    qtbot.addWidget(page)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **kw: (str(source_path), ""))
    called = []
    monkeypatch.setattr(QMessageBox, "critical", lambda *a, **kw: called.append(True))

    page._on_import_clicked()

    assert called == [True]
    assert page.state.fret_import is None


def test_session_export_path_resets_on_a_fresh_import(qtbot, monkeypatch, tmp_path):
    page = _isolated_page(monkeypatch, tmp_path, state=_state_with_import())
    qtbot.addWidget(page)
    page.on_show()
    page.state.session_export_path = "/some/previous/export.json"

    source_path = _write_fret_file(tmp_path)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **kw: (source_path, ""))
    page._on_import_clicked()

    assert page.state.session_export_path == ""


def test_accept_skips_save_when_dialog_cancelled(qtbot, monkeypatch, tmp_path):
    source_path = _write_fret_file(tmp_path)
    state = ProjectState(fret_import=import_fret_file(source_path), fret_import_path=source_path)
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.on_show()
    _select(page, "r1")
    state.split_suggestion = SplitSuggestion(should_split=True, rationale="x", suggested_count=2)

    monkeypatch.setattr(
        "ltlsplitter.gui.pages.import_split.decompose",
        lambda parent_id, pt, ft, count, api_key=None, feedback=None, strength=0: [
            SubFormula(id="r1.1", pt_formula="(H a)", ft_formula="(G a)"),
        ],
    )
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **kw: ("", False))

    page._on_accept_clicked()

    _wait_for_llm(qtbot, page)

    assert state.fret_import_path == source_path
    assert not (tmp_path / "ltlsplitter_exports").exists()
    # the split itself still happened in memory -- only saving was skipped
    assert state.split_accepted is True
    assert len(state.sub_formulas) == 1


def test_llm_call_runs_off_the_gui_thread_and_locks_split_controls(qtbot, monkeypatch):
    """A slow LLM reply must not freeze the window (the desktop's "not responding" prompt)."""
    import threading

    release = threading.Event()

    def slow_suggest(pt, ft, api_key=None, strength=0):
        release.wait(5)
        return SplitSuggestion(should_split=True, rationale="two obligations", suggested_count=2)

    monkeypatch.setattr("ltlsplitter.gui.pages.import_split.suggest_split", slow_suggest)
    state = _state_with_import()
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.on_show()
    _select(page, "r1")

    page._on_suggest_clicked()  # returns immediately; the reply is still pending

    assert page._llm_thread is not None
    assert not page.suggest_button.isEnabled()
    assert not page.requirement_tree.isEnabled()

    release.set()
    _wait_for_llm(qtbot, page)

    assert page.suggest_button.isEnabled()
    assert page.requirement_tree.isEnabled()
    assert "two obligations" in page.suggestion_label.text()


# -- ptLTL / ftLTL view -------------------------------------------------------------------


def _page_with_two_sub_formulas(qtbot):
    state = _state_with_import()
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.on_show()
    _select(page, "r1")
    state.split_accepted = True
    state.sub_formulas = [
        SubFormula(id="r1.1", pt_formula="(H a)", ft_formula="(G a)"),
        SubFormula(id="r1.2", pt_formula="(H b)", ft_formula="(G b)"),
    ]
    page._refresh_sub_formula_list()
    return state, page


def test_formula_view_defaults_to_both(qtbot):
    _state, page = _page_with_two_sub_formulas(qtbot)

    assert page.formula_view == "both"
    assert "(H (a -> b))" in page.formula_label.text() and "(G (a -> b))" in page.formula_label.text()
    assert page.sub_formula_list.item(0).text() == "r1.1 | pt: (H a) | ft: (G a)"


def test_formula_view_ft_shows_only_future_time(qtbot):
    _state, page = _page_with_two_sub_formulas(qtbot)

    page.formula_view_buttons["ft"].setChecked(True)

    assert page.formula_label.text() == "(G (a -> b))"
    assert "ftLTL" in page.formula_heading.text()
    assert [page.sub_formula_list.item(i).text() for i in range(2)] == ["r1.1 | (G a)", "r1.2 | (G b)"]
    assert "(H a)" in page.sub_formula_list.item(0).toolTip()  # hidden formula still reachable


def test_formula_view_pt_shows_only_past_time(qtbot):
    _state, page = _page_with_two_sub_formulas(qtbot)

    page.formula_view_buttons["pt"].setChecked(True)

    assert page.formula_label.text() == "(H (a -> b))"
    assert page.sub_formula_list.item(1).text() == "r1.2 | (H b)"


def test_formula_view_choice_is_remembered(qtbot):
    _state, page = _page_with_two_sub_formulas(qtbot)
    page.formula_view_buttons["ft"].setChecked(True)

    second = ImportSplitPage(_state_with_import())
    qtbot.addWidget(second)

    assert second.formula_view == "ft"
    assert second.formula_view_buttons["ft"].isChecked()


def test_editing_in_single_view_keeps_the_hidden_formula(qtbot):
    state, page = _page_with_two_sub_formulas(qtbot)
    page.formula_view_buttons["ft"].setChecked(True)

    page.sub_formula_list.item(0).setText("r1.1 | (G (a | c))")

    assert state.sub_formulas[0] == SubFormula(id="r1.1", pt_formula="(H a)", ft_formula="(G (a | c))")


# -- "LTLsplit search" -----------------------------------------------------------------------


def test_search_flags_only_requirements_the_llm_recommends_splitting(qtbot, monkeypatch):
    def fake_suggest_split(pt, ft, api_key=None, strength=0):
        return SplitSuggestion(should_split=(pt == "(H a)"), rationale="x", suggested_count=2)

    monkeypatch.setattr("ltlsplitter.gui.pages.import_split.suggest_split", fake_suggest_split)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **kw: None)
    state = _state_with_two_requirements()
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.on_show()

    page._on_search_clicked()
    qtbot.waitUntil(lambda: page._llm_thread is None, timeout=5000)

    assert state.recommended_split_reqids == {"r1"}
    assert _is_painted_highlighted(page, "r1") is True
    assert _is_painted_highlighted(page, "r2") is False
    assert page.search_button.text() == "LTLsplit search"
    assert page.search_button.isEnabled()


def test_accepting_a_split_clears_its_highlight(qtbot, monkeypatch):
    def fake_decompose(parent_id, pt, ft, count, api_key=None, feedback=None, strength=0):
        return [
            SubFormula(id="r1.1", pt_formula="(H a)", ft_formula="(G a)"),
            SubFormula(id="r1.2", pt_formula="(H b)", ft_formula="(G b)"),
        ]

    monkeypatch.setattr("ltlsplitter.gui.pages.import_split.decompose", fake_decompose)
    state = _state_with_two_requirements()
    state.recommended_split_reqids = {"r1", "r2"}
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.on_show()
    _select(page, "r1")
    state.split_suggestion = SplitSuggestion(should_split=True, rationale="x", suggested_count=2)

    page._on_accept_clicked()
    qtbot.waitUntil(lambda: page._llm_thread is None, timeout=5000)

    assert state.recommended_split_reqids == {"r2"}  # r1's decision is made, r2's is untouched
    assert _is_painted_highlighted(page, "r2") is True


def test_rejecting_a_split_clears_its_highlight(qtbot):
    state = _state_with_two_requirements()
    state.recommended_split_reqids = {"r1", "r2"}
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.on_show()
    _select(page, "r1")

    page._on_reject_clicked()

    assert state.recommended_split_reqids == {"r2"}
    assert _is_painted_highlighted(page, "r1") is False
    assert _is_painted_highlighted(page, "r2") is True


def test_search_stops_and_reports_missing_api_key(qtbot, monkeypatch):
    from ltlsplitter.core.llm_decompose import MissingAPIKeyError

    def raise_missing_key(pt, ft, api_key=None, strength=0):
        raise MissingAPIKeyError("no key")

    monkeypatch.setattr("ltlsplitter.gui.pages.import_split.suggest_split", raise_missing_key)
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **kw: None)
    state = _state_with_two_requirements()
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.on_show()

    page._on_search_clicked()
    qtbot.waitUntil(lambda: page._llm_thread is None, timeout=5000)

    assert state.recommended_split_reqids == set()
    assert page.search_button.text() == "LTLsplit search"
    assert page.search_button.isEnabled()


def test_editing_in_both_view_allows_disjunction_in_formulas(qtbot):
    state, page = _page_with_two_sub_formulas(qtbot)

    page.sub_formula_list.item(0).setText("r1.1 | pt: (H (a | c)) | ft: (G (a | c))")

    assert state.sub_formulas[0] == SubFormula(id="r1.1", pt_formula="(H (a | c))", ft_formula="(G (a | c))")


def _state_with_unformalized_requirement() -> ProjectState:
    state = _state_with_two_requirements()
    state.fret_import.requirements.append(FretRequirement(reqid="r3", fulltext="todo", pt_formula="", ft_formula=""))
    return state


def test_search_reports_a_summary_even_when_nothing_is_recommended(qtbot, monkeypatch):
    """Regression: a search where the LLM kept every requirement whole used to end silently --
    indistinguishable from a search that never ran."""
    asked = []

    def fake_suggest_split(pt, ft, api_key=None, strength=0):
        asked.append(pt)
        return SplitSuggestion(should_split=False, rationale="single obligation", suggested_count=1,
                               refactoring_opportunity="lazy_requirement")

    monkeypatch.setattr("ltlsplitter.gui.pages.import_split.suggest_split", fake_suggest_split)
    summaries = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **kw: summaries.append(a[2]))
    state = _state_with_unformalized_requirement()
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.on_show()

    page._on_search_clicked()
    qtbot.waitUntil(lambda: page._llm_thread is None, timeout=5000)

    assert len(asked) == 2  # r3 has no formula and is not sent to the LLM
    assert len(summaries) == 1
    summary = summaries[0]
    assert "Checked 2 requirement(s)." in summary
    assert "No split recommended" in summary
    assert "2 lazy requirement" in summary
    assert "Skipped 1 with no formula: r3" in summary
    assert page.search_status_label.text() == summary


def test_selecting_a_searched_requirement_shows_the_search_verdict(qtbot, monkeypatch):
    monkeypatch.setattr(
        "ltlsplitter.gui.pages.import_split.suggest_split",
        lambda pt, ft, api_key=None, strength=0: SplitSuggestion(should_split=False, rationale=f"why {pt}", suggested_count=1),
    )
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **kw: None)
    state = _state_with_two_requirements()
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.on_show()
    page._on_search_clicked()
    qtbot.waitUntil(lambda: page._llm_thread is None, timeout=5000)

    _select(page, "r2")

    assert "LTLsplit search: No split recommended" in page.suggestion_label.text()
    assert "why (H b)" in page.suggestion_label.text()
    assert state.split_suggestion is state.search_results["r2"]
    assert not page.force_split_button.isHidden()


def test_search_with_only_unformalized_requirements_says_so(qtbot, monkeypatch):
    calls = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **kw: calls.append(a[2]))
    state = ProjectState(fret_import=FretImport(project="p", requirements=[
        FretRequirement(reqid="r1", fulltext="", pt_formula="", ft_formula="")]))
    page = ImportSplitPage(state)
    qtbot.addWidget(page)

    page._on_search_clicked()

    assert "1 have no formula" in calls[0]
    assert page._llm_thread is None


# -- AST complexity display, split strength, decision buttons ---------------------------------


def _isolated_settings(monkeypatch, tmp_path):
    """Keeps the slider's saved value out of the real user settings."""
    from PySide6.QtCore import QSettings
    QSettings.setPath(QSettings.Format.NativeFormat, QSettings.Scope.UserScope, str(tmp_path))
    QSettings("LTLsplitter", "LTLsplitter").remove("split/strength")


def test_complexity_label_shows_the_ast_metrics(qtbot, monkeypatch):
    from ltlsplitter.core import ast_complexity as ac
    from ltlsplitter.core.spot_complexity import SpotComplexity

    monkeypatch.setattr(ac, "spot_complexity", lambda ft, _v: SpotComplexity(4, "safety"))
    page = ImportSplitPage(_state_with_import())
    qtbot.addWidget(page)
    page.on_show()
    _select(page, "r1")

    # Parser metrics at once, Spot's added from the background thread when it answers.
    qtbot.waitUntil(lambda: "Spot size" in page.complexity_label.text(), timeout=5000)
    assert page.complexity_label.text() == (
        "Complexity (AST): pt size 4, depth 1 | ft size 4, depth 1 | Spot size 4, safety"
    )
    assert not hasattr(page, "ast_complexity_button")


def test_a_slow_spot_never_blocks_selecting_a_requirement(qtbot, monkeypatch):
    """Spot's class took its full 30 s timeout on the Ventilator's bounded formulas, on the GUI
    thread, several times per selection -- the window showed "not responding"."""
    import threading
    import time
    from ltlsplitter.core import ast_complexity as ac
    from ltlsplitter.core.spot_complexity import SpotComplexity

    release = threading.Event()

    def slow_spot(ft, _v):
        release.wait(5)
        return SpotComplexity(4, "safety")

    monkeypatch.setattr(ac, "spot_complexity", slow_spot)
    page = ImportSplitPage(_state_with_import())
    qtbot.addWidget(page)
    page.on_show()
    start = time.monotonic()
    _select(page, "r1")
    assert time.monotonic() - start < 1
    assert page.complexity_label.text().endswith("Spot: computing…")
    release.set()
    qtbot.waitUntil(lambda: "Spot size 4, safety" in page.complexity_label.text(), timeout=5000)


def test_split_strength_slider_defaults_to_zero_and_reaches_the_llm(qtbot, monkeypatch, tmp_path):
    _isolated_settings(monkeypatch, tmp_path)
    seen = []
    monkeypatch.setattr(
        "ltlsplitter.gui.pages.import_split.suggest_split",
        lambda pt, ft, api_key=None, strength=0: seen.append(strength)
        or SplitSuggestion(should_split=True, rationale="x", suggested_count=2),
    )
    state = _state_with_import()
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.on_show()
    _select(page, "r1")
    assert page.strength_slider.value() == 0 and state.split_strength == 0
    assert page.strength_value_label.text() == "0 Default"

    page.strength_slider.setValue(2)
    assert state.split_strength == 2
    assert page.strength_value_label.text() == "+2 Very ambitious"
    page._on_suggest_clicked()
    _wait_for_llm(qtbot, page)
    assert seen == [2]


def test_accept_and_reject_only_appear_after_a_suggestion_and_vanish_once_used(qtbot, monkeypatch):
    monkeypatch.setattr(
        "ltlsplitter.gui.pages.import_split.suggest_split",
        lambda pt, ft, api_key=None, strength=0: SplitSuggestion(should_split=True, rationale="x", suggested_count=2),
    )
    state = _state_with_import()
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.show()
    page.on_show()
    _select(page, "r1")
    assert not page.accept_button.isVisible() and not page.reject_button.isVisible()

    page._on_suggest_clicked()
    _wait_for_llm(qtbot, page)
    assert page.accept_button.isVisible() and page.reject_button.isVisible()

    page.reject_button.click()
    assert not page.accept_button.isVisible() and not page.reject_button.isVisible()

    page._on_suggest_clicked()  # a new suggestion brings them back
    _wait_for_llm(qtbot, page)
    assert page.accept_button.isVisible()


def test_splitting_a_fret_parent_keeps_its_fret_child_requirement(qtbot, monkeypatch, tmp_path):
    """FRET's own children (Ventilator: FUN26 -> CONT33) used to be treated as a previous
    split: shown nested, then deleted when the parent was split."""
    import json

    data = {"requirements": [
        {"reqid": "FUN26", "fulltext": "...", "project": "demo",
         "semantics": {"pt": "(H (a & b))", "ft": "(G (a & b))", "variables": ["a", "b"]}},
        {"reqid": "CONT33", "parent_reqid": "FUN26", "fulltext": "...", "project": "demo",
         "semantics": {"pt": "(H a)", "ft": "(G a)", "variables": ["a"]}},
    ], "variables": [
        {"variable_name": "a", "dataType": "boolean", "idType": "Input"},
        {"variable_name": "b", "dataType": "boolean", "idType": "Input"},
    ]}
    source_path = tmp_path / "source.json"
    source_path.write_text(json.dumps(data))
    state = ProjectState(fret_import=import_fret_file(str(source_path)), fret_import_path=str(source_path))
    page = ImportSplitPage(state)
    qtbot.addWidget(page)
    page.on_show()

    assert page.requirement_tree.topLevelItemCount() == 2  # side by side, not nested
    _select(page, "FUN26")
    assert state.active_sub_formulas()[0].id == "FUN26"  # CONT33 isn't FUN26's split

    monkeypatch.setattr(
        "ltlsplitter.gui.pages.import_split.decompose",
        lambda parent_id, pt, ft, count, api_key=None, feedback=None, strength=0: [
            SubFormula(id=f"{parent_id}.1", pt_formula="(H a)", ft_formula="(G a)"),
            SubFormula(id=f"{parent_id}.2", pt_formula="(H b)", ft_formula="(G b)"),
        ],
    )
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **kw: ("split", True))
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **kw: None)
    state.split_suggestion = SplitSuggestion(should_split=True, rationale="x", suggested_count=2)
    page._on_accept_clicked()
    _wait_for_llm(qtbot, page)

    assert {r.reqid for r in state.fret_import.requirements} == {"FUN26", "CONT33", "FUN26.1", "FUN26.2"}
    assert [s.id for s in state.active_sub_formulas()] == ["FUN26.1", "FUN26.2"]

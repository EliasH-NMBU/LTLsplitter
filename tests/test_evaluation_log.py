import csv
from datetime import datetime

from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

from ltlsplitter.core.evaluation_log import (
    COLUMNS,
    EVALUATION_FILE_NAME,
    append_evaluation,
    evaluation_row,
    use_case_folder_name,
)
from ltlsplitter.core.models import DecompositionValidation, FretRequirement, SubFormula, ToolCheckResult
from ltlsplitter.core.project_state import ProjectState
from ltlsplitter.gui.pages.decomposition_validation import DecompositionValidationPage
from ltlsplitter.gui.pages.import_split import ImportSplitPage

_REQ = FretRequirement(reqid="r1\t", fulltext="", pt_formula="(H (p -> (a & b)))", ft_formula="(G (p -> (a & b)))")
_SUBS = [SubFormula("r1.1", "(H (p -> a))", "(G (p -> a))"), SubFormula("r1.2", "(H (p -> b))", "(G (p -> b))")]


def _validation(spin_status="pass", nd_spot_status="pass") -> DecompositionValidation:
    eq = [ToolCheckResult("nuXmv", True, status="pass"), ToolCheckResult("Spot", True, status="pass"),
          ToolCheckResult("SPIN", spin_status == "pass", status=spin_status)]
    nd = {s.id: [ToolCheckResult("nuXmv", True, status="pass"),
                 ToolCheckResult("Spot", nd_spot_status == "pass" or s.id == "r1.1", status="pass" if s.id == "r1.1" else nd_spot_status),
                 ToolCheckResult("SPIN", True, status="pass")] for s in _SUBS}
    return DecompositionValidation(equivalence=eq, nondegeneracy=nd)


def test_use_case_folder_name_comes_from_the_project_name():
    assert use_case_folder_name("VALU3S Use Case 6") == "VALU3S_Use_Case_6"
    assert use_case_folder_name("", "/x/model.smv") == "model"
    assert use_case_folder_name("  ") == "unnamed_use_case"


def test_evaluation_row_complexity_columns():
    row = evaluation_row("UC", _REQ, _SUBS, _validation(), declared_names={"p", "a", "b"},
                         timestamp=datetime(2026, 11, 23, 12, 0))
    # original: H, ->, & = 3 operators + 0.5 * 3 variables = 4.5 ; each part: H, -> = 2 + 1 = 3
    assert row["requirement_id"] == "r1"
    assert row["sub_requirement_count"] == 2
    assert row["sub_requirement_ids"] == "r1.1 r1.2"
    assert (row["original_complexity_pt"], row["decomp_total_complexity_pt"], row["decomp_mean_complexity_pt"],
            row["decomp_max_complexity_pt"]) == (4.5, 6.0, 3.0, 3.0)
    assert (row["delta_total_complexity_pt"], row["delta_mean_complexity_pt"]) == (1.5, -1.5)
    assert row["delta_total_complexity_ft"] == 1.5
    assert row["timestamp"] == "2026-11-23T12:00:00"


def test_evaluation_row_tool_statuses_distinguish_fail_and_error():
    row = evaluation_row("UC", _REQ, _SUBS, _validation(spin_status="error", nd_spot_status="fail"))
    assert (row["soundness_nuxmv"], row["soundness_spot"], row["soundness_spin"]) == ("PASS", "PASS", "ERROR")
    assert row["semantic_spread_nuxmv"] == "PASS"
    assert row["semantic_spread_spot"] == "FAIL (r1.2)"
    assert row["all_checks_passed"] is False


def test_append_evaluation_writes_header_once_and_appends(tmp_path):
    row = evaluation_row("UC", _REQ, _SUBS, _validation())
    append_evaluation(tmp_path, row)
    append_evaluation(tmp_path, row)

    with (tmp_path / EVALUATION_FILE_NAME).open() as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 2
    assert tuple(rows[0].keys()) == COLUMNS
    assert rows[1]["soundness_spin"] == "PASS"


# -- GUI: folder on import, save location, logging on validate -------------------------------


def _write_fret(tmp_path):
    import json
    path = tmp_path / "in" / "uc.json"
    path.parent.mkdir()
    path.write_text(json.dumps({
        "requirements": [{"reqid": "r1", "project": "My Use Case", "fulltext": "",
                          "semantics": {"pt": _REQ.pt_formula, "ft": _REQ.ft_formula, "variables": ["p", "a", "b"]}}],
        "variables": [{"variable_name": n, "dataType": "boolean", "idType": "Input"} for n in "pab"],
    }))
    return path


def test_import_creates_the_use_case_folder_and_first_split_is_saved_there(qtbot, monkeypatch, tmp_path):
    source = _write_fret(tmp_path)
    page = ImportSplitPage(ProjectState())
    qtbot.addWidget(page)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **kw: (str(source), ""))
    page._on_import_clicked()

    folder = tmp_path / "data" / "My_Use_Case"
    assert folder.is_dir()
    assert page.state.use_case_dir == str(folder)
    assert "My_Use_Case" in page.data_root_label.text()

    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **kw: ("r1_split", True))
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **kw: None)
    page._save_split(page.state.fret_import.requirement("r1"), _SUBS)

    assert (folder / "r1_split.json").is_file()
    assert page.state.session_export_path == str(folder / "r1_split.json")


def test_changing_the_data_root_moves_the_use_case_folder(qtbot, monkeypatch, tmp_path):
    source = _write_fret(tmp_path)
    page = ImportSplitPage(ProjectState())
    qtbot.addWidget(page)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **kw: (str(source), ""))
    page._on_import_clicked()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **kw: str(tmp_path / "elsewhere"))

    page._on_change_data_root_clicked()

    assert page.state.use_case_dir == str(tmp_path / "elsewhere" / "My_Use_Case")


def test_validate_appends_a_row_for_a_split(qtbot, monkeypatch, tmp_path):
    from ltlsplitter.core.models import FretImport, Variable, VariableType

    children = [FretRequirement(s.id, "", s.pt_formula, s.ft_formula, parent_reqid="r1") for s in _SUBS]
    state = ProjectState(
        fret_import=FretImport("p", [FretRequirement("r1", "", _REQ.pt_formula, _REQ.ft_formula), *children],
                               [Variable(n, VariableType.BOOL) for n in "pab"]),
        selected_requirement_id="r1", use_case_dir=str(tmp_path / "uc"),
    )
    monkeypatch.setattr("ltlsplitter.gui.pages.decomposition_validation.validate_decomposition",
                        lambda *a, **kw: _validation())
    page = DecompositionValidationPage(state)
    qtbot.addWidget(page)

    page._on_validate_clicked()
    qtbot.waitUntil(lambda: page._validation_thread is None, timeout=5000)
    page._on_validate_clicked()
    qtbot.waitUntil(lambda: page._validation_thread is None, timeout=5000)

    with (tmp_path / "uc" / EVALUATION_FILE_NAME).open() as handle:
        rows = list(csv.DictReader(handle))
    assert [r["requirement_id"] for r in rows] == ["r1", "r1"]
    assert rows[0]["sub_requirement_count"] == "2"
    assert "Logged to" in page.log_label.text()


def test_validate_does_not_log_an_unsplit_requirement(qtbot, monkeypatch, tmp_path):
    from ltlsplitter.core.models import FretImport

    state = ProjectState(fret_import=FretImport("p", [FretRequirement("r1", "", "(H a)", "(G a)")]),
                         selected_requirement_id="r1", use_case_dir=str(tmp_path / "uc"))
    monkeypatch.setattr("ltlsplitter.gui.pages.decomposition_validation.validate_decomposition",
                        lambda *a, **kw: _validation())
    page = DecompositionValidationPage(state)
    qtbot.addWidget(page)

    page._on_validate_clicked()
    qtbot.waitUntil(lambda: page._validation_thread is None, timeout=5000)

    assert not (tmp_path / "uc" / EVALUATION_FILE_NAME).exists()
    assert "isn't split" in page.log_label.text()


# -- AST complexity columns ------------------------------------------------------------------


def test_evaluation_row_ast_columns(monkeypatch):
    from ltlsplitter.core import ast_complexity as ac
    from ltlsplitter.core.spot_complexity import SpotComplexityError

    def no_spot(*_args, **_kwargs):
        raise SpotComplexityError("not installed")

    monkeypatch.setattr(ac, "spot_complexity", no_spot)
    row = evaluation_row("UC", _REQ, _SUBS, _validation())
    # original (H (p -> (a & b))): H, ->, &, p, a, b = 6 nodes, depth 1 ; each part: H, ->, 2 atoms = 4
    assert (row["original_ast_size_pt"], row["original_ast_size_ft"]) == (6, 6)
    assert (row["original_temporal_depth_pt"], row["original_temporal_depth_ft"]) == (1, 1)
    assert row["decomp_ast_sizes_pt"] == "4 4"
    assert row["decomp_temporal_depths_ft"] == "1 1"
    assert (row["decomp_total_ast_size_pt"], row["decomp_max_ast_size_ft"], row["decomp_max_temporal_depth_pt"]) == (8, 4, 1)
    assert row["original_spot_size_ft"] == "n/a"
    assert row["decomp_spot_classes_ft"] == "n/a n/a"


def test_evaluation_row_ast_columns_with_spot(monkeypatch):
    from ltlsplitter.core import ast_complexity as ac
    from ltlsplitter.core.spot_complexity import SpotComplexity

    monkeypatch.setattr(ac, "spot_complexity", lambda ft, _v: SpotComplexity(len(ft), "safety"))
    row = evaluation_row("UC", _REQ, _SUBS, _validation())
    assert row["original_spot_class_ft"] == "safety"
    assert row["decomp_spot_sizes_ft"] == f"{len(_SUBS[0].ft_formula)} {len(_SUBS[1].ft_formula)}"


def test_unparseable_part_gives_na():
    subs = [SubFormula("r1.1", "(H (p ->", "(G (p ->"), _SUBS[1]]
    row = evaluation_row("UC", _REQ, subs, _validation())
    assert row["decomp_ast_sizes_pt"] == "n/a 4"
    assert row["decomp_total_ast_size_pt"] == "n/a"


def test_append_evaluation_upgrades_an_old_header(tmp_path):
    path = tmp_path / EVALUATION_FILE_NAME
    path.write_text("timestamp,requirement_id,soundness_spin\n2026-01-01,old,PASS\n")
    append_evaluation(tmp_path, evaluation_row("UC", _REQ, _SUBS, _validation()))
    with path.open() as handle:
        rows = list(csv.DictReader(handle))
    assert tuple(rows[0].keys()) == COLUMNS
    assert (rows[0]["requirement_id"], rows[0]["soundness_spin"], rows[0]["original_ast_size_pt"]) == ("old", "PASS", "")
    assert rows[1]["requirement_id"] == "r1"


def test_timing_columns_record_total_per_tool_and_timeouts():
    from ltlsplitter.core.evaluation_log import _timing_columns
    from ltlsplitter.core.models import DecompositionValidation, ToolCheckResult

    def r(tool, seconds, timed_out=False):
        return ToolCheckResult(tool=tool, passed=not timed_out, seconds=seconds, timed_out=timed_out,
                               status="error" if timed_out else "pass")

    validation = DecompositionValidation(
        equivalence=[r("nuXmv", 120.01, timed_out=True), r("Spot", 0.2), r("SPIN", 1.5)],
        nondegeneracy={
            "r1.1": [r("nuXmv", 2.0), r("Spot", 0.1), r("SPIN", 1.0)],
            "r1.2": [r("nuXmv", 3.0), r("Spot", 0.1), r("SPIN", 120.0, timed_out=True)],
        },
        seconds=248.0,
    )
    row = _timing_columns(validation)

    assert row["evaluation_seconds"] == 248.0
    assert row["soundness_seconds_nuxmv"] == 120.01
    assert row["semantic_spread_seconds_nuxmv"] == 5.0
    assert row["semantic_spread_seconds_spin"] == 121.0
    assert row["timeouts"] == "soundness:nuXmv r1.2:SPIN"


def test_timing_columns_are_na_when_not_timed():
    from ltlsplitter.core.evaluation_log import _timing_columns
    from ltlsplitter.core.models import DecompositionValidation

    row = _timing_columns(DecompositionValidation())
    assert row["evaluation_seconds"] == "n/a"
    assert row["soundness_seconds_spot"] == "n/a"
    assert row["timeouts"] == ""


def test_a_spot_timeout_is_n_a_not_a_crash(monkeypatch):
    import subprocess
    from ltlsplitter.core import spot_complexity as sc
    from ltlsplitter.core.ast_complexity import ast_complexity

    def timeout(*a, **kw):
        raise subprocess.TimeoutExpired(cmd="ltlfilt", timeout=30)

    monkeypatch.setattr(sc.subprocess, "run", timeout)
    monkeypatch.setattr(sc, "_find_binary", lambda *a: "ltlfilt")
    c = ast_complexity("(H a)", "(G a)", [])
    assert c.spot_size_ft is None and c.ast_size_ft == 2


def test_an_old_single_timeout_column_moves_into_the_per_tool_columns(tmp_path):
    from ltlsplitter.core.evaluation_log import append_evaluation

    path = tmp_path / EVALUATION_FILE_NAME
    path.write_text("timestamp,requirement_id,timeout_seconds\n2026-12-04T18:00:00,r1,120\n")
    append_evaluation(tmp_path, {"timestamp": "2026-12-07T10:00:00", "requirement_id": "r2"})
    rows = list(csv.DictReader(path.open()))
    assert rows[0]["timeout_seconds_nuxmv"] == rows[0]["timeout_seconds_spin"] == "120"
    assert rows[1]["requirement_id"] == "r2"

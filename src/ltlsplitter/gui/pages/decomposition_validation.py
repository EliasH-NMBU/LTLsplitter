from __future__ import annotations

import html

from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QLabel, QMessageBox, QPushButton, QVBoxLayout

from pathlib import Path

from ltlsplitter.core.equivalence_check import validate_decomposition
from ltlsplitter.core.evaluation_log import append_evaluation, evaluation_row
from ltlsplitter.core.llm_decompose import MissingAPIKeyError, decompose
from ltlsplitter.core.models import FretRequirement, ToolCheckResult
from ltlsplitter.core.project_state import ProjectState
from ltlsplitter.gui.pages.base import WizardPage
from ltlsplitter.gui.theme import compact, set_status, theme_manager

_SETTINGS_ORG = "LTLsplitter"
_SETTINGS_APP = "LTLsplitter"
_API_KEY_SETTING = "anthropic/api_key"

_DETAILS_SHOWN = 160


def _short(details: str) -> str:
    """First line of a tool's failure details, capped -- the full text (counterexamples, tool
    output) overflowed the page; it still goes to the LLM in full on Retry."""
    first = details.strip().splitlines()[0] if details.strip() else ""
    return first if len(first) <= _DETAILS_SHOWN else first[:_DETAILS_SHOWN] + "…"


class DecompositionValidationPage(WizardPage):
    title = "2. Decomposition Validation"
    description = (
        "nuXmv, Spot and SPIN check that the parts together equal the original, and that no "
        "single part already does."
    )

    def __init__(self, state: ProjectState, parent=None):
        super().__init__(state, parent)
        self._settings = QSettings(_SETTINGS_ORG, _SETTINGS_APP)

        validate_button = compact(QPushButton("Validate Decomposition"))
        validate_button.clicked.connect(self._on_validate_clicked)
        self.content_layout.addWidget(validate_button)

        self.log_label = QLabel()
        self._log_key = None
        self.log_label.setWordWrap(True)
        self.log_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.content_layout.addWidget(self.log_label)

        self.content_layout.addWidget(QLabel("What's being tested:"))
        self.what_is_tested_label = QLabel()
        self.what_is_tested_label.setWordWrap(True)
        self.what_is_tested_label.setStyleSheet("font-family: monospace;")
        self.content_layout.addWidget(self.what_is_tested_label)

        self.content_layout.addWidget(QLabel("Equivalence (conjunction ≡ original):"))
        self.equivalence_label = QLabel()
        self.equivalence_label.setWordWrap(True)
        self.equivalence_label.setTextFormat(Qt.TextFormat.RichText)
        self.content_layout.addWidget(self.equivalence_label)

        self.content_layout.addWidget(QLabel("Non-degeneracy (no sub-formula alone ≡ original):"))
        self.nondegeneracy_label = QLabel()
        self.nondegeneracy_label.setWordWrap(True)
        self.nondegeneracy_label.setTextFormat(Qt.TextFormat.RichText)
        self.content_layout.addWidget(self.nondegeneracy_label)

        retry_row = QVBoxLayout()
        self.retry_button = compact(QPushButton("Retry split with LLM (using this failure as feedback)"))
        self.retry_button.clicked.connect(self._on_retry_clicked)
        retry_row.addWidget(self.retry_button)
        self.content_layout.addLayout(retry_row)

        self.content_layout.addStretch()

    def on_show(self) -> None:
        self._render_what_is_tested()
        self._render(self.state.validation)
        # The "Logged to ..." line belongs to the decomposition it was written for.
        if self.state.decomposition_key() != self._log_key:
            self.log_label.clear()

    def _selected_requirement(self) -> FretRequirement | None:
        if self.state.fret_import and self.state.selected_requirement_id:
            return self.state.fret_import.requirement(self.state.selected_requirement_id)
        return None

    def _render_what_is_tested(self) -> None:
        """Shows the original and each sub-formula once, then the checks below by name
        ("r1.1 & r1.2 ≡ original"), so a PASS/FAIL per tool can be traced to what was tested."""
        req = self._selected_requirement()
        sub_formulas = self.state.active_sub_formulas()
        if req is None or not sub_formulas:
            self.what_is_tested_label.setText("(select a requirement on page 1 first)")
            return

        lines = [f"Original ({req.reqid}):", f"  pt: {req.pt_formula}", f"  ft: {req.ft_formula}"]

        if len(sub_formulas) == 1 and sub_formulas[0].id == req.reqid:
            lines.append("")
            lines.append("Not split -- nothing to decompose, nothing to validate.")
            self.what_is_tested_label.setText("\n".join(lines))
            return

        lines.append("")
        lines.append("Sub-formulas:")
        for sub in sub_formulas:
            lines.append(f"  {sub.id}:  pt: {sub.pt_formula}")
            lines.append(f"  {' ' * len(sub.id)}  ft: {sub.ft_formula}")

        # The checks are written with names standing in for the formulas above -- spelling
        # every formula out again (once per check) overflowed the page on real requirements.
        lines.append("")
        lines.append(f"Soundness:  {' & '.join(s.id for s in sub_formulas)}  ≡  original ?")
        lines.append("Semantic spread (each must be NO):")
        for sub in sub_formulas:
            lines.append(f"  {sub.id}  ≡  original ?")

        self.what_is_tested_label.setText("\n".join(lines))

    @staticmethod
    def _format_results(results: list[ToolCheckResult], full_details: bool = False) -> str:
        """Builds one HTML line per tool, each colored by its *own* PASS/FAIL -- coloring the
        whole block by whether every tool agreed (the previous behavior) hid a passing tool's
        result in red whenever any other tool in the same block disagreed, e.g. nuXmv correctly
        proving a tautology Spot/SPIN can't even attempt (see _check_tautology_spot's "couldn't
        handle" errors) used to render nuXmv's own PASS in the same red as those failures."""
        palette = theme_manager.palette
        lines = []
        for r in results:
            verdict = "PASS" if r.passed else "FAIL"
            color = palette.success if r.passed else palette.danger
            text = f"{html.escape(r.tool)}: {verdict}"
            if r.details and not r.passed:
                details = r.details if full_details else _short(r.details)
                text += f" -- {html.escape(details)}"
            lines.append(f'<span style="color: {color};">{text}</span>')
        return "<br>".join(lines)

    def _render(self, validation) -> None:
        if validation is None:
            self.equivalence_label.setText("(not validated yet)")
            self.nondegeneracy_label.setText("")
            return

        self.equivalence_label.setText(self._format_results(validation.equivalence))

        if validation.nondegeneracy:
            blocks = []
            for sub_id, results in validation.nondegeneracy.items():
                blocks.append(f"{html.escape(sub_id)}:<br>" + self._format_results(results))
            self.nondegeneracy_label.setText("<br><br>".join(blocks))
        else:
            self.nondegeneracy_label.setText("(single formula, not split -- nothing to check)")

    def _on_validate_clicked(self) -> None:
        req = self._selected_requirement()
        sub_formulas = self.state.active_sub_formulas()
        if req is None or not sub_formulas:
            QMessageBox.information(self, "Nothing to validate", "Import a FRET file and select a requirement on page 1 first.")
            return

        self._render_what_is_tested()
        variables = self.state.fret_import.variables
        try:
            validation = validate_decomposition(req.pt_formula, req.ft_formula, sub_formulas, variables)
        except Exception as exc:  # noqa: BLE001 -- surface any model-checker subprocess/timeout failure
            QMessageBox.critical(self, "Validation failed", f"Couldn't validate the decomposition: {exc}")
            return
        self.state.validation = validation
        self._render(validation)
        self._log_key = self.state.decomposition_key()
        self._log_evaluation(req, sub_formulas, validation)

    def _log_evaluation(self, req, sub_formulas, validation) -> None:
        """Appends this validation to the use case's evaluation log. An unsplit requirement
        (validated against itself) isn't a decomposition, so it's not logged."""
        if len(sub_formulas) < 2:
            set_status(self.log_label, "muted")
            self.log_label.setText("Not logged: the requirement isn't split.")
            return
        if not self.state.use_case_dir:
            set_status(self.log_label, "danger")
            self.log_label.setText("Not logged: no use case folder (import a file on page 1).")
            return
        row = evaluation_row(
            use_case=Path(self.state.use_case_dir).name,
            requirement=req,
            sub_formulas=sub_formulas,
            validation=validation,
            declared_names={v.name for v in self.state.fret_import.variables},
            source_file=self.state.fret_import_path,
            variables=self.state.fret_import.variables,
        )
        try:
            path = append_evaluation(self.state.use_case_dir, row)
        except OSError as exc:
            set_status(self.log_label, "danger")
            self.log_label.setText(f"Couldn't write the evaluation log: {exc}")
            return
        set_status(self.log_label, "success")
        took = f" (validation took {validation.seconds:.1f} s)" if validation.seconds is not None else ""
        self.log_label.setText(f"Logged to {path}{took}")

    def _on_retry_clicked(self) -> None:
        req = self._selected_requirement()
        if req is None or self.state.validation is None:
            QMessageBox.information(self, "Nothing to retry", "Validate a decomposition first.")
            return

        feedback = self._format_results(self.state.validation.equivalence, full_details=True)
        for sub_id, results in self.state.validation.nondegeneracy.items():
            feedback += f"\n{sub_id}: " + self._format_results(results, full_details=True)

        count = len(self.state.sub_formulas) or 2
        api_key = self._settings.value(_API_KEY_SETTING, "")
        try:
            sub_formulas = decompose(req.reqid, req.pt_formula, req.ft_formula, count, api_key=api_key, feedback=feedback)
        except MissingAPIKeyError as exc:
            QMessageBox.information(self, "API key needed", str(exc))
            return
        except Exception as exc:  # noqa: BLE001 -- surface any Anthropic API/network failure
            QMessageBox.critical(self, "Retry failed", f"Couldn't re-decompose the formula: {exc}")
            return

        self.state.split_accepted = True
        self.state.sub_formulas = sub_formulas
        self.state.validation = None
        self._render_what_is_tested()
        self._render(None)
        QMessageBox.information(self, "Retried", "New split generated -- go back to page 1 to review it, or click Validate again.")

from __future__ import annotations

import html
import threading
import time

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QMessageBox, QPushButton, QSpinBox, QVBoxLayout

from pathlib import Path

from ltlsplitter.core.equivalence_check import ValidationCancelled, default_workers, validate_decomposition
from ltlsplitter.core.evaluation_log import append_evaluation, evaluation_row
from ltlsplitter.core.llm_decompose import MissingAPIKeyError, decompose
from ltlsplitter.core.models import FretRequirement, ToolCheckResult
from ltlsplitter.core.project_state import ProjectState
from ltlsplitter.gui.counterexample_dialog import CounterexampleDialog
from ltlsplitter.gui.pages.base import WizardPage
from ltlsplitter.gui.theme import compact, set_status, theme_manager
from ltlsplitter.gui.worker import run_in_background

_SETTINGS_ORG = "LTLsplitter"
_SETTINGS_APP = "LTLsplitter"
_API_KEY_SETTING = "anthropic/api_key"
_TIMEOUT_SETTING = "validation/timeout_seconds"  # the single limit of earlier versions
_TOOL_TIMEOUT_SETTING = "validation/timeout_seconds_{tool}"
_DEFAULT_TIMEOUT = 120
_PARALLEL_SETTING = "validation/parallel"
_TOOLS = ("nuXmv", "Spot", "SPIN")


def _minutes(seconds: float) -> str:
    return f"{seconds / 60:.0f} min" if seconds >= 120 else f"{seconds:.0f} s"

_DETAILS_SHOWN = 160


def _clear(layout) -> None:
    while layout.count():
        widget = layout.takeAt(0).widget()
        if widget is not None:
            widget.deleteLater()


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

        run_row = QHBoxLayout()
        self.validate_button = compact(QPushButton("Validate Decomposition"))
        self.validate_button.clicked.connect(self._on_validate_clicked)
        run_row.addWidget(self.validate_button)
        self.stop_button = compact(QPushButton("Stop"))
        self.stop_button.clicked.connect(self._on_stop_clicked)
        self.stop_button.setVisible(False)
        run_row.addWidget(self.stop_button)
        run_row.addStretch()
        self.content_layout.addLayout(run_row)

        # One limit per model checker. A "check" is one tool on one formula: the soundness
        # formula, or one part's semantic-spread formula -- so 1 + n checks per tool for n parts.
        timeout_row = QHBoxLayout()
        timeout_row.addWidget(QLabel("Timeout per check:"))
        try:
            shared = int(self._settings.value(_TIMEOUT_SETTING, _DEFAULT_TIMEOUT))
        except (TypeError, ValueError):
            shared = _DEFAULT_TIMEOUT
        self.timeout_spins: dict[str, QSpinBox] = {}
        for tool in _TOOLS:
            spin = QSpinBox()
            spin.setRange(1, 3600)
            spin.setSuffix(" s")
            spin.setToolTip(
                f"The most time {tool} may spend on one check (one formula), counting every "
                "process it starts. When it runs out, the tool is killed and that check is "
                "reported as ERROR (timed out). Saved for next time."
            )
            try:
                value = int(self._settings.value(_TOOL_TIMEOUT_SETTING.format(tool=tool.lower()), shared))
            except (TypeError, ValueError):
                value = shared
            spin.setValue(value)
            spin.valueChanged.connect(lambda v, t=tool: self._on_timeout_changed(t, v))
            timeout_row.addSpacing(8)
            timeout_row.addWidget(QLabel(f"{tool}"))
            timeout_row.addWidget(spin)
            self.timeout_spins[tool] = spin
        timeout_row.addStretch()
        self.content_layout.addLayout(timeout_row)

        self.parallel_check = QCheckBox(f"Run checks in parallel (up to {default_workers()} at once, one per CPU thread)")
        self.parallel_check.setToolTip(
            "Runs every tool's soundness and semantic-spread checks side by side instead of one "
            "after another. Each check keeps its full timeout. Faster, but the checks share the "
            "CPU, so their logged times aren't directly comparable with one-at-a-time runs; the "
            "evaluation log records which mode was used (parallel_checks). Saved for next time."
        )
        self.parallel_check.setChecked(str(self._settings.value(_PARALLEL_SETTING, "true")).lower() == "true")
        self.parallel_check.toggled.connect(self._on_parallel_toggled)
        self.content_layout.addWidget(self.parallel_check)
        self.worst_case_label = QLabel()
        self.worst_case_label.setWordWrap(True)
        set_status(self.worst_case_label, "muted")
        self.content_layout.addWidget(self.worst_case_label)

        self.progress_label = QLabel()
        self.content_layout.addWidget(self.progress_label)
        self._validation_thread = None
        self._cancel: threading.Event | None = None
        self._started_at = 0.0
        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.setInterval(500)
        self._elapsed_timer.timeout.connect(self._update_progress)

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
        self.equivalence_cx_row = QHBoxLayout()  # "Show SPIN counterexample", when there is one
        self.content_layout.addLayout(self.equivalence_cx_row)

        self.content_layout.addWidget(QLabel("Non-degeneracy (no sub-formula alone ≡ original):"))
        self.nondegeneracy_label = QLabel()
        self.nondegeneracy_label.setWordWrap(True)
        self.nondegeneracy_label.setTextFormat(Qt.TextFormat.RichText)
        self.content_layout.addWidget(self.nondegeneracy_label)
        self.spread_cx_row = QHBoxLayout()  # one button per part a tool found a counterexample for
        self.content_layout.addLayout(self.spread_cx_row)
        self.counterexample_dialog: CounterexampleDialog | None = None

        retry_row = QVBoxLayout()
        self.retry_button = compact(QPushButton("Retry split with LLM (using this failure as feedback)"))
        self.retry_button.clicked.connect(self._on_retry_clicked)
        retry_row.addWidget(self.retry_button)
        self.content_layout.addLayout(retry_row)
        self.retry_button.setVisible(False)  # only offered after a check fails

        self.content_layout.addStretch()

    def _on_timeout_changed(self, tool: str, value: int) -> None:
        self._settings.setValue(_TOOL_TIMEOUT_SETTING.format(tool=tool.lower()), value)
        self._update_worst_case()

    def _on_parallel_toggled(self, checked: bool) -> None:
        self._settings.setValue(_PARALLEL_SETTING, "true" if checked else "false")
        self._update_worst_case()

    def _workers(self) -> int:
        return default_workers() if self.parallel_check.isChecked() else 1

    def _timeouts(self) -> dict[str, int]:
        return {tool: spin.value() for tool, spin in self.timeout_spins.items()}

    def _update_worst_case(self) -> None:
        """Spells out how the limits add up for the selected split: each tool runs 1 + n
        checks (soundness + one spread check per part), each capped at that tool's limit, and
        the tools run one after another -- reached only if every check runs out of time."""
        subs = self.state.active_sub_formulas()
        if len(subs) < 2:
            self.worst_case_label.clear()
            return
        checks = 1 + len(subs)
        per_tool = {tool: checks * limit for tool, limit in self._timeouts().items()}
        parts = ", ".join(f"{tool} {checks} × {self.timeout_spins[tool].value()} s = {_minutes(t)}"
                          for tool, t in per_tool.items())
        total = sum(per_tool.values())
        workers = self._workers()
        if workers > 1:
            limits = [limit for limit in self._timeouts().values() for _ in range(checks)]
            # Greedy scheduling bound: everything else shared over the workers, plus the longest.
            bound = max(limits) if len(limits) <= workers else (total - max(limits)) / workers + max(limits)
            whole = (f"Run in parallel, so the whole validation takes at most {_minutes(min(bound, total))}, "
                     "only if every check times out.")
        else:
            whole = f"Whole validation at most {_minutes(total)}, only if every check times out."
        self.worst_case_label.setText(
            f"This split has {checks} checks per tool (soundness + {len(subs)} parts). "
            f"Most time each tool can take: {parts}. {whole}"
        )

    def _update_progress(self) -> None:
        elapsed = time.monotonic() - self._started_at
        self.progress_label.setText(f"Validating… {elapsed:.0f} s (Stop to cancel)")

    def on_show(self) -> None:
        self._update_worst_case()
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
        lines.append(f"Soundness (must hold):  {' & '.join(s.id for s in sub_formulas)}  ≡  original")
        lines.append("Semantic spread (each must NOT hold):")
        for sub in sub_formulas:
            lines.append(f"  {sub.id}  ≡  original")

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
            # A tool that couldn't run or decide (missing, crashed, timed out) is an ERROR, not
            # a FAIL -- it says nothing about the split itself.
            verdict = "PASS" if r.passed else ("ERROR" if r.status == "error" else "FAIL")
            color = palette.success if r.passed else (palette.text_muted if verdict == "ERROR" else palette.danger)
            text = f"{html.escape(r.tool)}: {verdict}"
            if r.details and not r.passed:
                details = r.details if full_details else _short(r.details)
                text += f" -- {html.escape(details)}"
            lines.append(f'<span style="color: {color};">{text}</span>')
        return "<br>".join(lines)

    def _render(self, validation) -> None:
        self.retry_button.setVisible(validation is not None and not validation.all_passed)
        self._render_counterexample_buttons(validation)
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

    def _render_counterexample_buttons(self, validation) -> None:
        """A button for each run a tool found on which the checked formulas disagree: under
        soundness when the split failed, under semantic spread for each part that differs from
        the original (which those checks require)."""
        _clear(self.equivalence_cx_row)
        _clear(self.spread_cx_row)
        if validation is None:
            return
        for result in validation.equivalence:
            if result.counterexample is not None:
                button = compact(QPushButton(f"Show {result.tool} counterexample"))
                button.setToolTip(f"The run {result.tool} found on which the original and the parts together disagree.")
                button.clicked.connect(lambda _=False, r=result: self._show_counterexample(None, r))
                self.equivalence_cx_row.addWidget(button)
        spread = [(sub_id, r) for sub_id, results in validation.nondegeneracy.items()
                  for r in results if r.counterexample is not None]
        if spread:
            self.spread_cx_row.addWidget(QLabel("Counterexamples:"))
        for sub_id, result in spread:
            button = compact(QPushButton(f"{sub_id} ({result.tool})"))
            button.setToolTip(f"The run {result.tool} found on which {sub_id} alone and the original disagree.")
            button.clicked.connect(lambda _=False, s=sub_id, r=result: self._show_counterexample(s, r))
            self.spread_cx_row.addWidget(button)
        for row in (self.equivalence_cx_row, self.spread_cx_row):
            if row.count():
                row.addStretch()

    def _show_counterexample(self, sub_id: str | None, result: ToolCheckResult) -> None:
        """`sub_id` None is the soundness check, otherwise that part's semantic-spread check."""
        tool = result.tool
        if sub_id is None:
            parts = " & ".join(s.id for s in self.state.active_sub_formulas()) or "the parts"
            right = f"Parts together ({parts})"
            explanation = (
                f"{tool} found a run on which the original and the parts together disagree, so the "
                "split doesn't mean the same as the original."
            )
        else:
            right = sub_id
            explanation = (
                f"{tool} found a run on which {sub_id} alone and the original disagree, so {sub_id} "
                "alone isn't equivalent to the original, as the semantic-spread check requires."
            )
        self.counterexample_dialog = CounterexampleDialog(
            result.counterexample, tool, explanation, "Original", right, parent=self,
        )
        self.counterexample_dialog.show()

    def _on_validate_clicked(self) -> None:
        req = self._selected_requirement()
        sub_formulas = self.state.active_sub_formulas()
        if req is None or not sub_formulas:
            QMessageBox.information(self, "Nothing to validate", "Import a FRET file and select a requirement on page 1 first.")
            return

        if self._validation_thread is not None:
            return  # one validation at a time
        self._render_what_is_tested()
        variables = list(self.state.fret_import.variables)
        timeout = self._timeouts()
        workers = self._workers()
        key = self.state.decomposition_key()
        self._cancel = cancel = threading.Event()
        self._started_at = time.monotonic()
        self.stop_button.setVisible(True)
        self.stop_button.setEnabled(True)
        self.retry_button.setVisible(False)
        self._update_progress()
        self._elapsed_timer.start()
        # Off the GUI thread: a long check used to freeze the window ("not responding").
        context = self._log_context()
        strength = self.state.split_strengths.get(req.reqid)

        def _validate_and_build_row():
            validation = validate_decomposition(
                req.pt_formula, req.ft_formula, sub_formulas, variables,
                timeout_seconds=timeout, cancel=cancel, workers=workers,
            )
            # Built here too, off the GUI thread: the row's complexity columns call Spot, which
            # can take its full timeout per formula on large bounded formulas.
            row = None
            if context is not None and len(sub_formulas) >= 2:
                row = evaluation_row(
                    requirement=req, sub_formulas=sub_formulas, validation=validation,
                    variables=variables, split_strength=strength, **context,
                )
            return validation, row

        self._validation_thread = run_in_background(
            self,
            _validate_and_build_row,
            lambda result, exc: self._on_validation_done(
                req, sub_formulas, key, *(result if result is not None else (None, None)), exc),
            busy_widgets=(self.validate_button, *self.timeout_spins.values(), self.parallel_check),
        )

    def _on_stop_clicked(self) -> None:
        if self._cancel is not None:
            self._cancel.set()
            self.stop_button.setEnabled(False)
            self.progress_label.setText("Stopping…")

    def _log_context(self) -> dict | None:
        if not self.state.use_case_dir or not self.state.fret_import:
            return None
        return {
            "use_case": Path(self.state.use_case_dir).name,
            "declared_names": {v.name for v in self.state.fret_import.variables},
            "source_file": self.state.fret_import_path,
        }

    def _on_validation_done(self, req, sub_formulas, key, validation, row, exc) -> None:
        self._validation_thread = None
        self._cancel = None
        self._elapsed_timer.stop()
        self.stop_button.setVisible(False)
        if isinstance(exc, ValidationCancelled):
            self.progress_label.setText("Validation stopped -- nothing was logged.")
            self._render(self.state.validation)
            return
        if exc is not None:  # surface any model-checker subprocess failure
            self.progress_label.clear()
            QMessageBox.critical(self, "Validation failed", f"Couldn't validate the decomposition: {exc}")
            return
        took = validation.seconds if validation.seconds is not None else time.monotonic() - self._started_at
        self.progress_label.setText(f"Finished in {took:.1f} s.")
        # Stored under the decomposition it was run for, even if the selection changed meanwhile.
        if key is not None:
            self.state.validations[key] = validation
        if self.state.decomposition_key() == key:
            self._render(validation)
        self._log_key = key
        self._log_evaluation(sub_formulas, validation, row)

    def _log_evaluation(self, sub_formulas, validation, row) -> None:
        """Appends this validation to the use case's evaluation log. An unsplit requirement
        (validated against itself) isn't a decomposition, so it's not logged."""
        if len(sub_formulas) < 2:
            set_status(self.log_label, "muted")
            self.log_label.setText("Not logged: the requirement isn't split.")
            return
        if not self.state.use_case_dir or row is None:
            set_status(self.log_label, "danger")
            self.log_label.setText("Not logged: no use case folder (import a file on page 1).")
            return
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
            sub_formulas = decompose(
                req.reqid, req.pt_formula, req.ft_formula, count, api_key=api_key, feedback=feedback,
                strength=self.state.split_strength,
            )
        except MissingAPIKeyError as exc:
            QMessageBox.information(self, "API key needed", str(exc))
            return
        except Exception as exc:  # noqa: BLE001 -- surface any Anthropic API/network failure
            QMessageBox.critical(self, "Retry failed", f"Couldn't re-decompose the formula: {exc}")
            return

        self.state.split_accepted = True
        self.state.sub_formulas = sub_formulas
        self.state.split_strengths[req.reqid] = self.state.split_strength
        self.state.validation = None
        self._render_what_is_tested()
        self._render(None)
        QMessageBox.information(self, "Retried", "New split generated -- go back to page 1 to review it, or click Validate again.")

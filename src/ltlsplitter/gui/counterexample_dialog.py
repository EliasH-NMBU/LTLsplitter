"""Shows a model checker's counterexample (models.Counterexample) as a table: one row per
variable, one column per step, with the steps that repeat forever shaded."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from ltlsplitter.core.models import Counterexample
from ltlsplitter.gui.theme import compact, set_status, theme_manager

_FORMULA_STYLE = "font-family: monospace;"


def _holds(value: bool) -> str:
    return "holds" if value else "is violated"


def verdict_text(cx: Counterexample, left_label: str, right_label: str) -> tuple[str, str]:
    """(text, status) saying which side holds on the run, as LTLsplitter evaluated it."""
    if cx.confirmed:
        return f"On this run, {left_label} {_holds(cx.left_holds)}, but {right_label} {_holds(cx.right_holds)}.", "success"
    if cx.left_holds is not None and cx.right_holds is not None:
        return (
            "LTLsplitter evaluates both formulas the same on this run, so the trace may have been "
            "read wrongly. Compare it with the tool's own output below.", "danger",
        )
    return "LTLsplitter couldn't evaluate the formulas on this run itself. The tool's verdict still stands.", "muted"


def loop_text(cx: Counterexample) -> str:
    last = len(cx.steps) - 1
    if not cx.steps:
        return "Couldn't read the run from the tool's output. The output is shown below."
    if cx.loop_start is None:
        return f"The trace ends at step {last}: whatever happens after it, the two formulas disagree."
    if cx.loop_start == last:
        return f"Step {last} (shaded) then repeats forever."
    return f"Steps {cx.loop_start}–{last} (shaded) then repeat forever."


class CounterexampleDialog(QDialog):
    def __init__(
        self,
        counterexample: Counterexample,
        tool: str,
        explanation: str,
        left_label: str,
        right_label: str,
        parent=None,
    ):
        super().__init__(parent)
        cx = counterexample
        self.setWindowTitle(f"{tool} counterexample")
        layout = QVBoxLayout(self)

        intro = QLabel(explanation)
        intro.setWordWrap(True)
        layout.addWidget(intro)

        text, status = verdict_text(cx, left_label, right_label)
        self.verdict_label = QLabel(text)
        self.verdict_label.setWordWrap(True)
        set_status(self.verdict_label, status)
        if cx.steps:
            layout.addWidget(self.verdict_label)

        self.loop_label = QLabel(loop_text(cx))
        self.loop_label.setWordWrap(True)
        layout.addWidget(self.loop_label)

        self.table = QTableWidget(len(cx.variables), len(cx.steps))
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setVerticalHeaderLabels(cx.variables)
        self.table.setHorizontalHeaderLabels([str(i) for i in range(len(cx.steps))])
        self._fill_table(cx)
        self.table.setVisible(bool(cx.steps))
        layout.addWidget(self.table)

        formulas = QLabel(f"{left_label}:  {cx.left}\n{right_label}:  {cx.right}")
        formulas.setWordWrap(True)
        formulas.setStyleSheet(_FORMULA_STYLE)
        formulas.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(formulas)

        note = QLabel(
            f"{tool} checks the future-time (ft) formulas. Internal variables are replaced by their "
            "definitions, so only the free variables are shown. A typed variable only takes the "
            "values the formulas compare it with, plus one value above the largest."
        )
        note.setWordWrap(True)
        set_status(note, "muted")
        layout.addWidget(note)

        self.raw_text = QPlainTextEdit(cx.raw)
        self.raw_text.setReadOnly(True)
        self.raw_text.setStyleSheet(_FORMULA_STYLE)
        self.raw_text.setVisible(not cx.steps)
        self.raw_button = compact(QPushButton(f"Hide {tool} output" if not cx.steps else f"Show {tool} output"))
        self.raw_button.clicked.connect(lambda: self._toggle_raw(tool))
        layout.addWidget(self.raw_text, 1)
        layout.addStretch()  # takes any spare height while the output is hidden

        bottom = QHBoxLayout()
        bottom.addWidget(self.raw_button)
        bottom.addStretch()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        bottom.addWidget(buttons)
        layout.addLayout(bottom)
        self.resize(820, self._fitting_height(820))

    def _fill_table(self, cx: Counterexample) -> None:
        palette = theme_manager.palette
        loop = QBrush(QColor(palette.accent_soft))
        for col, step in enumerate(cx.steps):
            for row, name in enumerate(cx.variables):
                value = step.get(name)
                if isinstance(value, bool):
                    item = QTableWidgetItem("true" if value else "false")
                    item.setForeground(QBrush(QColor(palette.success if value else palette.text_muted)))
                else:
                    item = QTableWidgetItem("" if value is None else str(value))
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if cx.loop_start is not None and col >= cx.loop_start:
                    item.setBackground(loop)
                self.table.setItem(row, col, item)
        self.table.resizeColumnsToContents()
        # As tall as its rows (plus a scroll bar for a long run), not stretched over the dialog.
        frame = 2 * self.table.frameWidth()
        scroll_bar = self.table.horizontalScrollBar().sizeHint().height()
        self.table.setFixedHeight(
            self.table.horizontalHeader().sizeHint().height() + self.table.verticalHeader().length() + frame + scroll_bar
        )

    def _toggle_raw(self, tool: str) -> None:
        visible = self.raw_text.isHidden()
        self.raw_text.setVisible(visible)
        self.raw_button.setText(f"Hide {tool} output" if visible else f"Show {tool} output")
        fitting = self._fitting_height(self.width())
        self.resize(self.width(), max(self.height(), fitting + 200) if visible else fitting)

    def _fitting_height(self, width: int) -> int:
        """The height the content needs at `width` (word-wrapped labels get taller as the
        dialog gets narrower, which sizeHint alone doesn't account for)."""
        layout = self.layout()
        return layout.totalHeightForWidth(width) if layout.hasHeightForWidth() else self.sizeHint().height()

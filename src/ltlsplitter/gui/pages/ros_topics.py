from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHeaderView, QLabel, QTreeWidget, QTreeWidgetItem

from ltlsplitter.core.models import Variable, VariableRole
from ltlsplitter.core.project_state import ProjectState
from ltlsplitter.gui.pages.base import WizardPage

_TOPIC_COLUMN = 2


class RosTopicsPage(WizardPage):
    title = "4. ROS 2 Topics"
    description = (
        "Set the ROS 2 topic each variable is read from. The monitors exported on the next page "
        "subscribe to these topics. Defaults to /<variable name>."
    )

    def __init__(self, state: ProjectState, parent=None):
        super().__init__(state, parent)
        self._built_for: frozenset[str] | None = None

        self.content_layout.addWidget(QLabel("ROS topic per variable (double-click a topic to edit):"))
        self.topics_tree = QTreeWidget()
        self.topics_tree.setHeaderLabels(["Variable", "Type", "Topic"])
        self.topics_tree.setRootIsDecorated(False)
        self.topics_tree.setMinimumHeight(320)
        header = self.topics_tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.topics_tree.itemChanged.connect(self._on_topic_item_changed)
        self.content_layout.addWidget(self.topics_tree, 1)

        self.empty_label = QLabel("(no file imported -- import a FRET file on page 1 first)")
        self.content_layout.addWidget(self.empty_label)

    def on_show(self) -> None:
        variables = self._exportable_variables()
        self.empty_label.setVisible(self.state.fret_import is None)
        names = frozenset(v.name for v in variables)
        if names != self._built_for:
            self._rebuild_topics_tree(variables)
            self._built_for = names

    def _exportable_variables(self) -> list[Variable]:
        """Internal variables are derived from their `assignment` expression (see ogma.py's
        `_build_variable_db`), never read from a topic, so they get no row."""
        if not self.state.fret_import:
            return []
        return [v for v in self.state.fret_import.variables if v.role != VariableRole.INTERNAL]

    def _rebuild_topics_tree(self, variables: list[Variable]) -> None:
        """Only rebuilt when the variable set changes (a new import, or a split that adds or
        removes variables), so revisiting the page keeps the topics the user typed in."""
        self.topics_tree.blockSignals(True)
        self.topics_tree.clear()
        for var in variables:
            if not var.topic:
                var.topic = f"/{var.name}"  # seed the editable default in place
            item = QTreeWidgetItem([var.name, var.type.value, var.topic])
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsEditable)
            item.setData(0, Qt.ItemDataRole.UserRole, var)
            self.topics_tree.addTopLevelItem(item)
        self.topics_tree.blockSignals(False)

    def _on_topic_item_changed(self, item: QTreeWidgetItem, column: int) -> None:
        var = item.data(0, Qt.ItemDataRole.UserRole)
        if var is None:
            return
        self.topics_tree.blockSignals(True)
        if column == _TOPIC_COLUMN:
            var.topic = item.text(_TOPIC_COLUMN).strip() or f"/{var.name}"
            item.setText(_TOPIC_COLUMN, var.topic)
        else:  # name and type are shown here, edited in page 1's Variable Table
            item.setText(0, var.name)
            item.setText(1, var.type.value)
        self.topics_tree.blockSignals(False)

from ltlsplitter.core.models import FretImport, FretRequirement, Variable, VariableRole, VariableType
from ltlsplitter.core.project_state import ProjectState
from ltlsplitter.gui.pages.ros_topics import RosTopicsPage


def _state(variables=None) -> ProjectState:
    variables = variables or [
        Variable(name="request", type=VariableType.BOOL, role=VariableRole.INPUT),
        Variable(name="grant", type=VariableType.INT, role=VariableRole.OUTPUT),
    ]
    fret_import = FretImport(
        project="demo",
        requirements=[FretRequirement(reqid="r1", fulltext="...", pt_formula="(H a)", ft_formula="(G a)")],
        variables=variables,
    )
    return ProjectState(fret_import=fret_import, fret_import_path="/f.json")


def _page(qtbot, state) -> RosTopicsPage:
    page = RosTopicsPage(state)
    qtbot.addWidget(page)
    page.on_show()
    return page


def _rows(page: RosTopicsPage) -> dict[str, tuple[str, str]]:
    tree = page.topics_tree
    return {
        tree.topLevelItem(i).text(0): (tree.topLevelItem(i).text(1), tree.topLevelItem(i).text(2))
        for i in range(tree.topLevelItemCount())
    }


def test_on_show_seeds_default_topics_for_input_and_output_variables(qtbot):
    page = _page(qtbot, _state())

    assert _rows(page) == {"request": ("bool", "/request"), "grant": ("int", "/grant")}


def test_internal_variables_are_excluded(qtbot):
    page = _page(qtbot, _state([
        Variable(name="a", type=VariableType.BOOL, role=VariableRole.INPUT),
        Variable(name="b", type=VariableType.BOOL, role=VariableRole.INTERNAL),
    ]))

    assert list(_rows(page)) == ["a"]


def test_editing_a_topic_cell_updates_the_underlying_variable(qtbot):
    state = _state()
    page = _page(qtbot, state)

    page.topics_tree.topLevelItem(0).setText(2, "/sensors/request")

    assert state.fret_import.variables[0].topic == "/sensors/request"


def test_clearing_a_topic_cell_falls_back_to_the_default(qtbot):
    state = _state()
    page = _page(qtbot, state)
    item = page.topics_tree.topLevelItem(0)

    item.setText(2, "   ")

    assert state.fret_import.variables[0].topic == "/request"
    assert item.text(2) == "/request"


def test_the_name_and_type_columns_are_not_edited_here(qtbot):
    state = _state()
    page = _page(qtbot, state)
    item = page.topics_tree.topLevelItem(0)

    item.setText(0, "renamed")

    assert item.text(0) == "request"
    assert state.fret_import.variables[0].name == "request"


def test_revisiting_the_page_preserves_a_topic_override(qtbot):
    state = _state()
    page = _page(qtbot, state)
    page.topics_tree.topLevelItem(0).setText(2, "/custom/topic")

    page.on_show()

    assert _rows(page)["request"][1] == "/custom/topic"


def test_without_an_import_the_page_says_so(qtbot):
    page = RosTopicsPage(ProjectState())
    qtbot.addWidget(page)
    page.on_show()

    assert page.topics_tree.topLevelItemCount() == 0
    assert not page.empty_label.isHidden()

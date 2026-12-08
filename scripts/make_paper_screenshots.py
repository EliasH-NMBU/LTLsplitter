"""Drives the real app offscreen through stages 1-5 on the sRobot example and grabs each page
into docs/screenshots/paper/. Uses the saved API key (real LLM calls); its imports, saved split
and evaluation log go to a temp folder (no QSettings changes, no rows in data/). Shown paths are
replaced with /home/user/... . Run: .venv/bin/python scripts/make_paper_screenshots.py"""
import os
import shutil
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tempfile

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "docs" / "screenshots" / "paper"
WORK = Path(tempfile.mkdtemp(prefix="ltlsplitter_shots_"))
SHOWN_ROOT = "/home/user/LTLsplitter/data"  # what the screenshots show instead of real paths
WIDTH = int(os.environ.get("SHOT_WIDTH", "1000"))

from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox, QWidget as QW  # noqa: E402

from ltlsplitter.gui import theme  # noqa: E402
from ltlsplitter.gui.main_window import MainWindow  # noqa: E402
from ltlsplitter.gui.pages import import_split  # noqa: E402

OUT.mkdir(exist_ok=True)
src = WORK / "fret_projects" / "sRobotFRETfile.json"
src.parent.mkdir()
shutil.copy(REPO / "tests/fixtures/UVAgricultureRobot/sRobotFRETfile.json", src)

# Never touch the user's settings or data folder.
import_split.ImportSplitPage.data_root = lambda self: WORK / "data"
QFileDialog.getOpenFileName = staticmethod(lambda *a, **k: (str(src), ""))
QFileDialog.getExistingDirectory = staticmethod(lambda *a, **k: str(WORK / "monitors"))
_names = iter(["sRobot_split", "Group 1", "Group 2", "Group 3"])
QInputDialog.getText = staticmethod(lambda *a, **k: (next(_names), True))
for name in ("information", "warning", "critical"):
    setattr(QMessageBox, name, staticmethod(lambda *a, **k: print("DIALOG:", a[1:3]) or QMessageBox.StandardButton.Ok))
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)

app = QApplication(sys.argv)
theme.theme_manager.mode = "light"  # not persisted
theme.apply_theme(app)
win = MainWindow()
win.show()
win.theme_button.hide()  # not part of the page shown in the paper


def wait(cond, timeout=300, what=""):
    end = time.time() + timeout
    while not cond():
        app.processEvents()
        time.sleep(0.02)
        if time.time() > end:
            raise TimeoutError(what)
    for _ in range(20):
        app.processEvents()


def shot(name, _height=None):
    """The page's scrollable content only (no top bar / Back / Next), as tall as it needs."""
    from PySide6.QtCore import QRect
    from PySide6.QtWidgets import QScrollArea
    page = win.stack.currentWidget()
    content = page.findChild(QScrollArea).widget()
    win.resize(WIDTH, 400)  # shorter than the content: it lays out at its minimum height, no gaps
    wait(lambda: True)
    content.resize(content.width(), content.minimumSizeHint().height())
    wait(lambda: True)
    bottom = max(w.geometry().bottom() for w in content.findChildren(QW)
                 if w.parent() is content and w.isVisible())
    content.grab(QRect(0, 0, content.width(), bottom + 18)).save(str(OUT / name))
    print("saved", name, content.width(), bottom + 18)


def fit_tree(tree):
    """Height that shows every expanded row and no empty space below them."""
    wait(lambda: True)
    last = None
    it = tree.topLevelItem(tree.topLevelItemCount() - 1)
    while it is not None:
        last = it
        it = it.child(it.childCount() - 1) if it.isExpanded() and it.childCount() else None
    tree.scrollToTop()
    rect = tree.visualItemRect(last)
    tree.setFixedHeight(rect.bottom() + tree.header().height() + 2 * tree.frameWidth() + 6)


def fit_list(lst, lines_per_item=2):
    """Each sub-formula wraps onto two lines at this width; Qt reports unwrapped row rects."""
    per_item = lst.fontMetrics().lineSpacing() * lines_per_item + lst.spacing() * 2 + 8
    lst.setFixedHeight(per_item * lst.count() + 2 * lst.frameWidth() + 10)


def hide_paths(page):
    for label in page.findChildren(import_split.QLabel):
        t = label.text()
        if str(WORK) in t:
            label.setText(t.replace(str(WORK / "data"), SHOWN_ROOT).replace(str(src.parent), "/home/user/fret_projects"))


# -- Stage 1 ------------------------------------------------------------------------------
p1 = win.stack.widget(0)
p1._on_import_clicked()
tree = p1.requirement_tree


def find(reqid):
    for i in range(tree.topLevelItemCount()):
        it = tree.topLevelItem(i)
        if it.text(0) == reqid:
            return it


tree.setCurrentItem(find("operationalstate_1"))
tree.resizeColumnToContents(0)
wait(lambda: True)
p1._on_suggest_clicked()
wait(lambda: p1.accept_button.isVisible(), what="suggestion")
win.resize(WIDTH, 1200)
fit_list(p1.sub_formula_list, lines_per_item=3)
from PySide6.QtWidgets import QVBoxLayout
for lay in p1.findChildren(QVBoxLayout):
    if lay.indexOf(p1.requirement_tree) >= 0:
        p1.requirement_tree.setMinimumHeight(0)
        p1.requirement_tree.setMaximumHeight(16777215)
        fit_tree(p1.requirement_tree)
        lay.addStretch(1)
hide_paths(p1)
shot("stage1_suggestion.png", int(os.environ.get("H1", "700")))
p1._on_accept_clicked()
wait(lambda: p1.sub_formula_list.count() >= 2, what="decomposition")
wait(lambda: True)
win.resize(WIDTH, 1200)
fit_list(p1.sub_formula_list)
from PySide6.QtWidgets import QVBoxLayout
fit_tree(p1.requirement_tree)  # more rows now: the split's parts
hide_paths(p1)
shot("stage1_split.png", int(os.environ.get("H1", "700")))

# -- Stage 2 ------------------------------------------------------------------------------
win.go_next()
p2 = win.stack.widget(1)
p2._on_validate_clicked()
wait(lambda: p2._validation_thread is None, timeout=900, what="validation")
hide_paths(p2)
shot("stage2_validation.png", int(os.environ.get("H2", "700")))

# -- Stage 3 ------------------------------------------------------------------------------
win.go_next()
p3 = win.stack.widget(2)
p3._on_check_clicked()
wait(lambda: p3.findChild(import_split.QPushButton) is None or all(
    b.isEnabled() for b in p3.findChildren(import_split.QPushButton)), timeout=900, what="realizability")
time.sleep(1)
wait(lambda: True)
hide_paths(p3)
shot("stage3_realizability.png", int(os.environ.get("H3", "520")))

# -- Stage 4: ROS 2 topics -------------------------------------------------------------------
win.go_next()
p4 = win.stack.widget(3)
wait(lambda: True)
fit_tree(p4.topics_tree)
shot("stage4_topics.png")

# -- Stage 5: export ----------------------------------------------------------------------
win.go_next()
p5 = win.stack.widget(4)
wait(lambda: True)
p5._on_add_group_clicked()  # Group 1
p5._on_add_group_clicked()  # Group 2
pool = p5._variable_columns[0].list_widget
g1, g2 = p5._variable_columns[1].list_widget, p5._variable_columns[2].list_widget
GROUP1 = {"state", "slowdown", "halt", "alert", "turnoffUVC"}
for i in reversed(range(pool.count())):
    name = pool.item(i).text()
    target = g1 if name in GROUP1 else g2
    target.addItem(pool.takeItem(i))
p5._on_auto_sort_clicked()
wait(lambda: True)
p5.requirement_tree.topLevelItem(0).setExpanded(False)  # Unassigned Requirements
fit_tree(p5.requirement_tree)
hide_paths(p5)
shot("stage5_export.png", int(os.environ.get("H5", "700")))
print("done")

"""Regression tests for UI/UX audit 001 items handled in the main window."""
import re
from dataclasses import replace
from pathlib import Path

import pytest
from PyQt6.QtCore import QPoint, Qt, QThread, pyqtSignal
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import QApplication, QGroupBox, QLabel, QPushButton

import main_gui
from ai_config_panel import AIConfiguration, APIKeyWidget
from ai_workflow import AnalysisResult
from main_gui import WinSayverMainWindow

ROOT = Path(__file__).resolve().parents[1]
EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿⌀-⏿️]")


class IdleWorker(QThread):
    analysis_completed = pyqtSignal(object)
    analysis_error = pyqtSignal(str)
    progress_updated = pyqtSignal(int)
    step_completed = pyqtSignal(str, bool, str)
    token_usage_updated = pyqtSignal(int, int, int)

    def __init__(self, request):
        super().__init__()
        self.request = request

    def run(self):
        pass

    def stop(self):
        pass


@pytest.fixture
def window(qtbot, monkeypatch):
    monkeypatch.setattr(WinSayverMainWindow, "_initialize_components", lambda self: None)
    monkeypatch.setattr(APIKeyWidget, "_perform_save", lambda self: None)
    monkeypatch.setattr("ai_workflow.AIAnalysisWorker", IdleWorker)
    win = WinSayverMainWindow()
    qtbot.addWidget(win)
    config = AIConfiguration(api_key="offline_mock_credential", enable_search_grounding=False)
    monkeypatch.setattr(win.ai_config_panel, "get_configuration", lambda: replace(config))
    yield win
    worker = getattr(win, "analysis_worker", None)
    if worker is not None:
        worker.wait(3000)


def _menu_actions(win):
    actions = []
    for menu_action in win.menuBar().actions():
        actions.extend(menu_action.menu().actions())
    return actions


def _sample_result():
    return AnalysisResult(success=True, confidence_score=.82, problem_summary="Audio driver stopped",
        solutions=[{"title": "Restart audio", "risk_level": "low"}], risk_assessment="Low",
        metadata={"sources": [{"title": "Microsoft", "uri": "https://support.microsoft.com/"}]})


# 5 ---------------------------------------------------------------------------
class FakeDataManager:
    def __init__(self, specs, stale):
        self.specs, self.stale = specs, stale

    def load_latest_system_specs(self):
        return self.specs

    def needs_update(self, threshold_days=7):
        return self.specs is None or self.stale


def test_first_launch_says_nothing_collected_not_outdated(window):
    window.system_data_manager = FakeDataManager(None, stale=True)
    window._load_existing_system_specs()
    message = window.statusBar().currentMessage()
    assert message == main_gui.NO_SYSTEM_INFO_MESSAGE
    assert "outdated" not in message.lower()


def test_stale_saved_info_says_how_old(window):
    specs = {"os_information": {"system": "Windows"}, "_metadata": {"last_updated": "2026-01-02T10:00:00"}}
    window.system_data_manager = FakeDataManager(specs, stale=True)
    window._load_existing_system_specs()
    message = window.statusBar().currentMessage()
    assert "2026-01-02" in message and "days old" in message and "Collect system info" in message
    assert window.system_specs == {}


def test_recent_saved_info_is_loaded(window):
    specs = {"os_information": {"system": "Windows"}, "_metadata": {"last_updated": "2026-12-09T10:00:00"}}
    window.system_data_manager = FakeDataManager(specs, stale=False)
    window._load_existing_system_specs()
    assert window.system_specs is specs
    assert "2026-12-09" in window.statusBar().currentMessage()


# 6 ---------------------------------------------------------------------------
def test_collect_action_has_one_name(window):
    assert window.collect_specs_btn.text() == "Collect system info"
    assert window.collect_action.text() == "&Collect system info"
    placeholder = window.responsive_system_info.placeholder_instruction_label.text()
    assert "Collect system info" in placeholder
    texts = [w.text() for w in window.findChildren(QLabel) + window.findChildren(QPushButton)]
    texts += [a.text() for a in _menu_actions(window)]
    assert not [t for t in texts if "system specs" in t.lower()]


# 7 ---------------------------------------------------------------------------
def test_results_empty_state_guides_and_is_replaced_by_results(window):
    assert window.results_stack.currentWidget() is window.results_empty_state
    guidance = window.results_empty_steps.text() + window.results_empty_outcome.text()
    for phrase in ("Collect system info", "describe the problem", "screenshot", "Start analysis",
                   "likely cause", "risk level", "sources"):
        assert phrase in guidance
    window.system_specs = {"os_information": {}}
    window._on_analysis_completed(_sample_result())
    assert window.results_stack.currentWidget() is window.results_text
    window.results_text.clear()
    assert window.results_stack.currentWidget() is window.results_empty_state


# 8 ---------------------------------------------------------------------------
def _progress_fully_visible(win):
    scroll = win.setup_scroll
    group = win.progress_group
    top = group.mapTo(scroll.viewport(), QPoint(0, 0)).y()
    bottom = top + group.height()
    return 0 <= top and bottom <= scroll.viewport().height()


@pytest.mark.parametrize("size", [(1200, 800), (1000, 700)])
def test_progress_visible_without_scrolling(window, qtbot, size):
    window.resize(*size)
    window.show()
    qtbot.waitExposed(window)
    window.tab_widget.setCurrentIndex(0)
    qtbot.wait(20)
    assert not window.image_drop_area.gallery_scroll.isVisible()
    assert _progress_fully_visible(window)


def test_gallery_grows_with_images_and_start_scrolls_progress_into_view(window, qtbot, tmp_path):
    from PIL import Image
    image = tmp_path / "shot.png"
    Image.new("RGB", (640, 480), (30, 80, 150)).save(image)
    window.resize(1000, 700)
    window.show()
    qtbot.waitExposed(window)
    window.image_drop_area.add_images([str(image)])
    qtbot.wait(20)
    assert window.image_drop_area.gallery_scroll.isVisible()
    window.setup_scroll.verticalScrollBar().setValue(0)
    window.system_specs = {"os_information": {"system": "Windows"}}
    window.error_description.setPlainText("Sound stopped")
    window.start_analysis()
    qtbot.wait(20)
    assert _progress_fully_visible(window)


# 9 ---------------------------------------------------------------------------
def test_status_bar_confidence_is_model_reported(window):
    window.system_specs = {"os_information": {}}
    window._on_analysis_completed(_sample_result())
    assert window.statusBar().currentMessage() == "Analysis complete · model-reported confidence 82%"
    assert "Model-reported confidence: 82%" in window.results_text.toPlainText()


# 10 --------------------------------------------------------------------------
def test_main_window_strings_have_no_emoji(window):
    texts = [g.title() for g in window.findChildren(QGroupBox)]
    texts += [window.theme_combo.itemText(i) for i in range(window.theme_combo.count())]
    texts += [window.collect_specs_btn.text(), window.analyze_btn.text(), window.cancel_btn.text()]
    texts += [a.text() for a in _menu_actions(window)]
    texts += [label.text() for label in window.responsive_system_info.findChildren(QLabel)]
    texts += [label.text() for label in window.results_empty_state.findChildren(QLabel)]
    window._on_step_completed("Upload", True, "")
    texts.append(window.progress_label.text())
    assert not [t for t in texts if EMOJI.search(t)]


def test_owned_widgets_and_cards_have_no_emoji(qtbot):
    from progress_tracker import ProgressTrackingSystem
    from system_info_formatter import SystemInfoFormatter
    tracker = ProgressTrackingSystem()
    qtbot.addWidget(tracker)
    texts = [w.text() for w in tracker.findChildren(QLabel) + tracker.findChildren(QPushButton)]
    formatter = SystemInfoFormatter()
    cards = formatter.format_system_data({})
    cards += formatter.format_system_data({"os_information": {"system": "Windows", "release": "11"},
        "hardware_specs": {"cpu": {"name": "CPU"}, "memory": {"total": 8 * 1024 ** 3}}})
    texts += [card["title"] for card in cards]
    assert texts and not [t for t in texts if EMOJI.search(t)]


# 11 --------------------------------------------------------------------------
def test_application_icon_assets_and_window_icon(window):
    from PIL import Image
    png, ico = ROOT / "assets" / "icon.png", ROOT / "assets" / "icon.ico"
    assert Image.open(png).size == (256, 256)
    sizes = Image.open(ico).info["sizes"]
    assert {(16, 16), (32, 32), (48, 48), (256, 256)} <= set(sizes)
    assert not window.windowIcon().isNull()
    spec = (ROOT / "WinSayver.spec").read_text(encoding="utf-8")
    assert "assets/icon.ico" in spec and "icon='assets/icon.ico'" in spec


def test_icon_is_found_inside_pyinstaller_bundle(monkeypatch, tmp_path):
    (tmp_path / "assets").mkdir()
    monkeypatch.setattr(main_gui.sys, "_MEIPASS", str(tmp_path), raising=False)
    assert main_gui._asset_candidates("icon.ico")[0] == tmp_path / "assets" / "icon.ico"


# 12 --------------------------------------------------------------------------
def test_shortcuts_do_not_clash_with_save_or_select_all(window):
    bound = {s.toString() for a in window.findChildren(QAction) for s in a.shortcuts()}
    assert "Ctrl+S" not in bound and "Ctrl+A" not in bound
    assert window.collect_action.shortcut().toString() == "F5"
    analyze = {s.toString() for s in window.analyze_action.shortcuts()}
    assert {"Ctrl+Return", "Ctrl+Enter"} <= analyze
    assert "F5" in window.collect_specs_btn.toolTip()
    assert "Ctrl+Enter" in window.analyze_btn.toolTip()


def test_ctrl_a_in_description_selects_text_and_does_not_analyze(window, qtbot, monkeypatch):
    calls = []
    monkeypatch.setattr(window, "start_analysis", lambda: calls.append(1))
    window.show()
    qtbot.waitExposed(window)
    window.activateWindow()
    window.error_description.setPlainText("Sound stopped")
    window.error_description.setFocus()
    qtbot.keyClick(window.error_description, Qt.Key.Key_A, Qt.KeyboardModifier.ControlModifier)
    assert window.error_description.textCursor().selectedText() == "Sound stopped"
    assert calls == []


# 13 --------------------------------------------------------------------------
def test_about_has_developer_links(window):
    html = window._about_html()
    assert "https://github.com/zSayf" in html
    assert "https://www.linkedin.com/in/seif-elsayed" in html
    box = window._create_about_box()
    assert box.textFormat() == Qt.TextFormat.RichText
    assert any(label.openExternalLinks() for label in box.findChildren(QLabel) if "GitHub" in label.text())
    box.deleteLater()


# 14 --------------------------------------------------------------------------
def test_specific_title_and_subtitle(window):
    assert window.windowTitle() == "Win Sayver"
    labels = [label.text() for label in window.findChildren(QLabel)]
    assert "Find the cause of a Windows problem from your system info and a screenshot" in labels
    assert not [t for t in labels if "AI-Powered" in t]


def test_ctrl_enter_starts_analysis_from_description(window, qtbot, monkeypatch):
    calls = []
    window.analyze_action.triggered.disconnect()
    window.analyze_action.triggered.connect(lambda: calls.append(1))
    window.show()
    qtbot.waitExposed(window)
    window.activateWindow()
    qtbot.waitUntil(lambda: QApplication.activeWindow() is window, timeout=2000)
    window.error_description.setPlainText("Sound stopped")
    window.error_description.setFocus()
    qtbot.keyClick(window.error_description, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    assert calls == [1]
    assert window.error_description.toPlainText() == "Sound stopped"

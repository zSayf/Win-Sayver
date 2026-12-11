from dataclasses import replace
from threading import Event

import pytest
from PyQt6.QtCore import QThread, pyqtSignal

from ai_config_panel import AIConfiguration, APIKeyWidget
from ai_workflow import AnalysisResult
from main_gui import WinSayverMainWindow


class ControlledWorker(QThread):
    analysis_completed = pyqtSignal(object)
    analysis_error = pyqtSignal(str)
    progress_updated = pyqtSignal(int)
    step_completed = pyqtSignal(str, bool, str)
    token_usage_updated = pyqtSignal(int, int, int)
    step_started = pyqtSignal(str, str)
    thinking_step = pyqtSignal(str, str, float)

    def __init__(self, request):
        super().__init__()
        self.request = request
        self.cancelled = Event()

    def run(self):
        self.cancelled.wait(2)

    def stop(self):
        self.cancelled.set()


@pytest.fixture
def window(qtbot, monkeypatch):
    monkeypatch.setattr(WinSayverMainWindow, "_initialize_components", lambda self: None)
    monkeypatch.setattr(APIKeyWidget, "_perform_save", lambda self: None)
    monkeypatch.setattr("ai_workflow.AIAnalysisWorker", ControlledWorker)
    win = WinSayverMainWindow()
    qtbot.addWidget(win)
    config = AIConfiguration(api_key="offline_mock_credential", enable_search_grounding=False)
    monkeypatch.setattr(win.ai_config_panel, "get_configuration", lambda: replace(config))
    win.system_specs = {"os_information": {"system": "Windows"}, "hardware_specs": {}}
    win.error_description.setPlainText("مشكلة في الصوت 🔊")
    yield win
    worker = getattr(win, "analysis_worker", None)
    if worker is not None and worker.isRunning():
        worker.stop()
        assert worker.wait(3000)


def test_editing_input_does_not_allow_second_analysis(window, qtbot):
    window.start_analysis()
    first = window.analysis_worker
    window.error_description.setPlainText("Edited while running")
    assert not window.analyze_btn.isEnabled()
    window.start_analysis()
    assert window.analysis_worker is first


def test_cancel_keeps_worker_owned_until_finished(window, qtbot):
    window.start_analysis()
    worker = window.analysis_worker
    window.cancel_analysis()
    assert worker.cancelled.is_set()
    qtbot.waitUntil(lambda: not window._analysis_running, timeout=3000)
    assert window.analyze_btn.isEnabled()


def test_close_requests_cooperative_stop(window, qtbot):
    window.start_analysis()
    worker = window.analysis_worker
    window.close()
    assert worker.cancelled.is_set()
    qtbot.waitUntil(lambda: not worker.isRunning(), timeout=3000)


def test_failed_result_has_failure_status(window):
    window._on_analysis_completed(AnalysisResult(success=False, error_message="Invalid diagnostic response"))
    assert "failed" in window.progress_label.text().lower()
    assert "Invalid diagnostic response" in window.results_text.toPlainText()


def test_preferences_roundtrip_preserves_search_and_saved_model(qtbot, monkeypatch):
    from ai_config_panel import AIConfigurationPanel
    monkeypatch.setattr(APIKeyWidget, "_perform_save", lambda self: None)
    first = AIConfigurationPanel()
    qtbot.addWidget(first)
    config = AIConfiguration(model="gemini-2.5-flash", enable_search_grounding=False,
                             timeout_seconds=37, max_retries=0,
                             url_context=["https://support.microsoft.com/windows"])
    first.set_configuration(config)
    first._save_configuration()
    second = AIConfigurationPanel()
    qtbot.addWidget(second)
    restored = second.get_configuration()
    assert restored.model == config.model
    assert restored.enable_search_grounding is False
    assert restored.timeout_seconds == 37
    assert restored.max_retries == 0
    assert restored.url_context == config.url_context


def test_standalone_workflow_tracks_content_and_cancel_state(qtbot, monkeypatch):
    from ai_workflow import AIWorkflowIntegration
    monkeypatch.setattr(APIKeyWidget, "_perform_save", lambda self: None)
    monkeypatch.setattr("ai_workflow.AIAnalysisWorker", ControlledWorker)
    view = AIWorkflowIntegration()
    qtbot.addWidget(view)
    monkeypatch.setattr(view.ai_config_panel, "get_configuration", lambda: AIConfiguration(api_key="offline_credential"))
    view.set_system_specs({"os_information": {"system": "Windows"}})
    view.rich_text_editor.text_edit.setPlainText("A reproducible error")
    assert view.analyze_btn.isEnabled()
    view._start_analysis()
    worker = view.analysis_worker
    view._start_analysis()
    assert view.analysis_worker is worker
    view._stop_analysis()
    assert worker.cancelled.is_set()
    qtbot.waitUntil(lambda: not worker.isRunning(), timeout=3000)


def test_key_dialog_reject_waits_for_validation(qtbot):
    from api_key_dialog import APIKeyDialog
    view = APIKeyDialog()
    qtbot.addWidget(view)
    worker = ControlledWorker(None)
    view.validation_worker = worker
    worker.start()
    view.reject()
    assert worker.cancelled.is_set()
    qtbot.waitUntil(lambda: not worker.isRunning(), timeout=3000)


def test_compact_setup_is_scrollable(window):
    from PyQt6.QtWidgets import QScrollArea
    assert isinstance(window.tab_widget.widget(0), QScrollArea)


def test_result_sources_usage_and_unicode_are_visible(window):
    result = AnalysisResult(success=True, confidence_score=.82, problem_summary="اختبار الصوت",
        solutions=[{"title": "Check audio", "description": "Open [Sound](ms-settings:sound)"}],
        risk_assessment="Save work first", metadata={"sources": [{"title": "Microsoft", "uri": "https://support.microsoft.com/"}],
            "token_usage": {"total_tokens_used": 246}, "model_used": "offline-fixture"})
    window._on_analysis_completed(result)
    text = window.results_text.toPlainText()
    assert "اختبار الصوت" in text
    assert "Microsoft" in text and "246" in text and "offline-fixture" in text

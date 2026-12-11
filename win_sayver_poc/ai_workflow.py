#!/usr/bin/env python3
"""
AI Analysis Workflow Integration for Win Sayver GUI
==================================================

Complete AI analysis workflow that integrates rich text editor,
system specs viewer, AI configuration, and progress tracking
for comprehensive Windows troubleshooting analysis.
"""

import copy
import json
import threading
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ai_client import AIClient, AIClientError, APIKeyError
from ai_config_panel import AIConfiguration, AIConfigurationPanel
from image_widgets import MultiImageDropArea
from progress_tracker import ProgressTrackingSystem, ThinkingStep
from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QFont, QPixmap
from PyQt6.QtWidgets import (
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)
from rich_text_editor import RichTextEditor
from specs_collector import SystemSpecsCollector
from utils import PerformanceTimer


@dataclass
class AnalysisRequest:
    """Data class for analysis request."""

    images: List[str] = field(default_factory=list)
    error_description: str = ""
    system_specs: Optional[Dict[str, Any]] = None
    ai_config: Optional[AIConfiguration] = None
    timestamp: Optional[datetime] = None

    def __post_init__(self):
        if self.timestamp is None:
            self.timestamp = datetime.now()


@dataclass
class AnalysisResult:
    """Data class for analysis result."""

    success: bool
    confidence_score: float = 0.0
    problem_summary: str = ""
    solutions: List[Dict[str, Any]] = field(default_factory=list)
    risk_assessment: str = ""
    thinking_process: List[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)
    error_message: str = ""


class AIAnalysisWorker(QThread):
    """Background worker for AI analysis processing."""

    # Signals
    analysis_started = pyqtSignal()
    step_started = pyqtSignal(str, str)  # step name, details
    step_completed = pyqtSignal(str, bool, str)  # step name, success, details
    thinking_step = pyqtSignal(str, str, float)  # content, type, confidence
    progress_updated = pyqtSignal(int)  # percentage
    token_usage_updated = pyqtSignal(int, int, int)  # total, thinking, requests
    analysis_completed = pyqtSignal(object)  # AnalysisResult
    analysis_error = pyqtSignal(str)  # error message

    def __init__(self, request: AnalysisRequest):
        super().__init__()
        self.request = copy.deepcopy(request)
        self.cancel_event = threading.Event()
        self.ai_client = None
        self.should_stop = False
        self.logger = logging.getLogger(__name__)

    def run(self) -> None:
        """Validate locally, then perform one generation per image OR one text generation."""
        try:
            self.analysis_started.emit()
            self.step_started.emit("Validate Inputs", "Checking description, screenshots and settings...")
            self._validate_inputs()
            if self.should_stop:
                return
            self.step_completed.emit("Validate Inputs", True, "Inputs ready")
            self.progress_updated.emit(15)
            self.step_started.emit("Initialize AI Client", "Preparing the selected model...")
            self._initialize_ai_client()
            self.step_completed.emit("Initialize AI Client", True, "AI client ready")
            self.progress_updated.emit(25)
            if self.should_stop:
                return
            if self.request.images:
                self.step_started.emit("AI Analysis", f"Analyzing {len(self.request.images)} screenshots...")
                images, text_result = self._process_images(), {}
            else:
                self.step_started.emit("AI Analysis", "Analyzing your description and device data...")
                images, text_result = [], self._perform_text_analysis()
            if self.should_stop:
                return
            self.progress_updated.emit(85)
            result = self._synthesize_results(images, text_result)
            self.progress_updated.emit(100)
            self.step_completed.emit("AI Analysis", result.success,
                                     "Analysis complete" if result.success else result.error_message)
            self.analysis_completed.emit(result)
        except Exception as error:
            if not self.should_stop:
                message = f"Analysis failed: {error}"
                self.analysis_error.emit(message)
                self.step_completed.emit("Analysis", False, message)
        finally:
            if self.ai_client:
                stats = self.ai_client.get_usage_stats()
                self.token_usage_updated.emit(stats.get("total_tokens_used", 0),
                                              stats.get("thinking_tokens_used", 0),
                                              stats.get("request_count", 0))
                try:
                    self.ai_client.close()
                except Exception:
                    self.logger.warning("AI connection cleanup could not finish")

    def _initialize_ai_client(self) -> None:
        config = self.request.ai_config
        if config is None:
            raise AIClientError("AI configuration is required")
        self.ai_client = AIClient(
            api_key=config.api_key, model_name=config.model, thinking_budget=config.thinking_budget,
            enable_streaming=config.enable_streaming, enable_search_grounding=config.enable_search_grounding,
            timeout_seconds=config.timeout_seconds, max_retries=config.max_retries,
            url_context=config.url_context, enable_chain_of_thought=config.enable_chain_of_thought,
            performance_mode=config.performance_mode, cancel_event=self.cancel_event,
        )

    def _validate_inputs(self, *args) -> None:
        """Validate analysis inputs."""
        if not self.request.ai_config or not self.request.ai_config.api_key.strip():
            raise ValueError("API key is required")

        if not self.request.error_description.strip() and not self.request.images:
            raise ValueError("Either error description or images are required")

        if not self.request.system_specs:
            raise ValueError("System specifications are required")

    def _process_images(self) -> List[Dict[str, Any]]:
        """Send every screenshot of the problem in one request.

        One request per screenshot multiplied quota use and gave the model
        only part of the evidence each time.
        """
        images = list(self.request.images)
        label = ", ".join(Path(path).name for path in images)
        if self.should_stop or not images:
            return []
        try:
            self.thinking_step.emit(
                f"Analyzing {len(images)} screenshot{'s' if len(images) != 1 else ''} in one request: {label}", "analysis", 0.0)
            with PerformanceTimer("Image analysis") as timer:
                if not self.ai_client:
                    raise RuntimeError("AI client not initialized")
                if not self.request.system_specs:
                    raise ValueError("System specs are required")
                result = self.ai_client.analyze_screenshots(
                    images,
                    system_specs=self.request.system_specs,
                    error_type="system_diagnostic",
                    additional_context=self.request.error_description,
                )
            if self.ai_client:
                stats = self.ai_client.get_usage_stats()
                self.token_usage_updated.emit(
                    stats.get("total_tokens_used", 0),
                    stats.get("thinking_tokens_used", 0),
                    stats.get("request_count", 0),
                )
            if not result.get("success", False):
                return [{"image_path": label, "error": result.get("error", "Analysis failed"), "duration": timer.duration}]
            analysis_data = result.get("analysis", {})
            thinking_process = analysis_data.get("thinking_process", [])
            if isinstance(thinking_process, str):
                thinking_process = [thinking_process]
            for insight in thinking_process if isinstance(thinking_process, list) else []:
                if isinstance(insight, str) and insight.strip():
                    self.thinking_step.emit(insight.strip(), "hypothesis", analysis_data.get("confidence_score", 0.0))
            return [{"image_path": label, "analysis": analysis_data, "duration": timer.duration}]
        except Exception as e:
            return [{"image_path": label, "error": str(e), "duration": None}]

    def _perform_text_analysis(self) -> Dict[str, Any]:
        """Perform text-based analysis using error description and system specs."""
        try:
            self.thinking_step.emit("Analyzing error description and system specifications", "analysis", 0.0)

            with PerformanceTimer("Text analysis") as timer:
                if not self.ai_client:
                    raise RuntimeError("AI client not initialized")
                if not self.request.system_specs:
                    raise ValueError("System specs are required")

                result = self.ai_client.analyze_text_only(
                    error_description=self.request.error_description,
                    system_specs=self.request.system_specs,
                    error_type="system_diagnostic",
                )

            # Update token usage
            if self.ai_client:
                stats = self.ai_client.get_usage_stats()
                self.token_usage_updated.emit(
                    stats.get("total_tokens_used", 0),
                    stats.get("thinking_tokens_used", 0),
                    stats.get("request_count", 0),
                )

            if result.get("success", False):
                analysis_data = result.get("analysis", {})

                # Add thinking steps from analysis
                thinking_process = analysis_data.get("thinking_process", [])
                if isinstance(thinking_process, list):
                    for insight in thinking_process:
                        if isinstance(insight, str) and insight.strip():
                            self.thinking_step.emit(insight.strip(), "conclusion", analysis_data.get("confidence_score", 0.0))
                elif isinstance(thinking_process, str) and thinking_process.strip():
                    self.thinking_step.emit(thinking_process.strip(), "conclusion", analysis_data.get("confidence_score", 0.0))

                return {"success": True, "analysis": analysis_data, "duration": timer.duration}
            else:
                return {
                    "success": False,
                    "error": result.get("error", "Text analysis failed"),
                    "duration": timer.duration,
                }

        except Exception as e:
            return {"success": False, "error": str(e), "duration": None}

    def _synthesize_results(self, image_results: List[Dict[str, Any]], text_result: Dict[str, Any]) -> AnalysisResult:
        """Retain all successful evidence and report any failed screenshots honestly."""
        analyses = [copy.deepcopy(item["analysis"]) for item in image_results if "analysis" in item]
        if text_result.get("success"):
            analyses.append(copy.deepcopy(text_result["analysis"]))
        errors = [item.get("error", "Screenshot analysis failed") for item in image_results if "analysis" not in item]
        if text_result and not text_result.get("success"):
            errors.append(text_result.get("error", "Description analysis failed"))
        if not analyses:
            return AnalysisResult(success=False, error_message="; ".join(errors) or "No valid diagnostic results returned")
        primary = analyses[0]
        solutions, evidence, prevention, escalation, sources, citations = [], [], [], [], [], []
        seen_titles = set()
        for analysis_index, analysis in enumerate(analyses):
            for solution in analysis.get("solutions", []):
                title = solution.get("title", "").strip().casefold()
                if title not in seen_titles:
                    seen_titles.add(title)
                    solutions.append(solution)
            for source_list, target in ((analysis.get("thinking_process", []), evidence),
                                        (analysis.get("prevention_tips", []), prevention)):
                for item in source_list:
                    if item not in target:
                        target.append(item)
            help_text = analysis.get("when_to_seek_help", "")
            if help_text and help_text not in escalation:
                escalation.append(help_text)
            grounding = analysis.get("grounding_metadata", {})
            index_map = {}
            for source in grounding.get("sources", []):
                if isinstance(source, dict):
                    source = dict(source)
                    old_index = source.get("index", len(index_map))
                    index_map[old_index] = len(sources)
                    source["index"] = len(sources)
                    source["analysis_index"] = analysis_index
                sources.append(source)
            for citation in grounding.get("citations", []):
                if isinstance(citation, dict):
                    citation = dict(citation)
                    citation["source_indices"] = [index_map[i] for i in citation.get("source_indices", []) if i in index_map]
                    citation["analysis_index"] = analysis_index
                citations.append(citation)
        stats = self.ai_client.get_usage_stats() if self.ai_client else {}
        grounding = dict(primary.get("grounding_metadata", {}))
        grounding.update(sources=sources, citations=citations)
        models = list(dict.fromkeys(item.get("analysis_metadata", {}).get("model_used", "unknown") for item in analyses))
        return AnalysisResult(
            success=True, confidence_score=primary.get("confidence_score", 0.0),
            problem_summary=primary.get("problem_summary", ""), solutions=solutions,
            risk_assessment="; ".join(dict.fromkeys(item.get("risk_assessment", "") for item in analyses)),
            thinking_process=evidence,
            metadata={
                "total_analyses": len(analyses), "image_analyses": sum("analysis" in item for item in image_results),
                "text_analysis": bool(text_result.get("success")), "primary_source": "image" if image_results else "text",
                "processing_time": datetime.now().isoformat(), "model_used": models[0], "models_used": models,
                "thinking_budget": self.request.ai_config.thinking_budget if self.request.ai_config else "unknown",
                "grounding_metadata": grounding, "sources": sources, "citations": citations,
                "prevention_tips": prevention, "when_to_seek_help": "; ".join(escalation),
                "token_usage": stats, "partial_result": bool(errors), "analysis_errors": errors,
                "notes": list(dict.fromkeys(item.get("analysis_metadata", {}).get("search_note") for item in analyses
                                            if item.get("analysis_metadata", {}).get("search_note"))),
                "analyses": analyses,
            },
        )

    def stop(self) -> None:
        """Request cancellation; allow the HTTP timeout to bound an in-flight call."""
        self.should_stop = True
        self.cancel_event.set()
        self.requestInterruption()
        if self.ai_client:
            self.ai_client.cancel()


class AIWorkflowIntegration(QWidget):
    """Main AI workflow integration widget."""

    analysis_completed = pyqtSignal(object)  # AnalysisResult
    analysis_error = pyqtSignal(str)  # error message

    def __init__(self, parent=None):
        super().__init__(parent)

        self.analysis_worker = None
        self.current_request = None
        self.system_specs = {}

        self._setup_ui()
        self._setup_connections()

    def _setup_ui(self) -> None:
        """Setup the workflow integration UI."""
        layout = QVBoxLayout(self)

        # Header
        header_label = QLabel("AI Analysis Workflow")
        header_font = QFont()
        header_font.setPointSize(16)
        header_font.setBold(True)
        header_label.setFont(header_font)
        layout.addWidget(header_label)

        # Main content tabs
        self.tab_widget = QTabWidget()

        # Input tab
        input_tab = self._create_input_tab()
        self.tab_widget.addTab(input_tab, "Input")

        # Configuration tab
        config_tab = self._create_config_tab()
        self.tab_widget.addTab(config_tab, "Config")

        # Progress tab
        progress_tab = self._create_progress_tab()
        self.tab_widget.addTab(progress_tab, "Progress")

        layout.addWidget(self.tab_widget)

        # Control buttons
        button_layout = QHBoxLayout()

        self.collect_specs_btn = QPushButton("Collect system info")
        self.collect_specs_btn.clicked.connect(self._collect_system_specs)
        button_layout.addWidget(self.collect_specs_btn)

        button_layout.addStretch()

        self.analyze_btn = QPushButton("Start analysis")
        self.analyze_btn.setMinimumHeight(35)
        self.analyze_btn.setStyleSheet(
            """
            QPushButton {
                background-color: #2196F3;
                color: white;
                border: none;
                border-radius: 4px;
                font-weight: bold;
                font-size: 14px;
            }
            QPushButton:hover {
                background-color: #1976D2;
            }
            QPushButton:disabled {
                background-color: #cccccc;
                color: #666666;
            }
        """
        )
        self.analyze_btn.clicked.connect(self._start_analysis)
        self.analyze_btn.setEnabled(False)
        button_layout.addWidget(self.analyze_btn)

        self.stop_btn = QPushButton("Stop Analysis")
        self.stop_btn.clicked.connect(self._stop_analysis)
        self.stop_btn.setEnabled(False)
        self.stop_btn.setVisible(False)
        button_layout.addWidget(self.stop_btn)

        layout.addLayout(button_layout)

        # Status bar
        status_frame = QFrame()
        status_frame.setFrameStyle(QFrame.Shape.StyledPanel)
        status_layout = QHBoxLayout(status_frame)

        self.status_label = QLabel("Ready - Configure settings and collect system info to begin")
        status_layout.addWidget(self.status_label)

        layout.addWidget(status_frame)

    def _create_input_tab(self) -> QWidget:
        """Create input configuration tab."""
        tab = QWidget()
        layout = QVBoxLayout(tab)

        # Images section
        images_group = QGroupBox("Error Screenshots")
        images_layout = QVBoxLayout(images_group)

        self.image_drop_area = MultiImageDropArea()
        self.image_drop_area.images_added.connect(self._on_images_changed)
        self.image_drop_area.images_removed.connect(self._on_images_changed)
        images_layout.addWidget(self.image_drop_area)

        layout.addWidget(images_group)

        # Error description section
        description_group = QGroupBox("Error Description")
        description_layout = QVBoxLayout(description_group)

        self.rich_text_editor = RichTextEditor()
        self.rich_text_editor.text_changed.connect(self._validate_inputs)
        description_layout.addWidget(self.rich_text_editor)

        layout.addWidget(description_group)

        return tab

    def _create_config_tab(self) -> QWidget:
        """Create AI configuration tab."""
        tab = QWidget()
        layout = QVBoxLayout(tab)

        self.ai_config_panel = AIConfigurationPanel()
        self.ai_config_panel.configuration_changed.connect(self._on_config_changed)
        layout.addWidget(self.ai_config_panel)

        return tab

    def _create_progress_tab(self) -> QWidget:
        """Create progress tracking tab."""
        tab = QWidget()
        layout = QVBoxLayout(tab)

        self.progress_tracker = ProgressTrackingSystem()
        layout.addWidget(self.progress_tracker)

        return tab

    def _setup_connections(self) -> None:
        self.image_drop_area.selection_changed.connect(self._validate_inputs)
        self.ai_config_panel.configuration_changed.connect(self._validate_inputs)
        self.rich_text_editor.text_changed.connect(self._validate_inputs)


    def _collect_system_specs(self) -> None:
        if self.analysis_worker and self.analysis_worker.isRunning():
            return
        if getattr(self, "_specs_worker", None) and self._specs_worker.isRunning():
            return
        from main_gui import SystemSpecsWorker
        self.collect_specs_btn.setEnabled(False)
        self.status_label.setText("Collecting system information…")
        self._specs_worker = SystemSpecsWorker(SystemSpecsCollector())
        self._specs_worker.specs_collected.connect(self.set_system_specs)
        self._specs_worker.collection_failed.connect(lambda error: self.status_label.setText("Collection failed. Try again."))
        self._specs_worker.finished.connect(lambda: self.collect_specs_btn.setEnabled(True))
        self._specs_worker.start()


    def _run_specs_collection(self) -> None:
        """Run specs collection."""
        try:
            collector = SystemSpecsCollector()

            with PerformanceTimer("System specs collection") as timer:
                self.system_specs = collector.collect_all_specs()

            self.status_label.setText(f"System info collected ({timer.duration:.1f}s)")
            self._validate_inputs()

        except Exception as e:
            self.status_label.setText(f"Failed to collect system info: {e}")
            QMessageBox.critical(self, "Collection Error", f"Failed to collect system info:\n\n{e}")
        finally:
            self.collect_specs_btn.setEnabled(True)

    def _on_images_changed(self, images: List[str]) -> None:
        """Handle image selection changes."""
        self._validate_inputs()

    def _on_config_changed(self, config) -> None:
        """Handle AI configuration changes."""
        self._validate_inputs()

    def _validate_inputs(self, *args) -> None:
        """Validate all inputs and update analysis button state."""
        try:
            if self.analysis_worker and self.analysis_worker.isRunning():
                self.analyze_btn.setEnabled(False)
                return
            # Get current inputs
            images = self.image_drop_area.get_selected_images()
            error_text = self.rich_text_editor.get_plain_text().strip()
            config = self.ai_config_panel.get_configuration()

            # Check requirements
            has_content = len(images) > 0 or len(error_text) > 0
            has_specs = bool(self.system_specs)
            has_api_key = bool(config.api_key)

            # Enable analysis if all requirements met
            can_analyze = has_content and has_specs and has_api_key
            self.analyze_btn.setEnabled(can_analyze)

            # Update status
            if can_analyze:
                self.status_label.setText(
                    f"Ready for analysis - {len(images)} images, {len(error_text)} chars, system info collected"
                )
            else:
                missing = []
                if not has_content:
                    missing.append("images or error description")
                if not has_specs:
                    missing.append("system info")
                if not has_api_key:
                    missing.append("API key")

                self.status_label.setText(f"Missing: {', '.join(missing)}")

        except Exception as e:
            self.status_label.setText(f"Validation error: {e}")

    def _start_analysis(self) -> None:
        """Start AI analysis workflow."""
        if self.analysis_worker and self.analysis_worker.isRunning():
            return
        try:
            # Create analysis request
            request = AnalysisRequest(
                images=self.image_drop_area.get_selected_images(),
                error_description=self.rich_text_editor.get_plain_text().strip(),
                system_specs=self.system_specs,
                ai_config=self.ai_config_panel.get_configuration(),
            )

            self.current_request = request

            # Setup UI for analysis
            self.analyze_btn.setEnabled(False)
            self.stop_btn.setEnabled(True)
            self.stop_btn.setVisible(True)
            self.tab_widget.setCurrentIndex(2)  # Switch to progress tab

            # Start analysis workflow
            self.analysis_worker = AIAnalysisWorker(request)
            self._connect_worker_signals()

            # Initialize progress tracking
            analysis_steps = [
                "Initialize AI Client",
                "Validate Inputs",
                "Process Images",
                "AI Analysis",
                "Synthesize Results",
            ]

            self.progress_tracker.start_analysis(analysis_steps)
            self.analysis_worker.start()

            self.status_label.setText("Analysis started...")

        except Exception as e:
            self._handle_analysis_error(f"Failed to start analysis: {e}")

    def _connect_worker_signals(self) -> None:
        """Connect analysis worker signals."""
        if not self.analysis_worker:
            return

        self.analysis_worker.step_started.connect(lambda name, details: self.progress_tracker.update_step(name, "in_progress", details))
        self.analysis_worker.step_completed.connect(
            lambda name, success, details: self.progress_tracker.update_step(
                name, "complete" if success else "error", details
            )
        )
        self.analysis_worker.thinking_step.connect(self.progress_tracker.add_thinking_step)
        self.analysis_worker.token_usage_updated.connect(self.progress_tracker.update_token_usage)
        self.analysis_worker.analysis_completed.connect(self._on_analysis_completed)
        self.analysis_worker.analysis_error.connect(self._handle_analysis_error)
        self.analysis_worker.finished.connect(self._reset_analysis_ui)

    def _stop_analysis(self) -> None:
        if self.analysis_worker and self.analysis_worker.isRunning():
            self.analysis_worker.stop()
            self.stop_btn.setEnabled(False)
            self.status_label.setText("Cancelling… waiting for the active request to finish safely.")


    def _on_analysis_completed(self, result: AnalysisResult) -> None:
        """Handle analysis completion."""
        self._reset_analysis_ui()

        if result.success:
            self.status_label.setText(f"Analysis completed - model-reported confidence: {result.confidence_score:.1%}")
            self.analysis_completed.emit(result)
        else:
            self.status_label.setText(f"Analysis failed: {result.error_message}")
            self.analysis_error.emit(result.error_message)

    def _handle_analysis_error(self, error_msg: str) -> None:
        """Handle analysis errors."""
        self._reset_analysis_ui()
        self.status_label.setText(f"Analysis error: {error_msg}")
        self.analysis_error.emit(error_msg)

        QMessageBox.critical(
            self,
            "Analysis Error",
            f"AI analysis failed:\n\n{error_msg}\n\nPlease check your configuration and try again.",
        )

    def _reset_analysis_ui(self) -> None:
        if self.analysis_worker and self.analysis_worker.isRunning():
            return
        self.stop_btn.setEnabled(False)
        self.stop_btn.setVisible(False)
        self._validate_inputs()


    def get_current_analysis_request(self) -> Optional[AnalysisRequest]:
        """Get current analysis request."""
        return self.current_request

    def set_system_specs(self, specs: Dict[str, Any]) -> None:
        """Set system specifications externally."""
        self.system_specs = specs
        self._validate_inputs()

    def closeEvent(self, event):
        active = []
        for owner in [self] + list(self.findChildren(QWidget)):
            for name in ("analysis_worker", "_specs_worker", "connection_tester", "save_worker"):
                worker = getattr(owner, name, None)
                if isinstance(worker, QThread) and worker.isRunning():
                    active.append(worker)
        if active:
            for worker in active:
                if hasattr(worker, "stop"):
                    worker.stop()
            event.ignore()
            QTimer.singleShot(100, self.close)
        else:
            event.accept()

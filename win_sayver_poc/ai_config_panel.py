#!/usr/bin/env python3
"""
AI Configuration Panel for Win Sayver GUI
=========================================

Comprehensive AI settings management interface with model selection,
thinking budget controls, performance modes, and secure API key management.
"""

import json
import os
from dataclasses import dataclass, field, asdict, replace
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Tuple

# Add the missing imports
from ai_client import AIClient
from model_catalog import (ModelInfo, alias_models, describe_age, load_cache, save_cache)
from utils import PerformanceTimer

try:
    from PyQt6.QtCore import QObject, QEvent, Qt, QThread, QTimer, QSignalBlocker
    from PyQt6.QtCore import pyqtSignal
    from PyQt6.QtCore import pyqtSignal as Signal
    from PyQt6.QtGui import QFont
    from PyQt6.QtWidgets import (
        QCheckBox,
        QComboBox,
        QFontComboBox,
        QFormLayout,
        QFrame,
        QGroupBox,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QMessageBox,
        QProgressBar,
        QPushButton,
        QSpinBox,
        QTextEdit,
        QVBoxLayout,
        QWidget,
    )

    PYQT6_AVAILABLE = True
except ImportError:
    PYQT6_AVAILABLE = False
    # Import stubs for type checking
    if TYPE_CHECKING:
        from PyQt6.QtCore import QObject, QEvent, Qt, QThread, QTimer, QSignalBlocker
        from PyQt6.QtCore import pyqtSignal
        from PyQt6.QtCore import pyqtSignal as Signal
        from PyQt6.QtGui import QFont
        from PyQt6.QtWidgets import (
            QCheckBox,
            QComboBox,
            QFontComboBox,
            QFormLayout,
            QFrame,
            QGroupBox,
            QHBoxLayout,
            QLabel,
            QLineEdit,
            QMessageBox,
            QProgressBar,
            QPushButton,
            QSpinBox,
            QTextEdit,
            QVBoxLayout,
            QWidget,
        )
    else:
        # Create mock classes for runtime
        class QWidget:
            pass

        class QVBoxLayout:
            pass

        class QHBoxLayout:
            pass

        class QFormLayout:
            pass

        class QLabel:
            pass

        class QPushButton:
            pass

        class QComboBox:
            pass

        class QSpinBox:
            pass

        class QCheckBox:
            pass

        class QLineEdit:
            pass

        class QGroupBox:
            pass

        class QProgressBar:
            pass

        class QMessageBox:
            pass

        class QFrame:
            pass

        class QTextEdit:
            pass

        class QThread:
            pass

        class QFont:
            pass

        class Qt:
            pass

        class QTimer:
            def __init__(self):
                self._timeout = Signal() if Signal else None
            
            def setSingleShot(self, single_shot):
                pass
                
            def start(self, msec):
                pass
                
            def stop(self):
                pass
                
            @property
            def timeout(self):
                return self._timeout if self._timeout else Signal()
        def pyqtSignal(*args):
            return None

        Signal = pyqtSignal

        class QObject:
            pass
            
        class QEvent:
            class Type:
                Wheel = None

        class QFontComboBox:
            pass

@dataclass
class AIConfiguration:
    """AI configuration data class with official Google API parameters."""

    api_key: str = ""
    model: str = "gemini-flash-latest"
    thinking_budget: str = "-1"  # Dynamic thinking budget (official Google API format)
    custom_thinking_value: int = 4096
    performance_mode: str = "balanced"
    enable_streaming: bool = True
    timeout_seconds: int = 60
    max_retries: int = 3
    enable_chain_of_thought: bool = True
    enable_search_grounding: bool = True  # Google Search Grounding
    url_context: List[str] = field(default_factory=list)  # URL context for grounding

    def __post_init__(self):
        self.model = str(self.model or "gemini-flash-latest").strip()
        if self.model.startswith(("gemini-1.5", "gemini-2.0")):
            self.model = "gemini-flash-latest"
        self.timeout_seconds = max(10, min(300, int(self.timeout_seconds)))
        self.max_retries = max(0, min(5, int(self.max_retries)))
        self.url_context = list(self.url_context or [])



class APIKeySaveWorker(QThread):
    """Background worker for saving API key securely."""
    
    save_completed = pyqtSignal(bool, str)  # success, message

    def __init__(self, api_key: str):
        super().__init__()
        self.api_key = api_key

    def run(self) -> None:
        """Save API key in background thread."""
        try:
            if self.api_key.strip():
                # Import SecurityManager to save API key securely
                from security_manager import SecurityManager
                security_manager = SecurityManager()
                
                # Store API key using secure encryption
                security_manager.store_api_key(self.api_key.strip())
                self.save_completed.emit(True, "API key saved successfully")
            else:
                # Remove existing API key if input is empty
                from security_manager import SecurityManager
                security_manager = SecurityManager()
                security_manager.remove_api_key()
                self.save_completed.emit(True, "API key removed")
        except Exception as e:
            self.save_completed.emit(False, f"Failed to save API key: {str(e)}")


class ConnectionTester(QThread):
    """Background thread for testing AI API connection."""

    test_completed = Signal(bool, str)  # success, message
    progress_updated = Signal(int)  # progress percentage

    def __init__(self, config: AIConfiguration):
        super().__init__()
        self.config = config

    def run(self) -> None:
        client = None
        try:
            self.progress_updated.emit(20)
            client = AIClient(api_key=self.config.api_key, model_name=self.config.model,
                thinking_budget=self.config.thinking_budget, enable_streaming=False,
                timeout_seconds=self.config.timeout_seconds, max_retries=0)
            self._client = client
            result = client.test_connection()
            self.progress_updated.emit(100)
            self.test_completed.emit(bool(result.get("success")),
                "Connection verified." if result.get("success") else "Connection failed: " + str(result.get("error", "Review your key, model and connection.")))
        except Exception:
            self.test_completed.emit(False, "Connection could not be verified. Check your model, API key and network.")
        finally:
            if client is not None:
                client.close()

    def stop(self) -> None:
        self.requestInterruption()
        client = getattr(self, "_client", None)
        if client is not None:
            client.cancel()



class ModelCatalogLoader(QThread):
    """Fetches the models this API key can use, off the UI thread."""

    loaded = Signal(object)  # List[ModelInfo]
    failed = Signal(str)

    def __init__(self, api_key: str, timeout_seconds: int = 20):
        super().__init__()
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self._client = None

    @staticmethod
    def friendly_error(error: Exception) -> str:
        text = str(error).lower()
        if any(s in text for s in ("api key not valid", "api_key_invalid", "permission_denied", "401", "403")):
            return "Google rejected this API key. Check it and try again."
        if any(s in text for s in ("timed out", "timeout", "deadline")):
            return "Google took too long to answer. Try again in a moment."
        if any(s in text for s in ("connect", "network", "resolve", "unreachable", "ssl")):
            return "Could not reach Google. Check your internet connection."
        if "429" in text or "resource_exhausted" in text or "quota" in text:
            return "Google is limiting requests for this key right now. Try again later."
        return "Could not load the model list. Try again later."

    def run(self) -> None:
        try:
            self._client = AIClient(api_key=self.api_key, timeout_seconds=self.timeout_seconds, max_retries=0)
            catalog = self._client.get_model_catalog(timeout_seconds=self.timeout_seconds)
            if not self.isInterruptionRequested():
                self.loaded.emit(catalog)
        except Exception as error:
            if not self.isInterruptionRequested():
                self.failed.emit(self.friendly_error(error))
        finally:
            if self._client is not None:
                self._client.close()

    def stop(self) -> None:
        self.requestInterruption()
        if self._client is not None:
            self._client.cancel()


class APIKeyWidget(QWidget):
    """Widget for secure API key management."""

    api_key_changed = pyqtSignal(str)
    api_key_saved = pyqtSignal(str)  # emitted once a non-empty key is stored

    def __init__(self, parent=None):
        super().__init__(parent)
        self.save_worker = None
        self.pending_save_key = None
        self.save_timer = None
        
        # Only create timer if PYQT6 is available
        try:
            if PYQT6_AVAILABLE:
                from PyQt6.QtCore import QTimer
                self.save_timer = QTimer()
                self.save_timer.setSingleShot(True)
                self.save_timer.timeout.connect(self._perform_save)
        except Exception:
            self.save_timer = None
            
        self._setup_ui()
        self._load_api_key()

    def _setup_ui(self) -> None:
        """Setup API key widget UI."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        # API Key input with improved styling
        key_layout = QHBoxLayout()
        key_layout.setSpacing(8)

        self.api_key_edit = QLineEdit()
        self.api_key_edit.setAccessibleName("Gemini API key")
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key_edit.setPlaceholderText("Enter your Google Gemini API key")
        self.api_key_edit.setMinimumHeight(32)
        self.api_key_edit.textChanged.connect(self._on_key_changed)
        self.api_key_edit.editingFinished.connect(self._on_editing_finished)
        key_layout.addWidget(self.api_key_edit)

        # Show/Hide toggle with improved styling
        self.show_key_btn = QPushButton("Show")
        self.show_key_btn.setMaximumWidth(80)
        self.show_key_btn.setMinimumHeight(32)
        self.show_key_btn.setCheckable(True)
        self.show_key_btn.setToolTip("Show/Hide API key")
        self.show_key_btn.toggled.connect(self._toggle_key_visibility)
        key_layout.addWidget(self.show_key_btn)

        layout.addLayout(key_layout)

        # Status with improved styling
        info_layout = QHBoxLayout()
        info_layout.setSpacing(8)

        self.status_label = QLabel("No API key configured")
        info_layout.addWidget(self.status_label)

        info_layout.addStretch()

        # Get API key link with improved styling
        get_key_btn = QPushButton("Get API Key")
        get_key_btn.clicked.connect(self._open_api_key_page)
        info_layout.addWidget(get_key_btn)

        layout.addLayout(info_layout)

    def _on_key_changed(self, key: str) -> None:
        self.status_label.setText("API key changed; saving locally…" if key.strip() else "API key cleared; saving…")
        self.api_key_changed.emit(key)
        self.pending_save_key = key.strip()
        self.save_timer.start(1000)


    def _on_editing_finished(self) -> None:
        """Handle when user finishes editing (focus lost)."""
        # Save immediately when focus is lost
        try:
            if hasattr(self, 'save_timer') and self.save_timer:
                self.save_timer.stop()
        except:
            pass
        self._perform_save()

    def _perform_save(self) -> None:
        self.pending_save_key = self.api_key_edit.text().strip()
        if self.save_worker is not None and self.save_worker.isRunning():
            return
        key = self.pending_save_key
        self.pending_save_key = None
        self.save_worker = APIKeySaveWorker(key)
        self.save_worker.save_completed.connect(self._on_save_completed)
        self.save_worker.finished.connect(self._save_latest_pending_key)
        self.save_worker.start()

    def _save_latest_pending_key(self) -> None:
        if self.pending_save_key is not None:
            self._perform_save()


    def _on_save_completed(self, success: bool, message: str) -> None:
        if success:
            self.status_label.setText("API key saved locally. Connection has not been verified." if self.api_key_edit.text().strip() else "No API key saved.")
            self.api_key_saved.emit(self.api_key_edit.text().strip())
        else:
            self.status_label.setText("API key could not be saved. Check local storage permissions and retry.")


    def _toggle_key_visibility(self, show: bool) -> None:
        """Toggle API key visibility."""
        if show:
            self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Normal)
            self.show_key_btn.setText("Hide")
        else:
            self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
            self.show_key_btn.setText("Show")

    def _open_api_key_page(self) -> None:
        """Open Google AI Studio page for API key."""
        import webbrowser

        webbrowser.open("https://ai.google.dev/gemini-api")

    def _load_api_key(self) -> None:
        from security_manager import SecurityManager
        try:
            key = SecurityManager().retrieve_api_key()
            if key:
                blocker = QSignalBlocker(self.api_key_edit)
                self.api_key_edit.setText(key)
                del blocker
                self.status_label.setText("Saved API key loaded. Use Test connection to verify access.")
        except Exception:
            self.status_label.setText("Saved API key could not be opened. Re-enter it or check local permissions.")


    def get_api_key(self) -> str:
        """Get current API key."""
        return self.api_key_edit.text().strip()


# Plain-language explanations for settings that use model jargon (audit item 15).
THINKING_BUDGET_HELP = (
    "How much the AI reasons before it answers. More thinking can find harder causes "
    "but takes longer and uses more of your API quota. Dynamic lets the model decide."
)
PERFORMANCE_MODE_HELP = (
    "Balanced suits most problems. Quality gives a more thorough analysis but is slower; "
    "Speed answers faster with less detail."
)
SEARCH_GROUNDING_HELP = (
    "Lets the AI check the web for recent fixes and updates. Answers can be more current, "
    "but analysis may take a little longer. Search has its own, smaller Google quota; many free keys "
    "have none for newer models. If Google refuses it, Win Sayver answers once without search and says so."
)
URL_CONTEXT_HELP = (
    "Optional. Web pages the AI should read as extra reference for this problem. "
    "Leave empty if you are not sure."
)


class AIConfigurationPanel(QWidget):
    """Comprehensive AI configuration panel."""

    configuration_changed = pyqtSignal(object)  # AIConfiguration object
    configuration_saved = pyqtSignal(str)  # API key string when configuration is saved

    def __init__(self, parent=None):
        super().__init__(parent)

        self.config = AIConfiguration()
        self.connection_tester = None
        self.catalog_worker = None
        self._catalog: Dict[str, ModelInfo] = {m.id: m for m in alias_models()}
        self._catalog_loaded = False
        self.save_timer = None

        # Create a timer for debounced saving
        try:
            if PYQT6_AVAILABLE:
                from PyQt6.QtCore import QTimer
                self.save_timer = QTimer()
                self.save_timer.setSingleShot(True)
                self.save_timer.timeout.connect(self._save_configuration)
        except Exception:
            self.save_timer = None

        self._setup_ui()
        self._setup_connections()
        self._load_configuration()
        self._show_cached_models()
        self._apply_configuration_to_ui()

    def _get_available_models(self) -> List[Tuple[str, str]]:
        """Offline choices are aliases, never claims of account availability."""
        return [(m.id, m.label()) for m in alias_models()]


    def _setup_ui(self) -> None:
        """Setup configuration panel UI."""
        layout = QVBoxLayout(self)
        layout.setSpacing(20)  # Increase spacing between main sections
        layout.setContentsMargins(20, 20, 20, 20)  # Add margins around the panel

        # Header with improved styling
        header_label = QLabel("AI Configuration")
        header_font = QFont()
        header_font.setPointSize(18)
        header_font.setBold(True)
        header_label.setFont(header_font)
        header_label.setAlignment(Qt.AlignmentFlag.AlignCenter)  # type: ignore
        layout.addWidget(header_label)

        # API Key section with improved styling
        api_group = QGroupBox("API Key Configuration")
        api_layout = QVBoxLayout(api_group)
        api_layout.setSpacing(15)
        api_layout.setContentsMargins(15, 15, 15, 15)

        self.api_key_widget = APIKeyWidget()
        api_layout.addWidget(self.api_key_widget)

        layout.addWidget(api_group)

        # Model Configuration with improved styling
        model_group = QGroupBox("Model Configuration")
        model_layout = QFormLayout(model_group)
        model_layout.setLabelAlignment(Qt.AlignmentFlag.AlignRight)  # type: ignore
        model_layout.setHorizontalSpacing(20)
        model_layout.setVerticalSpacing(15)
        model_layout.setContentsMargins(15, 15, 15, 15)

        # Model selection with dynamic availability checking
        self.model_combo = QComboBox()
        self.model_combo.setAccessibleName("Gemini model")
        self.model_combo.setMinimumHeight(36)  # Make combo boxes more accessible
        self.model_combo.setFocusPolicy(Qt.FocusPolicy.StrongFocus)  # Prevent wheel events when not focused

        # Aliases first; "Refresh list" adds every model this key can use.
        self._populate_models([])

        self.refresh_models_btn = QPushButton("Refresh list")
        self.refresh_models_btn.setMinimumHeight(36)
        self.refresh_models_btn.setAccessibleName("Refresh the model list from Google")
        self.refresh_models_btn.setToolTip("Ask Google which models your API key can use. Sends one small request.")
        model_row = QWidget()
        model_row_layout = QHBoxLayout(model_row)
        model_row_layout.setContentsMargins(0, 0, 0, 0)
        model_row_layout.setSpacing(8)
        model_row_layout.addWidget(self.model_combo, 1)
        model_row_layout.addWidget(self.refresh_models_btn)
        self.models_status_label = self._make_help_label("")
        self.models_status_label.setAccessibleName("Model list status")
        model_layout.addRow("Model:", self._with_help(model_row, self.models_status_label))

        # Model information and guidance
        self.model_info_label = QLabel()
        self.model_info_label.setWordWrap(True)
        self._update_model_info()  # Set initial info
        model_layout.addRow("Capabilities:", self.model_info_label)

        # Thinking budget with official Google documentation ranges
        self.thinking_combo = QComboBox()
        self.thinking_combo.setMinimumHeight(36)
        self.thinking_combo.setFocusPolicy(Qt.FocusPolicy.StrongFocus)  # Prevent wheel events when not focused
        thinking_options = [
            ("-1", "DYNAMIC - Model decides when and how much to think (Recommended)"),
            ("4096", "HIGH - Deep reasoning (4096 tokens)"),
            ("2048", "MEDIUM - Balanced thinking (2048 tokens)"),
            ("1024", "STANDARD - Normal thinking (1024 tokens)"),
            ("512", "LIGHT - Quick thinking (512 tokens)"),
            ("0", "DISABLED - No thinking (Flash models only)"),
        ]

        for budget_value, description in thinking_options:
            self.thinking_combo.addItem(description, budget_value)

        self.thinking_help_label = self._make_help_label(THINKING_BUDGET_HELP)
        self.thinking_combo.setToolTip(THINKING_BUDGET_HELP)
        model_layout.addRow("Thinking Budget:", self._with_help(self.thinking_combo, self.thinking_help_label))

        # Performance mode
        self.performance_combo = QComboBox()
        self.performance_combo.setMinimumHeight(36)
        self.performance_combo.setFocusPolicy(Qt.FocusPolicy.StrongFocus)  # Prevent wheel events when not focused
        performance_modes = [
            ("balanced", "Balanced - Good quality and speed"),
            ("quality", "Quality - Best analysis, slower"),
            ("speed", "Speed - Fast responses, basic analysis"),
        ]

        for mode_id, description in performance_modes:
            self.performance_combo.addItem(description, mode_id)

        self.performance_help_label = self._make_help_label(PERFORMANCE_MODE_HELP)
        self.performance_combo.setToolTip(PERFORMANCE_MODE_HELP)
        model_layout.addRow("Performance Mode:", self._with_help(self.performance_combo, self.performance_help_label))

        layout.addWidget(model_group)

        # Google Search Grounding Configuration with improved styling
        grounding_group = QGroupBox("Google Search Grounding")
        grounding_layout = QFormLayout(grounding_group)
        grounding_layout.setLabelAlignment(Qt.AlignmentFlag.AlignRight)  # type: ignore
        grounding_layout.setHorizontalSpacing(20)
        grounding_layout.setVerticalSpacing(15)
        grounding_layout.setContentsMargins(15, 15, 15, 15)

        # Enable grounding checkbox
        self.grounding_checkbox = QCheckBox("Enable real-time Google Search for AI analysis")
        self.grounding_checkbox.setChecked(True)
        self.grounding_checkbox.setToolTip(
            "When enabled, the AI can search the web in real-time to provide\n"
            "more accurate and up-to-date solutions based on current information."
        )
        self.grounding_help_label = self._make_help_label(SEARCH_GROUNDING_HELP)
        grounding_layout.addRow("Search Grounding:", self._with_help(self.grounding_checkbox, self.grounding_help_label))

        # URL Context input
        self.url_context_edit = QTextEdit()
        self.url_context_edit.setMaximumHeight(120)
        self.url_context_edit.setMinimumHeight(100)
        self.url_context_edit.setPlaceholderText(
            "Optional: Enter specific URLs for context (one per line)\n"
            "Example:\n"
            "https://docs.microsoft.com/windows\n"
            "https://support.microsoft.com/help"
        )
        self.url_context_edit.setToolTip(URL_CONTEXT_HELP)
        self.url_context_help_label = self._make_help_label(URL_CONTEXT_HELP)
        grounding_layout.addRow("URL Context:", self._with_help(self.url_context_edit, self.url_context_help_label))

        # Grounding info
        grounding_info = QLabel(
            "Search Grounding connects AI to real-time web content for:\n"
            "• Latest Windows updates and patches\n"
            "• Community solutions and forum discussions\n"
            "• Official Microsoft documentation\n"
            "• Source citations and verification"
        )
        grounding_info.setWordWrap(True)
        grounding_layout.addRow("", grounding_info)

        layout.addWidget(grounding_group)

        # Advanced Settings with improved styling
        advanced_group = QGroupBox("Advanced Settings")
        advanced_layout = QFormLayout(advanced_group)
        advanced_layout.setLabelAlignment(Qt.AlignmentFlag.AlignRight)  # type: ignore
        advanced_layout.setHorizontalSpacing(20)
        advanced_layout.setVerticalSpacing(15)
        advanced_layout.setContentsMargins(15, 15, 15, 15)

        # Streaming
        self.streaming_checkbox = QCheckBox("Enable streaming responses")
        self.streaming_checkbox.setChecked(True)
        advanced_layout.addRow("Streaming:", self.streaming_checkbox)

        # Timeout
        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(10, 300)
        self.timeout_spin.setValue(60)
        self.timeout_spin.setSuffix(" seconds")
        self.timeout_spin.setMinimumHeight(36)
        advanced_layout.addRow("Timeout:", self.timeout_spin)

        # Max retries
        self.retries_spin = QSpinBox()
        self.retries_spin.setRange(0, 5)
        self.retries_spin.setValue(3)
        self.retries_spin.setMinimumHeight(36)
        advanced_layout.addRow("Max Retries:", self.retries_spin)

        layout.addWidget(advanced_group)

        # Connection Testing with improved styling
        test_group = QGroupBox("Connection Testing")
        test_layout = QVBoxLayout(test_group)
        test_layout.setSpacing(15)
        test_layout.setContentsMargins(15, 15, 15, 15)

        test_btn_layout = QHBoxLayout()

        self.test_connection_btn = QPushButton("Test Connection")
        self.test_connection_btn.setMinimumHeight(40)
        self.test_connection_btn.clicked.connect(self._test_connection)
        test_btn_layout.addWidget(self.test_connection_btn)

        test_btn_layout.addStretch()

        test_layout.addLayout(test_btn_layout)

        # Test progress
        self.test_progress = QProgressBar()
        self.test_progress.setVisible(False)
        self.test_progress.setMinimumHeight(25)
        test_layout.addWidget(self.test_progress)

        # Test result
        self.test_result_label = QLabel("Click 'Test Connection' to verify your AI configuration")
        self.test_result_label.setWordWrap(True)
        test_layout.addWidget(self.test_result_label)

        layout.addWidget(test_group)

        # Action buttons with improved styling
        button_layout = QHBoxLayout()
        button_layout.setSpacing(15)

        self.reset_btn = QPushButton("Reset to Defaults")
        self.reset_btn.setMinimumHeight(40)
        self.reset_btn.clicked.connect(self._reset_to_defaults)
        button_layout.addWidget(self.reset_btn)

        button_layout.addStretch()

        self.save_btn = QPushButton("Save Configuration")
        self.save_btn.setMinimumHeight(40)
        self.save_btn.clicked.connect(self._save_configuration)
        button_layout.addWidget(self.save_btn)

        layout.addLayout(button_layout)
        layout.addStretch()

    @staticmethod
    def _make_help_label(text: str) -> QLabel:
        """Short plain-language helper line shown under a setting."""
        label = QLabel(text)
        label.setWordWrap(True)
        label.setProperty("role", "secondary")
        return label

    @staticmethod
    def _with_help(field: QWidget, help_label: QLabel) -> QWidget:
        """Stack a form field and its helper line so the helper sits right under the field."""
        container = QWidget()
        box = QVBoxLayout(container)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        box.addWidget(field)
        box.addWidget(help_label)
        return container

    def _setup_connections(self) -> None:
        """Setup signal connections."""
        self.api_key_widget.api_key_changed.connect(self._on_config_changed)
        self.api_key_widget.api_key_changed.connect(self._on_api_key_edited)
        self.api_key_widget.api_key_saved.connect(self._on_api_key_saved)
        self.refresh_models_btn.clicked.connect(self.refresh_models)
        self.model_combo.currentTextChanged.connect(self._on_config_changed)
        self.model_combo.currentTextChanged.connect(self._update_model_info)  # Update info when model changes
        self.thinking_combo.currentTextChanged.connect(self._on_config_changed)
        self.performance_combo.currentTextChanged.connect(self._on_config_changed)
        self.streaming_checkbox.toggled.connect(self._on_config_changed)
        self.timeout_spin.valueChanged.connect(self._on_config_changed)
        self.retries_spin.valueChanged.connect(self._on_config_changed)

        # Google Search Grounding connections
        self.grounding_checkbox.toggled.connect(self._on_config_changed)
        self.url_context_edit.textChanged.connect(self._on_config_changed)

    def _on_config_changed(self) -> None:
        """Handle configuration change."""
        self._update_configuration()
        self.configuration_changed.emit(self.config)
        
        # Start debounced save (1.5 seconds delay)
        try:
            if hasattr(self, 'save_timer') and self.save_timer:
                self.save_timer.start(1500)
        except:
            # If timer fails, save immediately
            self._save_configuration()

    def _update_model_info(self) -> None:
        if not hasattr(self, "model_info_label"):
            return
        model_id = self.model_combo.currentData()
        info = self._catalog.get(model_id)
        if info is not None:
            text = info.summary()
        elif self._catalog_loaded:
            text = ("This saved model is not in the list Google returned for your key. "
                    "It may be retired or not enabled for your account; pick another model or a latest alias.")
        else:
            text = "Saved model. Select Refresh list to check it against your account."
        self.model_info_label.setText(text)
        if hasattr(self, "thinking_combo"):
            no_thinking = info is not None and info.thinking is False
            self.thinking_combo.setEnabled(not no_thinking)
            self.thinking_combo.setToolTip(
                "This model does not support thinking, so this setting is ignored." if no_thinking else
                THINKING_BUDGET_HELP + "\n\nNumeric token budgets apply to Gemini 2.5. Newer models use effort levels; zero means minimal effort where supported.")
            if hasattr(self, "thinking_help_label"):
                self.thinking_help_label.setText(
                    "This model does not think before answering, so the thinking budget is not used." if no_thinking else THINKING_BUDGET_HELP)

    # ---- model list -------------------------------------------------

    def _populate_models(self, catalog: List[ModelInfo]) -> None:
        """Fill the picker: latest aliases, then the account's models. Keeps the selection."""
        current = self.model_combo.currentData() or getattr(self.config, "model", "") or "gemini-flash-latest"
        blocker = QSignalBlocker(self.model_combo)
        self.model_combo.clear()
        self._catalog = {m.id: m for m in alias_models()}
        for info in alias_models():
            self.model_combo.addItem(info.label(), info.id)
            self.model_combo.setItemData(self.model_combo.count() - 1, info.tooltip(), Qt.ItemDataRole.ToolTipRole)
        if catalog:
            self.model_combo.insertSeparator(self.model_combo.count())
            for info in catalog:
                self._catalog[info.id] = info
                self.model_combo.addItem(info.label(), info.id)
                self.model_combo.setItemData(self.model_combo.count() - 1, info.tooltip(), Qt.ItemDataRole.ToolTipRole)
        if current and self.model_combo.findData(current) < 0:
            suffix = "saved, not in your list" if self._catalog_loaded else "saved model"
            self.model_combo.addItem(f"{current} — {suffix}", current)
        index = self.model_combo.findData(current)
        self.model_combo.setCurrentIndex(max(0, index))
        del blocker
        self._update_model_info()

    def _show_models_status(self, text: str) -> None:
        if hasattr(self, "models_status_label"):
            self.models_status_label.setText(text)

    def _show_cached_models(self) -> None:
        """Show the last list fetched for this key without any network call."""
        key = self.api_key_widget.get_api_key()
        self.refresh_models_btn.setEnabled(bool(key))
        if not key:
            self._catalog_loaded = False
            self._populate_models([])
            self._show_models_status("Add an API key to load the models your account can use.")
            return
        cached = load_cache(key)
        if cached is None:
            self._catalog_loaded = False
            self._populate_models([])
            self._show_models_status("Showing the two latest aliases. Select Refresh list to load every model your key can use.")
            return
        self._catalog_loaded = True
        self._populate_models(cached.models)
        stale = " Select Refresh list to update." if cached.is_stale() else ""
        self._show_models_status(f"{len(cached.models)} models from your Google account, updated {describe_age(cached.fetched_at)}.{stale}")

    def refresh_models(self) -> None:
        key = self.api_key_widget.get_api_key()
        if not key:
            self._show_models_status("Add an API key first.")
            return
        if self.catalog_worker is not None and self.catalog_worker.isRunning():
            return
        self.refresh_models_btn.setEnabled(False)
        self.refresh_models_btn.setText("Loading…")
        self._show_models_status("Asking Google which models your key can use…")
        worker = ModelCatalogLoader(key)
        worker.loaded.connect(lambda catalog, k=key: self._on_models_loaded(catalog, k))
        worker.failed.connect(self._on_models_failed)
        worker.finished.connect(self._on_models_finished)
        self.catalog_worker = worker
        worker.start()

    def _on_models_loaded(self, catalog: List[ModelInfo], key: str) -> None:
        if key != self.api_key_widget.get_api_key():
            return  # the key changed while loading; this list belongs to the old one
        try:
            save_cache(catalog, key)
        except OSError:
            pass  # the list still shows; it just won't survive a restart
        self._catalog_loaded = True
        self._populate_models(catalog)
        if catalog:
            self._show_models_status(f"{len(catalog)} models from your Google account, updated just now.")
        else:
            self._show_models_status("Google returned no usable models for this key. The latest aliases still work.")

    def _on_models_failed(self, message: str) -> None:
        self._show_models_status(message + " The list below is unchanged.")

    def _on_models_finished(self) -> None:
        self.refresh_models_btn.setText("Refresh list")
        self.refresh_models_btn.setEnabled(bool(self.api_key_widget.get_api_key()))

    def _on_api_key_edited(self, key: str) -> None:
        if hasattr(self, "refresh_models_btn"):
            self.refresh_models_btn.setEnabled(bool(key.strip()))

    def _on_api_key_saved(self, key: str) -> None:
        """A newly saved key gets its own list: load it unless a fresh one is cached."""
        cached = load_cache(key)
        if cached is None or cached.is_stale():
            self.refresh_models()
        else:
            self._show_cached_models()


    def _update_configuration(self) -> None:
        """Update configuration object from UI."""
        self.config.api_key = self.api_key_widget.get_api_key()
        self.config.model = self.model_combo.currentData()
        self.config.thinking_budget = self.thinking_combo.currentData()
        self.config.performance_mode = self.performance_combo.currentData()
        self.config.enable_streaming = self.streaming_checkbox.isChecked()
        self.config.timeout_seconds = self.timeout_spin.value()
        self.config.max_retries = self.retries_spin.value()

        # Google Search Grounding settings
        self.config.enable_search_grounding = self.grounding_checkbox.isChecked()
        url_text = self.url_context_edit.toPlainText().strip()
        self.config.url_context = [url.strip() for url in url_text.split("\n") if url.strip()]

    def _test_connection(self) -> None:
        if self.connection_tester is not None and self.connection_tester.isRunning():
            return
        config = replace(self.get_configuration())
        if not config.api_key:
            self.test_result_label.setText("Enter an API key before testing the connection.")
            self.api_key_widget.api_key_edit.setFocus()
            return
        self.test_progress.setVisible(True)
        self.test_progress.setValue(0)
        self.test_connection_btn.setEnabled(False)
        self.test_result_label.setText("Testing service access… this sends one small request.")
        self.connection_tester = ConnectionTester(config)
        self.connection_tester.progress_updated.connect(self.test_progress.setValue)
        self.connection_tester.test_completed.connect(self._on_test_completed)
        self.connection_tester.finished.connect(lambda: self.test_connection_btn.setEnabled(True))
        self.connection_tester.start()


    def _on_test_completed(self, success: bool, message: str) -> None:
        """Handle connection test completion."""
        self.test_progress.setVisible(False)
        self.test_connection_btn.setEnabled(True)
        self.test_result_label.setText(message)

        self.test_result_label.setAccessibleDescription("Connection succeeded" if success else "Connection failed; review settings and retry")

    def _reset_to_defaults(self) -> None:
        """Reset configuration to defaults."""
        reply = QMessageBox.question(
            self,
            "Reset Configuration",
            "Are you sure you want to reset all settings to defaults?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )

        if reply == QMessageBox.StandardButton.Yes:
            self.config = AIConfiguration(api_key=self.api_key_widget.get_api_key())
            self._apply_configuration_to_ui()
            self._on_config_changed()

    def _save_configuration(self) -> None:
        from tempfile import NamedTemporaryFile
        self.save_timer.stop()
        self._update_configuration()
        config_dir = Path.home() / ".winsayver"
        temporary = None
        try:
            config_dir.mkdir(parents=True, exist_ok=True)
            data = asdict(self.config)
            data.pop("api_key", None)
            with NamedTemporaryFile("w", encoding="utf-8", dir=config_dir, suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
                json.dump(data, stream, indent=2, ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, config_dir / "ai_config.json")
            self.configuration_saved.emit(self.config.api_key)
        except OSError:
            self.test_result_label.setText("Preferences could not be saved. Check your user-folder permissions and retry.")
        finally:
            if temporary is not None and temporary.exists():
                temporary.unlink()

            # Only show error for explicit saves, not auto-saves
            # QMessageBox.critical(self, "Save Error", f"Failed to save configuration: {e}")

    def _load_configuration(self) -> None:
        path = Path.home() / ".winsayver" / "ai_config.json"
        try:
            if path.exists():
                data = json.loads(path.read_text(encoding="utf-8"))
                allowed = set(asdict(self.config)) - {"api_key"}
                values = {key: value for key, value in data.items() if key in allowed}
                values["api_key"] = self.api_key_widget.get_api_key()
                self.config = AIConfiguration(**values)
            self._apply_configuration_to_ui()
        except (ValueError, TypeError, OSError):
            self.test_result_label.setText("Saved preferences could not be loaded. Review settings before analysis.")

            # Use defaults if loading fails

    def _apply_configuration_to_ui(self) -> None:
        widgets = [self.model_combo, self.thinking_combo, self.performance_combo,
            self.streaming_checkbox, self.timeout_spin, self.retries_spin,
            self.grounding_checkbox, self.url_context_edit]
        blockers = [QSignalBlocker(widget) for widget in widgets]
        if self.model_combo.findData(self.config.model) < 0:
            suffix = "saved, not in your list" if self._catalog_loaded else "saved model"
            self.model_combo.addItem(f"{self.config.model} — {suffix}", self.config.model)
        for combo, value in [(self.model_combo, self.config.model),
                (self.thinking_combo, self.config.thinking_budget),
                (self.performance_combo, self.config.performance_mode)]:
            index = combo.findData(value)
            if index >= 0:
                combo.setCurrentIndex(index)
        self.streaming_checkbox.setChecked(self.config.enable_streaming)
        self.timeout_spin.setValue(self.config.timeout_seconds)
        self.retries_spin.setValue(self.config.max_retries)
        self.grounding_checkbox.setChecked(self.config.enable_search_grounding)
        self.url_context_edit.setPlainText("\n".join(self.config.url_context))
        del blockers
        self._update_model_info()


    def get_configuration(self) -> AIConfiguration:
        """Get current configuration."""
        self._update_configuration()
        return self.config

    def set_configuration(self, config: AIConfiguration) -> None:
        """Set configuration."""
        self.config = config
        self._apply_configuration_to_ui()
        self.configuration_changed.emit(self.config)

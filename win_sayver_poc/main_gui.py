#!/usr/bin/env python3
"""
Win Sayver - Main GUI Application
=================================

Professional PyQt6 desktop interface for AI-powered Windows troubleshooting.
Supports multiple image analysis, error description input, and real-time
AI analysis with Gemini 2.5 Pro thinking capabilities.
"""

import json
import logging
import os
import re
import sys
from datetime import datetime
from dataclasses import replace
from version import __version__
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional

if TYPE_CHECKING:
    from PyQt6.QtCore import QPoint, QSettings, QSize, Qt, QThread, QTimer, pyqtSignal
    from PyQt6.QtGui import QAction, QFont, QFontMetrics, QIcon, QPalette, QPixmap
    from PyQt6.QtWidgets import (
        QApplication,
        QComboBox,
        QDialog,
        QFileDialog,
        QFormLayout,
        QFrame,
        QGridLayout,
        QGroupBox,
        QHBoxLayout,
        QLabel,
        QLayout,
        QMainWindow,
        QMenuBar,
        QMessageBox,
        QProgressBar,
        QPushButton,
        QScrollArea,
        QSizePolicy,
        QSplitter,
        QStatusBar,
        QTabWidget,
        QTextBrowser,
        QTextEdit,
        QVBoxLayout,
        QWidget,
    )

# PyQt6 imports
try:
    from PyQt6.QtCore import QPoint, QSettings, QSize, Qt, QThread, QTimer, pyqtSignal
    from PyQt6.QtGui import QAction, QFont, QFontMetrics, QIcon, QPalette, QPixmap
    from PyQt6.QtWidgets import (
        QApplication,
        QComboBox,
        QDialog,
        QFileDialog,
        QFormLayout,
        QFrame,
        QGridLayout,
        QGroupBox,
        QHBoxLayout,
        QLabel,
        QLayout,
        QMainWindow,
        QMenuBar,
        QMessageBox,
        QProgressBar,
        QPushButton,
        QScrollArea,
        QSizePolicy,
        QSplitter,
        QStatusBar,
        QTabWidget,
        QTextBrowser,
        QTextEdit,
        QVBoxLayout,
        QWidget,
    )

    PYQT6_AVAILABLE = True
except ImportError as error:
    raise RuntimeError(f"The desktop interface could not load its Qt runtime: {error}") from error

from ai_client import AIClient
from api_key_dialog import APIKeyDialog
from image_widgets import MultiImageDropArea
from prompt_engineer import PromptEngineer
from responsive_system_info import ResponsiveSystemInfoWidget
from security_manager import SecurityManager
from specs_collector import SystemSpecsCollector
from system_data_manager import SystemDataManager
from theme_manager import SettingsManager, ThemeMode

# Win Sayver imports
from utils import ErrorHandler, PerformanceTimer, WinSayverError, safe_execute

APP_SUBTITLE = "Find the cause of a Windows problem from your system info and a screenshot"
COLLECT_ACTION_TEXT = "Collect system info"
COLLECT_SHORTCUT = "F5"
ANALYZE_SHORTCUTS = ("Ctrl+Return", "Ctrl+Enter")
DEVELOPER_GITHUB_URL = "https://github.com/zSayf"
DEVELOPER_LINKEDIN_URL = "https://www.linkedin.com/in/seif-elsayed"
NO_SYSTEM_INFO_MESSAGE = "No system info yet. Select Collect system info to start."
STALE_DAYS = 7


def _asset_candidates(name: str) -> List[Path]:
    """Places the bundled assets folder can live: PyInstaller, source tree, installed data."""
    candidates = []
    bundle_dir = getattr(sys, "_MEIPASS", None)
    if bundle_dir:
        candidates.append(Path(bundle_dir) / "assets" / name)
    here = Path(__file__).resolve().parent
    candidates.append(here.parent / "assets" / name)
    candidates.append(here / "assets" / name)
    candidates.append(Path(sys.prefix) / "share" / "win-sayver" / "assets" / name)
    return candidates


def app_icon() -> "QIcon":
    """Application icon (empty QIcon if the asset files are missing)."""
    icon = QIcon()
    for name in ("icon.ico", "icon.png"):
        path = next((p for p in _asset_candidates(name) if p.is_file()), None)
        if path is not None:
            icon.addFile(str(path))
    return icon


class ConnectionTestWorker(QThread):
    """Background worker for testing AI connection."""
    
    test_completed = pyqtSignal(bool, str, dict)  # success, message, result_data

    def __init__(self, api_key: str, model_name: str):
        super().__init__()
        self.api_key = api_key
        self.model_name = model_name

    def run(self) -> None:
        """Test AI connection in background thread."""
        try:
            # Create AI client with test configuration
            test_client = AIClient(api_key=self.api_key, model_name=self.model_name)

            # Test connection
            result = test_client.test_connection()

            if result.get("success", False):
                message = f"Connection successful.\n\nModel: {self.model_name}\nResponse time: {result.get('response_time', 0.0):.2f}s"
                self.test_completed.emit(True, message, result)
            else:
                error_msg = result.get("error", "Unknown error")
                self.test_completed.emit(False, f"Connection failed: {error_msg}", result)

        except Exception as e:
            self.test_completed.emit(False, f"Test failed: {str(e)}", {})


class CustomQTextBrowser(QTextBrowser):  # type: ignore
    """
    Custom QTextBrowser that prevents default URL loading for ms-settings URLs.

    This fixes the issue where clicking ms-settings URLs causes the text to disappear
    because QTextBrowser tries to load them as documents and fails.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        # PROVEN SOLUTION: Disable automatic link navigation while keeping anchorClicked signal
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        # Now we handle ALL links manually via anchorClicked signal

    def setSource(self, name, type=None) -> None:
        """
        Override setSource to prevent loading ms-settings URLs as documents.

        Args:
            name: QUrl object representing the source to load
            type: Optional type parameter (for PyQt6 compatibility)
        """
        try:
            url_string = name.toString() if hasattr(name, "toString") else str(name)

            # Prevent loading ms-settings URLs as documents (they're not documents)
            if url_string.startswith("ms-settings:"):
                # Do nothing - let the anchorClicked signal handler deal with it
                # This prevents QTextBrowser from trying to load the URL and clearing content
                logging.getLogger(__name__).info(
                    f"CustomQTextBrowser: Blocked setSource for ms-settings URL: {url_string}"
                )
                return

            # For all other URLs, use the default behavior
            super().setSource(name, type)

        except Exception as e:
            # If anything goes wrong, just don't clear the content
            logging.getLogger(__name__).warning(f"setSource error for {name}: {e}")
            return

    def loadResource(self, type, name):
        """
        Override loadResource to prevent loading ms-settings URLs as resources.

        Args:
            type: Resource type
            name: QUrl object representing the resource to load
        """
        try:
            url_string = name.toString() if hasattr(name, "toString") else str(name)

            # Prevent loading ms-settings URLs as resources
            if url_string.startswith("ms-settings:"):
                logging.getLogger(__name__).info(
                    f"CustomQTextBrowser: Blocked loadResource for ms-settings URL: {url_string}"
                )
                return None

            # For all other URLs, use the default behavior
            return super().loadResource(type, name)

        except Exception as e:
            logging.getLogger(__name__).warning(f"loadResource error for {name}: {e}")
            return None

    def mousePressEvent(self, ev):
        """
        Override mouse press event to handle URL clicks more directly.
        """
        try:
            # Check if event is valid
            if not ev:
                super().mousePressEvent(ev)
                return

            # Get the cursor position and check if we're clicking on a link
            cursor = self.cursorForPosition(ev.pos())
            char_format = cursor.charFormat()

            if char_format.isAnchor():
                # We're clicking on a link - get the URL
                url = char_format.anchorHref()
                if url and url.startswith("ms-settings:"):
                    # Emit the anchorClicked signal directly and don't call parent
                    from PyQt6.QtCore import QUrl

                    self.anchorClicked.emit(QUrl(url))
                    return  # Don't call parent to prevent default handling

            # For non-ms-settings links or non-link clicks, use default behavior
            super().mousePressEvent(ev)

        except Exception as e:
            logging.getLogger(__name__).warning(f"mousePressEvent error: {e}")
            super().mousePressEvent(ev)


class GUIError(Exception):
    """Raised when GUI operations fail."""

    pass


class SystemSpecsWorker(QThread):  # type: ignore
    """Background worker thread for system specs collection."""

    # Signals
    specs_collected = pyqtSignal(dict)  # type: ignore  # System specs data
    collection_failed = pyqtSignal(str)  # type: ignore  # Error message
    progress_updated = pyqtSignal(str)  # type: ignore  # Progress message

    def __init__(self, specs_collector):
        super().__init__()
        self.specs_collector = specs_collector

    def run(self) -> None:
        """Run system specs collection in background."""
        try:
            self.progress_updated.emit("Starting system analysis...")

            with PerformanceTimer("Background system specs collection") as timer:
                if self.specs_collector:
                    system_specs = self.specs_collector.collect_all_specs()

                    self.progress_updated.emit(f"Collection completed ({timer.duration:.2f}s)")
                    self.specs_collected.emit(system_specs)
                else:
                    self.collection_failed.emit("System specs collector not initialized")

        except Exception as e:
            self.collection_failed.emit(f"System specs collection failed: {e}")


class WinSayverMainWindow(QMainWindow):  # type: ignore
    """
    Main application window for Win Sayver GUI.

    Provides a professional desktop interface for AI-powered Windows
    troubleshooting with multi-image support and real-time analysis.
    """

    @staticmethod
    def _format_markdown(text: str) -> str:
        """
        Convert markdown formatting to HTML for both **bold** and [text](url) links.
        Also converts plain URLs to clickable links with proper HTML escaping for security.

        Args:
            text: Input text with markdown formatting and/or plain URLs

        Returns:
            Text with HTML formatting for bold and clickable links, properly escaped
        """
        import html
        from PyQt6.QtGui import QPalette
        palette = QApplication.palette()
        link_color = "#90caf9" if palette.color(QPalette.ColorRole.Window).lightness() < 128 else "#155a9c"

        # Handle edge cases
        if not text or not isinstance(text, str):
            return str(text) if text is not None else ""

        # First, escape HTML to prevent XSS attacks
        escaped_text = html.escape(text)

        # Then process markdown links [text](url) -> <a href="url">text</a>
        # Use regex to match [text](url) format on escaped text
        link_pattern = r"\[([^\]]+?)\]\(([^\)]+?)\)"

        def replace_markdown_link(match):
            link_text = match.group(1)
            url = match.group(2)

            # Handle Windows settings URLs (ms-settings://)
            if url.startswith("ms-settings:"):
                # Windows settings URLs are safe and should be handled by the system
                escaped_url = url.replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")
                return f'<a href="{escaped_url}" style="color: {link_color}; text-decoration: underline; font-weight: bold;">{link_text}</a>'

            # Validate URL scheme for security - only allow HTTP(S)
            if not (url.startswith("http://") or url.startswith("https://")):
                # Return as plain text if not a valid HTTP(S) URL
                return f"[{link_text}]({url})"
            # Additional security: reject any URL containing dangerous patterns
            if "javascript:" in url.lower() or "data:" in url.lower() or "vbscript:" in url.lower():
                return f"[{link_text}]({url})"
            # Escape only critical characters for href attribute
            escaped_url = url.replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")
            return f'<a href="{escaped_url}" style="color: {link_color}; text-decoration: underline;">{link_text}</a>'

        formatted_text = re.sub(link_pattern, replace_markdown_link, escaped_text)

        # Process standalone URLs with security validation
        url_pattern = r'((?:https?|ms-settings)://[^\s<>"()]+|ms-settings:[^\s<>"()]+)'

        def replace_url(match):
            url = match.group(1)

            # Handle Windows settings URLs specially
            if url.startswith("ms-settings:"):
                # Clean trailing punctuation from URL for proper href
                clean_url = url.rstrip(".,;!?")
                # Windows settings URLs are safe and should be handled by the system
                escaped_clean_url = clean_url.replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")
                return f'<a href="{escaped_clean_url}" style="color: {link_color}; text-decoration: underline; font-weight: bold;">{url}</a>'

            # Handle HTTP(S) URLs
            # Clean trailing punctuation from URL for proper href
            clean_url = url.rstrip(".,;!?")
            # Additional security: validate URL format and reject dangerous patterns
            if not (clean_url.startswith("http://") or clean_url.startswith("https://")):
                return url  # Return original if not valid
            if "javascript:" in clean_url.lower() or "data:" in clean_url.lower() or "vbscript:" in clean_url.lower():
                return url  # Return original if contains dangerous patterns
            # Escape the URL for href attribute (only escape quotes and angle brackets)
            # Don't double-escape ampersands since they're already properly formatted
            escaped_clean_url = clean_url.replace('"', "&quot;").replace("<", "&lt;").replace(">", "&gt;")
            return f'<a href="{escaped_clean_url}" style="color: {link_color}; text-decoration: underline;">{url}</a>'

        # Apply URL pattern to text that doesn't already contain anchor tags
        # Split by existing anchor tags and only process non-anchor parts
        parts = re.split(r"(<a[^>]*>.*?</a>)", formatted_text)
        for i in range(len(parts)):
            if not parts[i].startswith("<a"):
                parts[i] = re.sub(url_pattern, replace_url, parts[i])
        formatted_text = "".join(parts)

        # Finally, process bold formatting **text** -> <b>text</b>
        # Use regex to match **content** where content doesn't contain **
        bold_pattern = r"\*\*([^*]+?)\*\*"
        formatted_text = re.sub(bold_pattern, r"<b>\1</b>", formatted_text)

        return formatted_text

    @staticmethod
    def _format_markdown_bold(text: str) -> str:
        """
        Legacy method for backward compatibility. Use _format_markdown() instead.

        Args:
            text: Input text with markdown formatting

        Returns:
            Text with HTML formatting
        """
        return WinSayverMainWindow._format_markdown(text)

    def _handle_url_click(self, url) -> None:
        """
        Handle ALL URL clicks manually with smart fallback system.

        This provides complete control over URL handling, prevents text clearing,
        and implements fallback URLs for problematic Windows settings.

        Args:
            url: QUrl object representing the clicked URL
        """
        try:
            url_string = url.toString()

            # Decode URL encoding to handle cases like recovery%60 -> recovery
            import urllib.parse

            url_string = urllib.parse.unquote(url_string)

            self.logger.debug(f"URL clicked: {url_string}")

            # Handle Windows settings URLs with fallback system
            if url_string.startswith("ms-settings:"):
                self._handle_windows_settings_url(url_string)

            # Handle HTTP(S) URLs
            elif url_string.startswith(("http://", "https://")):
                from PyQt6.QtCore import QUrl  # type: ignore
                from PyQt6.QtGui import QDesktopServices  # type: ignore

                success = QDesktopServices.openUrl(QUrl(url_string))
                status_bar = self.statusBar()
                if success:
                    self.logger.info(f"Successfully opened URL: {url_string}")
                    if status_bar:
                        status_bar.showMessage(f"Opened: {url_string}")
                else:
                    self.logger.warning(f"Failed to open URL: {url_string}")
                    if status_bar:
                        status_bar.showMessage(f"Failed to open: {url_string}")

            else:
                self.logger.warning(f"Unsupported URL scheme: {url_string}")
                status_bar = self.statusBar()
                if status_bar:
                    status_bar.showMessage(f"Unsupported URL: {url_string}")

        except Exception as e:
            self.logger.error(f"Error handling URL click: {e}")
            status_bar = self.statusBar()
            if status_bar:
                status_bar.showMessage(f"Error opening URL: {e}")

    def _handle_windows_settings_url(self, url_string: str) -> None:
        """
        Handle Windows settings URLs with intelligent fallback system.

        Args:
            url_string: The ms-settings URL to open
        """
        from PyQt6.QtCore import QUrl  # type: ignore
        from PyQt6.QtGui import QDesktopServices  # type: ignore
        from windows_settings_urls import validate_and_get_alternatives

        # Get primary URL and fallback alternatives
        url_alternatives = validate_and_get_alternatives(url_string)

        # If no alternatives found, just try the original
        if not url_alternatives:
            url_alternatives = [url_string]

        success = False
        tried_urls = []

        # Try each URL alternative until one works
        for attempt_url in url_alternatives:
            tried_urls.append(attempt_url)

            try:
                clean_url = QUrl(attempt_url)
                success = QDesktopServices.openUrl(clean_url)

                if success:
                    self.logger.info(f"Successfully opened Windows settings: {attempt_url}")

                    # Show appropriate status message
                    if attempt_url == url_string:
                        # Primary URL worked
                        status_bar = self.statusBar()
                        if status_bar:
                            status_bar.showMessage(
                                f"Opened Windows settings: {attempt_url.replace('ms-settings:', '')}"
                            )
                    else:
                        # Fallback URL worked
                        setting_name = attempt_url.replace("ms-settings:", "")
                        status_bar = self.statusBar()
                        if status_bar:
                            status_bar.showMessage(f"Opened Windows settings: {setting_name} (using alternative URL)")

                        # Log the fallback usage for future improvement
                        self.logger.info(f"Primary URL {url_string} failed, succeeded with fallback: {attempt_url}")

                    break  # Success, no need to try more URLs

                else:
                    self.logger.debug(f"Failed to open: {attempt_url}")

            except Exception as e:
                self.logger.debug(f"Exception opening {attempt_url}: {e}")
                continue

        # If all URLs failed, show comprehensive error message
        if not success:
            self.logger.warning(f"All Windows settings URLs failed. Tried: {tried_urls}")

            # Provide helpful error message with manual instructions
            setting_name = url_string.replace("ms-settings:", "").replace("-", " ").title()
            error_msg = (
                f"Could not open {setting_name} automatically. "
                f"Please open Windows Settings (Win+I) and navigate to {setting_name} manually."
            )

            status_bar = self.statusBar()
            if status_bar:
                status_bar.showMessage(error_msg)

            # Show a more detailed message in a tooltip or status for debugging
            if self.logger.isEnabledFor(logging.DEBUG):
                status_bar = self.statusBar()
                if status_bar:
                    status_bar.setToolTip(f"Tried URLs: {', '.join(tried_urls)}")

    def __init__(self):
        """Initialize the main window."""
        super().__init__()

        # Initialize logging
        self.logger = logging.getLogger(__name__)

        # Initialize settings and theme manager
        self.settings_manager = SettingsManager()
        self.settings = self.settings_manager.settings
        self.theme_manager = self.settings_manager.theme_manager

        # Initialize core components
        self.specs_collector = None
        self.ai_client = None
        self.prompt_engineer = None
        self.security_manager = None
        self.system_data_manager = None
        self.responsive_system_info = None

        # Initialize UI state
        self._analysis_running = False
        self._cancelling = False
        self._closing = False
        self._shutdown_flushed = False
        self.selected_images = []
        self.system_specs = {}
        self.analysis_results = {}

        # Initialize fallback model tracking
        self._active_fallback_model: Optional[str] = None

        # Initialize background workers
        self._specs_worker: Optional[QThread] = None  # type: ignore

        # Setup UI
        self._setup_ui()
        self._setup_connections()
        self._load_settings()

        # Initialize components
        self._initialize_components()
        self.theme_manager._apply_theme()

        self.logger.info("Win Sayver GUI initialized successfully")

    def _setup_ui(self) -> None:
        """Setup the main user interface."""
        try:
            # Set window properties
            self.setWindowTitle("Win Sayver")
            self.setMinimumSize(1000, 700)  # Reduced minimum size for better responsiveness
            self.resize(1200, 800)

            icon = app_icon()
            if not icon.isNull():
                self.setWindowIcon(icon)

            # Create central widget
            central_widget = QWidget()  # type: ignore
            self.setCentralWidget(central_widget)

            # Create main layout
            main_layout = QVBoxLayout(central_widget)  # type: ignore
            main_layout.setContentsMargins(10, 10, 10, 10)
            main_layout.setSpacing(10)

            # Create header section
            header_widget = self._create_header_section()
            main_layout.addWidget(header_widget)

            # Create main content area with tabs
            content_widget = self._create_content_section()
            main_layout.addWidget(content_widget, 1)  # Stretch factor 1

            # Create status bar
            self.statusBar().showMessage("Ready - Welcome to Win Sayver")  # type: ignore

            # Create menu bar
            self._create_menu_bar()

            self.logger.debug("UI setup completed successfully")

        except Exception as e:
            self.logger.error(f"Failed to setup UI: {e}")
            raise GUIError(f"UI setup failed: {e}")

    def _create_header_section(self) -> QWidget:
        """Create the header section with title and quick actions."""
        header_widget = QFrame()  # type: ignore
        header_widget.setFrameStyle(QFrame.Shape.StyledPanel)  # type: ignore
        # Remove fixed maximum height to make it responsive
        # header_widget.setMaximumHeight(80)

        header_layout = QHBoxLayout(header_widget)  # type: ignore
        header_layout.setContentsMargins(15, 10, 15, 10)
        header_layout.setSpacing(10)  # Add spacing between elements

        # Title and description
        title_layout = QVBoxLayout()  # type: ignore
        title_layout.setSpacing(2)  # Reduce spacing between title and subtitle

        title_label = QLabel("Win Sayver")  # type: ignore
        title_font = QFont()  # type: ignore
        title_font.setPointSize(16)  # Slightly smaller for better responsiveness
        title_font.setBold(True)
        title_label.setFont(title_font)
        # The app-wide stylesheet sets QWidget font-size, which overrides setFont().
        title_label.setStyleSheet("font-size: 20px; font-weight: 700;")

        subtitle_label = QLabel(APP_SUBTITLE)  # type: ignore
        subtitle_font = QFont()  # type: ignore
        subtitle_font.setPointSize(9)  # Smaller subtitle for better fit
        subtitle_label.setFont(subtitle_font)
        pass  # Shared application theme owns this surface.

        title_layout.addWidget(title_label)
        title_layout.addWidget(subtitle_label)
        title_layout.addStretch()

        header_layout.addLayout(title_layout)
        header_layout.addStretch()

        # Quick action buttons
        self.collect_specs_btn = QPushButton(COLLECT_ACTION_TEXT)  # type: ignore
        self.collect_specs_btn.setMinimumHeight(32)  # Slightly smaller minimum height
        self.collect_specs_btn.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)  # type: ignore
        self.collect_specs_btn.setToolTip(f"Collect information about this PC ({COLLECT_SHORTCUT})")

        self.analyze_btn = QPushButton("Start analysis")  # type: ignore
        self.analyze_btn.setMinimumHeight(32)  # Slightly smaller minimum height
        self.analyze_btn.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)  # type: ignore
        self.analyze_btn.setEnabled(False)  # Disabled until images/text provided
        self.analyze_btn.setToolTip("Analyze the problem with your system info (Ctrl+Enter)")

        header_layout.addWidget(self.collect_specs_btn)
        header_layout.addWidget(self.analyze_btn)
        self.cancel_btn = QPushButton("Cancel analysis")
        self.cancel_btn.setMinimumHeight(36)
        self.cancel_btn.setVisible(False)
        self.cancel_btn.clicked.connect(self.cancel_analysis)
        header_layout.addWidget(self.cancel_btn)

        return header_widget

    def _create_content_section(self) -> QWidget:
        """Create the main content area with tabs."""
        # Create tab widget
        self.tab_widget = QTabWidget()  # type: ignore
        self.tab_widget.setTabPosition(QTabWidget.TabPosition.North)  # type: ignore
        # Make tab widget responsive
        self.tab_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)  # type: ignore

        # Tab 1: Analysis Setup
        setup_tab = self._create_analysis_setup_tab()
        setup_scroll = QScrollArea()
        self.setup_scroll = setup_scroll
        setup_scroll.setWidgetResizable(True)
        setup_scroll.setFrameShape(QFrame.Shape.NoFrame)
        setup_scroll.setWidget(setup_tab)
        self.tab_widget.addTab(setup_scroll, "Analysis Setup")

        # Tab 2: System Information
        system_tab = self._create_system_info_tab()
        self.tab_widget.addTab(system_tab, "System Info")

        # Tab 3: Results & Solutions
        results_tab = self._create_results_tab()
        self.tab_widget.addTab(results_tab, "Results")

        # Tab 4: Settings
        settings_tab = self._create_settings_tab()
        self.tab_widget.addTab(settings_tab, "Settings")

        return self.tab_widget

    def _create_analysis_setup_tab(self) -> QWidget:
        """Create the analysis setup tab."""
        tab_widget = QWidget()
        layout = QVBoxLayout(tab_widget)
        layout.setContentsMargins(12, 8, 12, 12)
        layout.setSpacing(10)
        # Make layout responsive
        layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)  # type: ignore

        # Image selection section with professional drag & drop
        image_group = QGroupBox("Error Screenshots")  # type: ignore
        image_layout = QVBoxLayout(image_group)  # type: ignore

        # Professional multi-image drop area
        self.image_drop_area = MultiImageDropArea()
        self.image_drop_area.images_added.connect(self._on_images_added)
        self.image_drop_area.images_removed.connect(self._on_images_removed)
        self.image_drop_area.selection_changed.connect(self._on_image_selection_changed)

        image_layout.addWidget(self.image_drop_area)
        # The screenshot group only takes the room its content needs; the
        # thumbnail gallery is hidden until images are added (see
        # _sync_image_gallery), so an empty group does not reserve a blank block.
        image_group.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)  # type: ignore
        self.image_group = image_group
        layout.addWidget(image_group, 0)
        self._sync_image_gallery()

        # Error description section
        description_group = QGroupBox("Error Description")  # type: ignore
        description_layout = QVBoxLayout(description_group)  # type: ignore

        # Error description text editor
        self.error_description = QTextEdit()  # type: ignore
        self.error_description.setAccessibleName("Error description")
        self.error_description.setMinimumHeight(110)  # Grows with the window; keeps progress in view
        self.error_description.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)  # type: ignore
        self.error_description.setPlaceholderText(
            "Describe the error you're experiencing:\n"
            "• What were you doing when the error occurred?\n"
            "• What error message did you see?\n"
            "• What application or system component was affected?\n"
            "• Any other relevant details..."
        )
        description_layout.addWidget(self.error_description)

        layout.addWidget(description_group, 1)

        # Enhanced progress section with intelligent feedback
        progress_group = QGroupBox("Analysis Progress")  # type: ignore
        progress_group.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)  # type: ignore
        self.progress_group = progress_group
        progress_layout = QVBoxLayout(progress_group)  # type: ignore

        # Smart progress bar with model awareness
        self.progress_bar = QProgressBar()  # type: ignore
        self.progress_bar.setVisible(False)
        self.progress_bar.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)  # type: ignore

        # Enhanced progress label with timing
        self.progress_label = QLabel("Ready to analyze")  # type: ignore
        self.progress_label.setWordWrap(True)
        self.progress_label.setAccessibleName("Analysis status")

        # Model status and timing info
        status_layout = QHBoxLayout()  # type: ignore

        self.model_status_label = QLabel("")  # type: ignore
        pass  # Shared application theme owns this surface.
        status_layout.addWidget(self.model_status_label)

        status_layout.addStretch()

        self.timing_info_label = QLabel("")  # type: ignore
        pass  # Shared application theme owns this surface.
        status_layout.addWidget(self.timing_info_label)

        progress_layout.addWidget(self.progress_label)
        progress_layout.addWidget(self.progress_bar)
        progress_layout.addLayout(status_layout)

        layout.addWidget(progress_group, 0)

        return tab_widget

    def _sync_image_gallery(self) -> None:
        """Show the thumbnail gallery only when there are images to show."""
        drop_area = getattr(self, "image_drop_area", None)
        gallery = getattr(drop_area, "gallery_scroll", None)
        if gallery is None:
            return
        has_images = bool(drop_area.get_selected_images())
        if gallery.isHidden() == has_images:
            gallery.setVisible(has_images)
        image_group = getattr(self, "image_group", None)
        if image_group is not None:
            policy = QSizePolicy.Policy.Preferred if has_images else QSizePolicy.Policy.Maximum  # type: ignore
            image_group.setSizePolicy(QSizePolicy.Policy.Preferred, policy)  # type: ignore

    def _scroll_progress_into_view(self) -> None:
        """Bring the Analysis Progress section into view on the setup tab."""
        scroll = getattr(self, "setup_scroll", None)
        group = getattr(self, "progress_group", None)
        if scroll is not None and group is not None:
            scroll.ensureWidgetVisible(group, 0, 10)

    def _create_system_info_tab(self) -> QWidget:
        """Create the system information tab with modern responsive design."""
        tab_widget = QWidget()
        layout = QVBoxLayout(tab_widget)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        # Make layout responsive
        layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)  # type: ignore

        # Create responsive system info widget
        self.responsive_system_info = ResponsiveSystemInfoWidget()
        # Make system info widget responsive
        self.responsive_system_info.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)  # type: ignore

        # Connect signals
        self.responsive_system_info.refresh_requested.connect(self.collect_system_specs)

        # Add to layout
        layout.addWidget(self.responsive_system_info)

        return tab_widget

    def _create_results_tab(self) -> QWidget:
        """Create the results and solutions tab."""
        tab_widget = QWidget()
        layout = QVBoxLayout(tab_widget)
        layout.setContentsMargins(15, 15, 15, 15)
        # Make layout responsive
        layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)  # type: ignore

        # Results display - Use custom QTextBrowser subclass for better URL handling
        self.results_text = CustomQTextBrowser()  # type: ignore
        self.results_text.setReadOnly(True)
        self.results_text.setAcceptRichText(True)  # Enable HTML formatting
        self.results_text.setOpenExternalLinks(False)  # Disable default external links to handle custom URLs
        # Make results text responsive
        self.results_text.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)  # type: ignore

        # Additional protection: disconnect any default URL handling like in test
        try:
            self.results_text.sourceChanged.disconnect()
        except:
            pass  # No connections to disconnect

        # Connect custom URL handler for Windows settings URLs
        self.results_text.anchorClicked.connect(self._handle_url_click)

        from PyQt6.QtWidgets import QStackedWidget

        self.results_empty_state = self._create_results_empty_state()
        self.results_stack = QStackedWidget()
        self.results_stack.addWidget(self.results_empty_state)
        self.results_stack.addWidget(self.results_text)
        self.results_text.textChanged.connect(self._sync_results_empty_state)
        self._sync_results_empty_state()

        layout.addWidget(self.results_stack)

        return tab_widget

    def _create_results_empty_state(self) -> QWidget:
        """Plain-text guidance shown on the Results tab until there is a result."""
        empty = QWidget()
        outer = QVBoxLayout(empty)
        outer.setContentsMargins(40, 40, 40, 40)
        outer.addStretch()

        row = QHBoxLayout()
        row.addStretch()
        block = QWidget()
        block.setMaximumWidth(560)
        block_layout = QVBoxLayout(block)
        block_layout.setContentsMargins(0, 0, 0, 0)
        block_layout.setSpacing(12)

        title = QLabel("No results yet")
        # Same heading treatment as the System Info empty state.
        title.setStyleSheet("font-size: 18px; font-weight: 600;")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)

        steps = QLabel(
            "To get a diagnosis:\n"
            f"1. Select {COLLECT_ACTION_TEXT} so the analysis knows this PC.\n"
            "2. On the Analysis Setup tab, describe the problem or add a screenshot of the error.\n"
            "3. Select Start analysis."
        )
        steps.setWordWrap(True)

        outcome = QLabel(
            "Your results will appear here: the likely cause, suggested steps with their "
            "risk level, and the sources the analysis used."
        )
        outcome.setWordWrap(True)
        outcome.setProperty("role", "secondary")

        for label in (steps, outcome):
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        block_layout.addWidget(title)
        block_layout.addWidget(steps)
        block_layout.addWidget(outcome)
        row.addWidget(block, 1)
        row.addStretch()
        outer.addLayout(row)
        outer.addStretch()

        self.results_empty_title = title
        self.results_empty_steps = steps
        self.results_empty_outcome = outcome
        return empty

    def _sync_results_empty_state(self) -> None:
        """Show the guidance when there is no result text, the results otherwise."""
        stack = getattr(self, "results_stack", None)
        if stack is None:
            return
        has_results = not self.results_text.document().isEmpty()
        stack.setCurrentWidget(self.results_text if has_results else self.results_empty_state)

    def _create_settings_tab(self) -> QWidget:
        """Create the settings tab with functional AI and theme controls."""
        tab_widget = QWidget()  # type: ignore
        
        # Create scroll area for settings content
        scroll_area = QScrollArea()  # type: ignore
        scroll_area.setWidgetResizable(True)
        scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)  # type: ignore
        scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)  # type: ignore
        scroll_area.setFrameShape(QFrame.Shape.NoFrame)  # type: ignore
        
        # Create container widget for scroll area content
        content_widget = QWidget()  # type: ignore
        layout = QVBoxLayout(content_widget)  # type: ignore
        layout.setContentsMargins(15, 15, 15, 15)
        layout.setSpacing(15)
        # Make layout responsive
        layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)  # type: ignore

        # Import and use AI configuration panel
        try:
            from ai_config_panel import AIConfigurationPanel

            # AI Configuration Panel (replaces static labels)
            self.ai_config_panel = AIConfigurationPanel()
            self.ai_config_panel.configuration_changed.connect(self._on_ai_config_changed)
            self.ai_config_panel.configuration_saved.connect(self._on_ai_config_saved)  # Connect new signal
            # Make AI config panel responsive
            self.ai_config_panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)  # type: ignore
            layout.addWidget(self.ai_config_panel)

        except ImportError as e:
            self.logger.warning(f"Could not import AIConfigurationPanel: {e}")
            # Fallback to basic AI configuration
            ai_group = QGroupBox("AI Configuration")  # type: ignore
            ai_layout = QGridLayout(ai_group)  # type: ignore

            # API Key setting
            ai_layout.addWidget(QLabel("API Key:"), 0, 0)  # type: ignore
            self.api_key_label = QLabel("Not configured")  # type: ignore
            pass  # Shared application theme owns this surface.
            ai_layout.addWidget(self.api_key_label, 0, 1)

            self.set_api_key_btn = QPushButton("Set API Key")  # type: ignore
            ai_layout.addWidget(self.set_api_key_btn, 0, 2)

            layout.addWidget(ai_group)

        # Theme Configuration (replaces static label)
        theme_group = QGroupBox("Theme Settings")  # type: ignore
        theme_layout = QFormLayout(theme_group)  # type: ignore

        # Theme selection dropdown
        self.theme_combo = QComboBox()  # type: ignore
        self.theme_combo.setFocusPolicy(Qt.FocusPolicy.StrongFocus)  # Prevent wheel events when not focused
        self.theme_combo.addItem("Light Theme", "light")
        self.theme_combo.addItem("Dark Theme", "dark")
        self.theme_combo.addItem("System Default", "system")
        self.theme_combo.currentTextChanged.connect(self._on_theme_changed)
        theme_layout.addRow("Theme:", self.theme_combo)

        # Theme status label
        self.theme_status_label = QLabel("Current theme: System Default")  # type: ignore
        pass  # Shared application theme owns this surface.
        theme_layout.addRow("", self.theme_status_label)

        layout.addWidget(theme_group)

        # Load current theme selection
        self._load_theme_selection()

        layout.addStretch()
        
        # Set content widget in scroll area
        scroll_area.setWidget(content_widget)
        
        # Create main layout for tab and add scroll area
        main_layout = QVBoxLayout(tab_widget)  # type: ignore
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.addWidget(scroll_area)

        return tab_widget

    def _create_menu_bar(self) -> None:
        """Create the application menu bar."""
        menubar = self.menuBar()

        # File menu
        file_menu = menubar.addMenu("&File")  # type: ignore

        # Open images action
        open_action = QAction("&Open Images...", self)  # type: ignore
        open_action.setShortcut("Ctrl+O")
        open_action.setToolTip("Open error screenshot images")
        open_action.triggered.connect(self._select_images_dialog)
        file_menu.addAction(open_action)  # type: ignore

        file_menu.addSeparator()  # type: ignore

        # Exit action
        exit_action = QAction("E&xit", self)  # type: ignore
        exit_action.setShortcut("Ctrl+Q")
        exit_action.triggered.connect(self._on_exit)
        file_menu.addAction(exit_action)  # type: ignore

        # Tools menu
        tools_menu = menubar.addMenu("&Tools")  # type: ignore

        # Collect specs action
        collect_action = QAction("&Collect system info", self)  # type: ignore
        collect_action.setShortcut(COLLECT_SHORTCUT)
        collect_action.triggered.connect(self.collect_system_specs)
        tools_menu.addAction(collect_action)  # type: ignore
        self.collect_action = collect_action

        # Analyze action
        analyze_action = QAction("&Start analysis", self)  # type: ignore
        analyze_action.setShortcuts(list(ANALYZE_SHORTCUTS))
        analyze_action.triggered.connect(self.start_analysis)
        tools_menu.addAction(analyze_action)  # type: ignore
        self.analyze_action = analyze_action

        # Help menu
        help_menu = menubar.addMenu("&Help")  # type: ignore

        # About action
        about_action = QAction("&About Win Sayver", self)  # type: ignore
        about_action.triggered.connect(self.show_about)
        help_menu.addAction(about_action)  # type: ignore

    def _setup_connections(self) -> None:
        """Setup signal-slot connections."""
        # Button connections
        self.collect_specs_btn.clicked.connect(self.collect_system_specs)
        self.analyze_btn.clicked.connect(self.start_analysis)

        # Only connect API key button if it exists (fallback mode)
        if hasattr(self, "set_api_key_btn"):
            self.set_api_key_btn.clicked.connect(self.set_api_key)

        # Text change connections
        self.error_description.textChanged.connect(self.update_analysis_ready_state)

        # Connect AI config panel signals if it exists
        if hasattr(self, "ai_config_panel"):
            # The configuration_changed signal is already connected in _create_settings_tab
            # Also connect for fallback model tracking
            # Connected once when the panel is constructed.
            pass

        # Connect theme combo if it exists
        if hasattr(self, "theme_combo"):
            # The currentTextChanged signal is already connected in _create_settings_tab
            pass

    def _on_ai_config_changed(self, config) -> None:
        self._active_fallback_model = None
        self.update_analysis_ready_state()


    def _on_ai_config_saved(self, api_key: str) -> None:
        self._update_api_key_status()
        self.update_analysis_ready_state()
        if not self._closing:
            self.statusBar().showMessage("Analysis preferences saved. Use Test connection to verify service access.")


    def _on_exit(self) -> None:
        """Handle exit action from menu."""
        self.close()

    def _on_theme_changed(self, theme_text: str) -> None:
        """Handle theme selection change."""
        try:
            # Get theme mode from combo box data
            theme_data = self.theme_combo.currentData()

            if hasattr(self, "settings_manager") and self.settings_manager:
                # Map theme data to ThemeMode
                from theme_manager import ThemeMode

                theme_map = {"light": ThemeMode.LIGHT, "dark": ThemeMode.DARK, "system": ThemeMode.SYSTEM}

                theme_mode = theme_map.get(theme_data, ThemeMode.SYSTEM)

                # Apply theme through settings manager
                self.settings_manager.theme_manager.set_theme(theme_mode)

                # Update status label
                theme_name = self.settings_manager.theme_manager.get_theme_name(theme_mode)
                self.theme_status_label.setText(f"Current theme: {theme_name}")

                self.logger.info(f"Theme changed to: {theme_name}")
                self.statusBar().showMessage(f"Theme changed to {theme_name}")  # type: ignore

        except Exception as e:
            self.logger.error(f"Failed to change theme: {e}")

    def _load_theme_selection(self) -> None:
        """Load and set current theme selection in the combo box."""
        try:
            if hasattr(self, "settings_manager") and self.settings_manager:
                current_theme = self.settings_manager.theme_manager.get_current_theme()

                # Map ThemeMode to combo box data
                theme_map = {"LIGHT": "light", "DARK": "dark", "SYSTEM": "system"}

                theme_data = theme_map.get(current_theme.name, "system")

                # Set combo box selection
                for i in range(self.theme_combo.count()):
                    if self.theme_combo.itemData(i) == theme_data:
                        self.theme_combo.setCurrentIndex(i)
                        break

                # Update status label
                theme_name = self.settings_manager.theme_manager.get_theme_name(current_theme)
                if hasattr(self, "theme_status_label"):
                    self.theme_status_label.setText(f"Current theme: {theme_name}")

        except Exception as e:
            self.logger.warning(f"Failed to load theme selection: {e}")

    def _initialize_components(self) -> None:
        """Initialize core Win Sayver components."""
        try:
            # Initialize security manager first
            self.security_manager = SecurityManager()

            # Initialize settings manager with theme support
            from theme_manager import SettingsManager

            # Reuse the existing settings/theme manager.

            # Initialize system data manager
            self.system_data_manager = SystemDataManager()

            # Initialize system specs collector
            self.specs_collector = SystemSpecsCollector()

            # Try to load existing system specs
            self._load_existing_system_specs()

            # Initialize prompt engineer
            self.prompt_engineer = PromptEngineer()

            # Initialize AI client if API key is available
            self._initialize_ai_client()

            # Update API key status in UI
            self._update_api_key_status()

            self.logger.debug("Core components initialized successfully")

        except Exception as e:
            self.logger.error(f"Failed to initialize components: {e}")
            self.statusBar().showMessage(f"Component initialization failed: {e}")  # type: ignore

    def _load_settings(self) -> None:
        geometry = self.settings.value("geometry")
        if geometry:
            self.restoreGeometry(geometry)
        state = self.settings.value("windowState")
        if state:
            self.restoreState(state)
        if hasattr(self, "ai_config_panel") and not (Path.home() / ".winsayver" / "ai_config.json").exists():
            config = self.ai_config_panel.get_configuration()
            config = replace(config,
                model=self.settings.value("ai/model", config.model),
                thinking_budget=str(self.settings.value("ai/thinking_budget", config.thinking_budget)),
                performance_mode=self.settings.value("ai/performance_mode", config.performance_mode),
                enable_streaming=self.settings.value("ai/enable_streaming", config.enable_streaming, type=bool),
                timeout_seconds=self.settings.value("ai/timeout_seconds", config.timeout_seconds, type=int),
                max_retries=self.settings.value("ai/max_retries", config.max_retries, type=int))
            self.ai_config_panel.set_configuration(config)


    def _save_settings(self) -> None:
        """Save application settings including theme and AI configuration."""
        try:
            self.settings.setValue("geometry", self.saveGeometry())  # type: ignore
            self.settings.setValue("windowState", self.saveState())  # type: ignore

            # Save theme settings through settings manager
            if hasattr(self, "settings_manager") and self.settings_manager:
                self.settings_manager.sync()

            # Save AI configuration if available
            if hasattr(self, "ai_config_panel"):
                try:
                    config = self.ai_config_panel.get_configuration()
                    # Save non-sensitive settings
                    self.settings.setValue("ai/model", config.model)  # type: ignore
                    self.settings.setValue("ai/thinking_budget", config.thinking_budget)  # type: ignore
                    self.settings.setValue("ai/performance_mode", config.performance_mode)  # type: ignore
                    self.settings.setValue("ai/enable_streaming", config.enable_streaming)  # type: ignore
                    self.settings.setValue("ai/timeout_seconds", config.timeout_seconds)  # type: ignore
                    self.settings.setValue("ai/max_retries", config.max_retries)  # type: ignore
                except Exception as e:
                    self.logger.warning(f"Failed to save AI configuration: {e}")

            # Save active fallback model if set
            if hasattr(self, "_active_fallback_model") and self._active_fallback_model:
                self.settings.setValue("ai/active_fallback_model", self._active_fallback_model)  # type: ignore
                self.logger.info(f"Saved active fallback model: {self._active_fallback_model}")
            else:
                # Clear any previously saved fallback
                self.settings.remove("ai/active_fallback_model")  # type: ignore

            self.logger.debug("Settings saved successfully")

        except Exception as e:
            self.logger.warning(f"Failed to save settings: {e}")

    def _on_images_added(self, file_paths: List[str]) -> None:
        """Handle images added to the drop area."""
        self.logger.info(f"Added {len(file_paths)} images")
        self.statusBar().showMessage(f"Added {len(file_paths)} images")  # type: ignore
        self._sync_image_gallery()
        self.update_analysis_ready_state()

    def _on_images_removed(self, file_paths: List[str]) -> None:
        """Handle images removed from the drop area."""
        self.logger.info(f"Removed {len(file_paths)} images")
        self.statusBar().showMessage(f"Removed {len(file_paths)} images")  # type: ignore
        self._sync_image_gallery()
        self.update_analysis_ready_state()

    def _on_image_selection_changed(self, count: int) -> None:
        """Handle image selection count change."""
        if count > 0:
            self.statusBar().showMessage(f"{count} images selected")  # type: ignore
        else:
            self.statusBar().showMessage("No images selected")  # type: ignore
        self._sync_image_gallery()
        self.update_analysis_ready_state()

    def collect_system_specs(self) -> None:
        """Collect current system specifications in background thread."""
        try:
            if self._analysis_running or self._closing:
                return
            # Check if already collecting
            if hasattr(self, "_specs_worker") and self._specs_worker and self._specs_worker.isRunning():
                self.logger.warning("System specs collection already in progress")
                return

            # Start background collection
            self._start_specs_collection()

        except Exception as e:
            self.logger.error(f"Failed to start system specs collection: {e}")
            QMessageBox.critical(self, "Error", f"Failed to start collecting system info: {e}")  # type: ignore

    def _start_specs_collection(self) -> None:
        """Start background system specs collection."""
        try:
            # Disable the button and show progress
            self.collect_specs_btn.setEnabled(False)
            self.collect_specs_btn.setText("Collecting...")
            self.statusBar().showMessage("Starting system analysis...")  # type: ignore

            # Show progress in the Analysis Setup tab if not already visible
            if hasattr(self, "progress_label"):
                self.progress_label.setText("Collecting system information...")

            # Create and configure worker thread
            self._specs_worker = SystemSpecsWorker(self.specs_collector)

            # Connect signals
            self._specs_worker.specs_collected.connect(self._on_specs_collected)
            self._specs_worker.collection_failed.connect(self._on_specs_collection_failed)
            self._specs_worker.progress_updated.connect(self._on_specs_progress_updated)
            self._specs_worker.finished.connect(self._on_specs_worker_finished)

            # Start the worker
            self._specs_worker.start()

        except Exception as e:
            self.logger.error(f"Failed to start specs worker: {e}")
            self._reset_specs_collection_ui()
            raise

    def _on_specs_collected(self, system_specs: Dict[str, Any]) -> None:
        """Handle successful system specs collection."""
        try:
            self.system_specs = system_specs

            # Save to persistent storage
            if self.system_data_manager:
                # Calculate collection duration from worker
                collection_duration = None
                if hasattr(self._specs_worker, "collection_duration"):
                    collection_duration = getattr(self._specs_worker, "collection_duration", None)

                success = self.system_data_manager.save_system_specs(
                    system_specs, collection_duration=collection_duration, collection_method="manual"
                )

                if success:
                    self.logger.info("System specs saved to persistent storage")
                else:
                    self.logger.warning("Failed to save system specs to storage")

            # Display in responsive system info widget
            if self.responsive_system_info:
                self.responsive_system_info.update_system_data(system_specs)

            # Update analysis ready state
            self.update_analysis_ready_state()

            self.logger.info("System specs collected successfully via background thread")

        except Exception as e:
            self.logger.error(f"Error processing collected specs: {e}")

    def _on_specs_collection_failed(self, error_message: str) -> None:
        self.logger.error("System information collection failed")
        if not self._closing:
            self.progress_label.setText("System information could not be collected. Try Collect system info again.")
            self.statusBar().showMessage("Collection failed; retry or check Windows permissions.")


    def _on_specs_progress_updated(self, progress_message: str) -> None:
        """Handle progress updates from specs collection."""
        self.statusBar().showMessage(progress_message)  # type: ignore

    def _on_specs_worker_finished(self) -> None:
        self._reset_specs_collection_ui()


    def _reset_specs_collection_ui(self) -> None:
        self.collect_specs_btn.setEnabled(not self._analysis_running and not self._closing)
        self.collect_specs_btn.setText(COLLECT_ACTION_TEXT)
        self.update_analysis_ready_state()


    def start_analysis(self) -> None:
        """Snapshot inputs and launch exactly one analysis, without paid probes."""
        if self._analysis_running or self._closing:
            return
        images = self.image_drop_area.get_selected_images()
        description = self.error_description.toPlainText().strip()
        if not images and not description:
            self.progress_label.setText("Add an error description or a screenshot to continue.")
            self.error_description.setFocus()
            return
        if len(description) > 20000:
            self.progress_label.setText("The description is too long. Keep it under 20,000 characters.")
            return
        if not self.system_specs or self.system_specs.get("error"):
            self.progress_label.setText("Collect system information before starting analysis.")
            return
        try:
            self._start_real_ai_analysis()
        except Exception:
            self.logger.exception("Unable to start analysis")
            self._analysis_running = False
            self._analysis_complete_with_error("Analysis could not start. Review your settings and try again.")


    def _test_ai_connection_before_analysis(self) -> None:
        """Compatibility entry: analysis itself reports connection errors."""
        self._start_real_ai_analysis()


    def _on_connection_test_completed(self, success: bool, message: str, result_data: dict) -> None:
        """Handle completion of background AI connection test."""
        try:
            if success:
                # Connection successful, start real AI analysis
                self.progress_label.setText("Connection successful, starting analysis...")
                self._start_real_ai_analysis()
            else:
                # Connection failed
                self._reset_analysis_ui()
                error_type = result_data.get("error_type", "unknown")
                
                if error_type == "invalid_api_key":
                    QMessageBox.critical(
                        self, 
                        "Invalid API Key", 
                        "The API key you provided is invalid. Please check your API key and try again."
                    )
                    self.tab_widget.setCurrentIndex(3)  # Switch to settings tab
                elif error_type == "quota_exceeded":
                    QMessageBox.critical(
                        self, 
                        "Quota Exceeded", 
                        "Your API quota has been exceeded. Please wait for quota reset or get a new API key."
                    )
                else:
                    QMessageBox.critical(
                        self, 
                        "Connection Failed", 
                        f"Failed to connect to the AI service:\n\n{message}"
                    )
        except Exception as e:
            self.logger.error(f"Error handling connection test completion: {e}")
            self._reset_analysis_ui()
            QMessageBox.critical(self, "Error", f"Error handling connection test: {e}")

    def _start_real_ai_analysis(self) -> None:
        from copy import deepcopy
        from ai_config_panel import AIConfiguration
        from ai_workflow import AIAnalysisWorker, AnalysisRequest
        if self._analysis_running or self._closing:
            return
        if hasattr(self, "ai_config_panel"):
            config = replace(self.ai_config_panel.get_configuration())
        else:
            key = self.security_manager.retrieve_api_key() if self.security_manager else ""
            config = AIConfiguration(api_key=key or "")
        if not config.api_key:
            self.progress_label.setText("Add your Gemini API key in Settings, then try again.")
            self.tab_widget.setCurrentIndex(3)
            return
        request = AnalysisRequest(images=list(self.image_drop_area.get_selected_images()),
            error_description=self.error_description.toPlainText().strip(),
            system_specs=deepcopy(self.system_specs), ai_config=deepcopy(config))
        worker = AIAnalysisWorker(request)
        self.analysis_worker = worker
        self._analysis_running = True
        self._cancelling = False
        self.analyze_btn.setEnabled(False)
        self.analyze_btn.setText("Analyzing…")
        self.cancel_btn.setVisible(True)
        self.cancel_btn.setEnabled(True)
        self.collect_specs_btn.setEnabled(False)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self.progress_label.setText("Analyzing your description and system information…")
        self.model_status_label.setText(f"Model: {config.model}")
        self._scroll_progress_into_view()
        worker.analysis_completed.connect(self._on_analysis_completed)
        worker.analysis_error.connect(self._on_analysis_error)
        worker.progress_updated.connect(self._on_progress_updated)
        worker.step_completed.connect(self._on_step_completed)
        worker.token_usage_updated.connect(self._on_usage_updated)
        worker.finished.connect(self._on_analysis_finished)
        worker.start()

    def cancel_analysis(self) -> None:
        if not self._analysis_running:
            return
        self._cancelling = True
        self.cancel_btn.setEnabled(False)
        self.progress_label.setText("Cancelling… waiting for the current request to finish safely.")
        worker = getattr(self, "analysis_worker", None)
        if worker is not None:
            worker.stop()

    def _on_usage_updated(self, total: int, thinking: int, requests: int) -> None:
        self.timing_info_label.setText(f"{total:,} tokens · {requests} requests")

    def _on_analysis_finished(self) -> None:
        self._analysis_running = False
        self.collect_specs_btn.setEnabled(not self._closing)
        self.progress_bar.setVisible(False)
        self.cancel_btn.setVisible(False)
        self.analyze_btn.setText("Start analysis")
        if self._cancelling:
            self.progress_label.setText("Analysis cancelled. Your description and screenshots are still here.")
        self._cancelling = False
        self.update_analysis_ready_state()


    def _on_progress_updated(self, progress: int) -> None:
        """Handle progress updates."""
        self.progress_bar.setValue(progress)

    def _on_step_completed(self, step_name: str, success: bool, details: str) -> None:
        """Handle step completion updates."""
        if success:
            self.progress_label.setText(f"{step_name} completed")
        else:
            self.progress_label.setText(f"{step_name} failed: {details}")

    def _on_analysis_completed(self, result) -> None:
        if self._closing or self._cancelling:
            return
        self.analysis_results = result
        if not getattr(result, "success", False):
            self._analysis_complete_with_error(getattr(result, "error_message", "No usable diagnostic answer was returned. Try again."))
            return
        self.progress_label.setText("Analysis complete. Review the diagnosis and sources before applying changes.")
        formatted = self._format_markdown(self._format_ai_results(result))
        self.results_text.setHtml(f"<div style='white-space: pre-wrap;'>{formatted}</div>")
        self.tab_widget.setCurrentIndex(2)
        self.statusBar().showMessage(f"Analysis complete · model-reported confidence {result.confidence_score:.0%}")


    def _on_analysis_error(self, error_message: str) -> None:
        """Handle analysis errors."""
        self._analysis_complete_with_error(error_message)

    def _analysis_complete_with_error(self, error_message: str) -> None:
        if self._closing or self._cancelling:
            return
        self.progress_label.setText("Analysis failed. Your inputs are saved in this window; review the message and retry.")
        message = str(error_message)
        self.results_text.setPlainText(f"Analysis failed\n\n{message}\n\nYour description and screenshots have been kept. Check the model, API key and connection in Settings, then retry.")
        self.tab_widget.setCurrentIndex(2)
        self.statusBar().showMessage("Analysis failed")
        if not self._analysis_running:
            self._reset_analysis_ui()
            self.progress_label.setText("Analysis failed. Review the message, then retry.")


    def _format_ai_results(self, result) -> str:
        """Present supplied diagnostic evidence without canned certainty."""
        if not getattr(result, "success", False):
            return "Analysis failed\n\n" + str(getattr(result, "error_message", "No usable diagnostic answer was returned."))
        lines = ["DIAGNOSIS", str(result.problem_summary), "", f"Model-reported confidence: {result.confidence_score:.0%}", "", "SUGGESTED STEPS"]
        def render(value, depth=0):
            if isinstance(value, dict):
                return "\n".join(f"{str(key).replace('_', ' ').capitalize()}: {render(item, depth+1)}" for key, item in value.items() if item not in (None, "", []))
            if isinstance(value, list):
                return "\n".join("• " + render(item, depth+1) for item in value)
            return str(value)
        for index, solution in enumerate(result.solutions, 1):
            title = solution.get("title", f"Step {index}")
            lines.extend(["", f"{index}. **{title}**"])
            for key, value in solution.items():
                if key not in ("title", "step_number") and value not in (None, "", []):
                    lines.append(f"{key.replace('_', ' ').capitalize()}: {render(value)}")
        lines.extend(["", "RISK AND PRECAUTIONS", render(result.risk_assessment)])
        metadata = getattr(result, "metadata", {}) or {}
        if metadata.get("partial_result"):
            lines.extend(["", "Some inputs could not be analyzed. Review the missing information before applying these steps."])
        for note in metadata.get("notes", []):
            lines.extend(["", f"Note: {note} You can turn Google Search grounding off in Settings."])
        if metadata.get("prevention_tips"):
            lines.extend(["", "PREVENTION", render(metadata["prevention_tips"])])
        if metadata.get("when_to_seek_help"):
            lines.extend(["", "WHEN TO SEEK HELP", render(metadata["when_to_seek_help"])])
        sources = metadata.get("sources", [])
        if sources:
            lines.extend(["", "SOURCES"])
            for source in sources:
                url = source.get("uri", source.get("url", ""))
                if url:
                    lines.append(f"• [{source.get('title') or url}]({url})")
        usage = metadata.get("token_usage", {})
        if usage:
            lines.extend(["", "USAGE", render(usage)])
        if metadata.get("model_used"):
            lines.append("Model used: " + str(metadata["model_used"]))
        return "\n".join(lines)


    def _reset_analysis_ui(self) -> None:
        if self._analysis_running:
            return
        self.progress_bar.setVisible(False)
        self.cancel_btn.setVisible(False)
        self.analyze_btn.setText("Start analysis")
        self.update_analysis_ready_state()


    def update_analysis_ready_state(self) -> None:
        if not hasattr(self, "analyze_btn") or not hasattr(self, "image_drop_area"):
            return
        busy = self._analysis_running or self._closing
        has_content = bool(self.image_drop_area.get_selected_images()) or bool(self.error_description.toPlainText().strip())
        has_specs = bool(self.system_specs) and not self.system_specs.get("error")
        self.analyze_btn.setEnabled(bool(has_content and has_specs and not busy))
        if not busy:
            missing = []
            if not has_content:
                missing.append("an error description or screenshot")
            if not has_specs:
                missing.append("system information")
            self.statusBar().showMessage("Add " + " and ".join(missing) + " to continue." if missing else "Ready to analyze")


    def set_api_key(self) -> None:
        """Set the Google Gemini API key using the secure dialog."""
        try:
            # Get current API key if available
            current_key = None
            if self.security_manager and self.security_manager.has_api_key():
                current_key = self.security_manager.retrieve_api_key()

            # Show API key dialog
            dialog = APIKeyDialog(self, current_key)
            dialog.api_key_saved.connect(self._on_api_key_saved)

            # Execute dialog
            if dialog.exec():
                self.logger.info("API key configuration completed")

        except Exception as e:
            self.logger.error(f"Failed to show API key dialog: {e}")
            QMessageBox.critical(self, "Error", f"Failed to open API key configuration: {str(e)}")  # type: ignore

    def _load_existing_system_specs(self) -> None:
        """Load existing system specifications from persistent storage."""
        try:
            if not self.system_data_manager:
                return

            # needs_update() is also true when nothing was ever collected, so
            # look at the stored record first to tell "never" from "stale".
            specs_data = self.system_data_manager.load_latest_system_specs()
            if not specs_data:
                self.logger.debug("No existing system specs found")
                self.statusBar().showMessage(NO_SYSTEM_INFO_MESSAGE)  # type: ignore
                return

            metadata = specs_data.get("_metadata", {}) or {}
            last_updated = str(metadata.get("last_updated") or "")

            if self.system_data_manager.needs_update(threshold_days=STALE_DAYS):
                self.logger.info("System specs are older than the refresh threshold")
                when = f" from {last_updated[:10]}" if last_updated else ""
                self.statusBar().showMessage(  # type: ignore
                    f"Saved system info{when} is more than {STALE_DAYS} days old. "
                    f"Select {COLLECT_ACTION_TEXT} to refresh it."
                )
                return

            self.system_specs = specs_data

            # Display in responsive system info widget
            if self.responsive_system_info:
                self.responsive_system_info.update_system_data(specs_data)

            # Update analysis ready state
            self.update_analysis_ready_state()

            # Show load info
            self.statusBar().showMessage(f"Loaded system info from {last_updated[:10] or 'an earlier session'}")  # type: ignore

            self.logger.info("Loaded existing system specs from storage")

        except Exception as e:
            self.logger.error(f"Failed to load existing system specs: {e}")

    def _initialize_ai_client(self) -> None:
        """The analysis worker owns its connection; idle windows need none."""
        if self.ai_client is not None:
            self.ai_client.close()
        self.ai_client = None


    def _update_api_key_status(self) -> None:
        """Update API key status in the UI."""
        try:
            if not self.security_manager:
                return

            # Check if API key is available from either SecurityManager or AI config panel
            has_api_key = False
            
            # Check SecurityManager first
            if self.security_manager.has_api_key():
                has_api_key = True
            
            # If not found, check AI config panel
            elif hasattr(self, "ai_config_panel"):
                config = self.ai_config_panel.get_configuration()
                if config.api_key:
                    has_api_key = True

            # Only update if fallback UI elements exist (when AIConfigurationPanel is not available)
            if hasattr(self, "api_key_label") and hasattr(self, "set_api_key_btn"):
                if has_api_key:
                    self.api_key_label.setText("Configured")
                    pass  # Shared application theme owns this surface.
                    self.set_api_key_btn.setText("Update API Key")
                else:
                    self.api_key_label.setText("Not configured")
                    pass  # Shared application theme owns this surface.
                    self.set_api_key_btn.setText("Set API Key")
            # If AI config panel is available, it handles its own status updates

        except Exception as e:
            self.logger.error(f"Failed to update API key status: {e}")

    def _on_api_key_saved(self, api_key: str) -> None:
        if hasattr(self, "ai_config_panel"):
            self.ai_config_panel.api_key_widget.api_key_edit.setText(api_key)
        self._update_api_key_status()
        self.update_analysis_ready_state()
        self.statusBar().showMessage("API key saved. Use Test connection to verify service access.")


    def _select_images_dialog(self) -> None:
        """Open file dialog to select multiple images with comprehensive validation."""
        try:
            file_dialog = QFileDialog()  # type: ignore
            file_dialog.setFileMode(QFileDialog.FileMode.ExistingFiles)  # type: ignore
            file_dialog.setNameFilter("Image Files (*.png *.jpg *.jpeg *.gif *.bmp *.webp *.tiff *.tif)")
            file_dialog.setWindowTitle("Select Error Screenshot Images")

            if file_dialog.exec():
                selected_files = file_dialog.selectedFiles()
                if selected_files:
                    # Add through the drop area for comprehensive validation
                    self.image_drop_area.add_images(selected_files)

                    # Show validation results to user
                    try:
                        validation_summary = self.image_drop_area.get_validation_summary()
                        total = validation_summary.get("total_images", 0)
                        valid = validation_summary.get("valid_images", 0)
                        secure = validation_summary.get("secure_images", 0)
                        screenshot_likely = validation_summary.get("screenshot_likely", 0)
                        size_mb = validation_summary.get("total_size_mb", 0)

                        if valid < len(selected_files):
                            invalid_count = len(selected_files) - valid
                            QMessageBox.warning(  # type: ignore
                                self,
                                "Image Validation Results",
                                f"Validation Summary:\n"
                                f"• {valid} of {len(selected_files)} images added successfully\n"
                                f"• {invalid_count} images rejected due to validation issues\n"
                                f"• {secure} images passed security checks\n"
                                f"• {screenshot_likely} images appear to be screenshots\n"
                                f"• Total size: {size_mb:.1f} MB\n\n"
                                "Rejected files may have:\n"
                                "• Invalid format or corruption\n"
                                "• Security concerns (excessive size, suspicious metadata)\n"
                                "• Unsupported format or extensions",
                            )
                        elif total > 0:
                            QMessageBox.information(  # type: ignore
                                self,
                                "Images Added Successfully",
                                f"Successfully added {total} images:\n"
                                f"• {secure} images passed security validation\n"
                                f"• {screenshot_likely} appear to be screenshots\n"
                                f"• Total size: {size_mb:.1f} MB",
                            )

                    except Exception as e:
                        self.logger.warning(f"Could not generate validation summary: {e}")
                        # Fallback to simple success message
                        current_count = len(self.image_drop_area.get_selected_images())
                        self.statusBar().showMessage(f"Images processed - {current_count} total selected")  # type: ignore

        except Exception as e:
            self.logger.error(f"Failed to select images: {e}")
            QMessageBox.critical(self, "Error", f"Failed to open image selection dialog: {e}")  # type: ignore

    def _show_specs_history(self) -> None:
        """Show system specifications history dialog."""
        try:
            if not self.system_data_manager:
                QMessageBox.warning(self, "Error", "System data manager not initialized.")
                return

            history = self.system_data_manager.get_specs_history(limit=20)

            if not history:
                QMessageBox.information(self, "History", "No system specification history found.")
                return

            # Create history display dialog
            dialog = QDialog(self)
            dialog.setWindowTitle("System Specifications History")
            dialog.setModal(True)
            dialog.resize(600, 400)

            layout = QVBoxLayout(dialog)

            # History list
            from PyQt6.QtWidgets import QListWidget, QListWidgetItem

            history_list = QListWidget()

            for entry in history:
                timestamp = entry.get("timestamp", "Unknown")
                method = entry.get("collection_method", "auto")
                duration = entry.get("collection_duration")
                current = " (Current)" if entry.get("is_current") else ""

                duration_text = f" ({duration:.1f}s)" if duration else ""
                item_text = f"{timestamp} - {method.title()}{duration_text}{current}"

                item = QListWidgetItem(item_text)
                history_list.addItem(item)

            layout.addWidget(QLabel("Recent System Specification Collections:"))
            layout.addWidget(history_list)

            # Close button
            close_btn = QPushButton("Close")
            close_btn.clicked.connect(dialog.accept)
            layout.addWidget(close_btn)

            dialog.exec()

        except Exception as e:
            self.logger.error(f"Failed to show specs history: {e}")
            QMessageBox.critical(self, "Error", f"Failed to show history: {str(e)}")

    def _export_system_specs(self) -> None:
        """Export current system specifications to file."""
        try:
            if not self.system_specs:
                QMessageBox.warning(
                    self, "Export Error", "No system info to export. Select Collect system info first."
                )
                return

            from PyQt6.QtWidgets import QFileDialog

            file_path, _ = QFileDialog.getSaveFileName(
                self,
                "Export System Specifications",
                f"system_specs_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json",
                "JSON Files (*.json);;Text Files (*.txt)",
            )

            if file_path:
                if file_path.endswith(".json"):
                    with open(file_path, "w") as f:
                        json.dump(self.system_specs, f, indent=2, default=str)
                else:
                    # Text export
                    with open(file_path, "w") as f:
                        f.write("Win Sayver - System Specifications Export\n")
                        f.write("=" * 50 + "\n\n")
                        f.write(json.dumps(self.system_specs, indent=2, default=str))

                QMessageBox.information(self, "Export Successful", f"System specifications exported to:\n{file_path}")
                self.logger.info(f"System specs exported to {file_path}")

        except Exception as e:
            self.logger.error(f"Failed to export system specs: {e}")
            QMessageBox.critical(self, "Export Error", f"Failed to export specifications: {str(e)}")

    def _about_html(self) -> str:
        """Rich text for Help > About, with link colors that suit the current theme."""
        dark = self.palette().color(QPalette.ColorRole.Window).lightness() < 128
        link = "#90caf9" if dark else "#155a9c"
        style = f"color: {link}; text-decoration: underline;"
        return (
            f"<p><b>Win Sayver {__version__}</b></p>"
            f"<p>{APP_SUBTITLE}.<br>"
            "Collect local information, describe an issue and review sourced suggestions "
            "from Gemini.</p>"
            "<p>AI suggestions require review before applying system changes.</p>"
            "<p>Developed by Seif Elsayed and contributors. MIT License.<br>"
            f'<a href="{DEVELOPER_GITHUB_URL}" style="{style}">GitHub</a> | '
            f'<a href="{DEVELOPER_LINKEDIN_URL}" style="{style}">LinkedIn</a></p>'
        )

    def _create_about_box(self) -> QMessageBox:
        box = QMessageBox(self)
        box.setWindowTitle("About Win Sayver")
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setText(self._about_html())
        box.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        icon = self.windowIcon()
        if not icon.isNull():
            box.setIconPixmap(icon.pixmap(64, 64))
        for label in box.findChildren(QLabel):
            label.setOpenExternalLinks(True)
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        return box

    def show_about(self) -> None:
        box = self._create_about_box()
        self._about_box = box
        box.exec()


    def closeEvent(self, event) -> None:
        """Defer destruction until every owned worker has finished safely."""
        self._closing = True
        if not self._shutdown_flushed:
            self._shutdown_flushed = True
            if hasattr(self, "ai_config_panel"):
                panel = self.ai_config_panel
                panel.save_timer.stop()
                panel._save_configuration()
                key_widget = panel.api_key_widget
                if key_widget.save_timer.isActive():
                    key_widget.save_timer.stop()
                    key_widget._perform_save()
        workers = []
        owners = [self] + list(self.findChildren(QWidget))
        for owner in owners:
            for name in ("_specs_worker", "analysis_worker", "connection_test_worker", "connection_tester", "save_worker", "validation_worker", "catalog_worker"):
                worker = getattr(owner, name, None)
                if isinstance(worker, QThread) and worker not in workers:
                    workers.append(worker)
        active = [worker for worker in workers if worker.isRunning()]
        if active:
            for worker in active:
                if hasattr(worker, "stop"):
                    worker.stop()
                worker.requestInterruption()
            self.progress_label.setText("Closing safely… waiting for active work to finish.")
            self.setEnabled(False)
            event.ignore()
            QTimer.singleShot(100, self.close)
            return
        if self.ai_client and hasattr(self.ai_client, "close"):
            self.ai_client.close()
        if self.specs_collector:
            self.specs_collector.cleanup_resources()
        self._save_settings()
        event.accept()



def main():
    """Main application entry point."""
    if "--smoke-test" in sys.argv:
        from runtime_smoke import run
        report_index = sys.argv.index("--smoke-test") + 1
        return run(sys.argv[report_index] if report_index < len(sys.argv) else None)
    # Check PyQt6 availability
    if not PYQT6_AVAILABLE:
        print("PyQt6 is required for the GUI version.")
        print("Install with: pip install PyQt6")
        return 1

    # Setup logging
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(name)s - %(levelname)s - %(message)s")

    try:
        # Create application
        app = QApplication(sys.argv)  # type: ignore
        app.setApplicationName("Win Sayver")
        app.setApplicationVersion(__version__)
        app.setFont(QFont("Segoe UI", 10))
        app.setOrganizationName("Win Sayver Project")
        icon = app_icon()
        if not icon.isNull():
            app.setWindowIcon(icon)

        # Create and show main window
        window = WinSayverMainWindow()
        window.show()

        # Run application
        return app.exec()

    except Exception as e:
        print(f"Failed to start Win Sayver GUI: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())

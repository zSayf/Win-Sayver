#!/usr/bin/env python3
"""
Simple Theme Manager for Win Sayver GUI
======================================

Professional theme system with light/dark mode support.
Provides consistent visual appearance and user preferences management.
"""

import json
from enum import Enum
from pathlib import Path
from typing import Any, Dict, List, Optional

# PyQt6 availability check
try:
    from PyQt6.QtWidgets import QApplication

    PYQT6_AVAILABLE = True
except ImportError:
    PYQT6_AVAILABLE = False


class ThemeMode(Enum):
    """Theme mode enumeration."""

    LIGHT = "light"
    DARK = "dark"
    SYSTEM = "system"


# Theme colors used by the shared rules below. Contrast ratios (WCAG 2.x):
#   light: text #172033 on #ffffff 16.3:1; link #155a9c on #ffffff 7.1:1, on #f7f8fa 6.6:1;
#          button focus: ring #172033 vs page 15.3-16.3:1, vs focused fill #3772b8 3.3:1,
#          white text on #3772b8 4.9:1 (danger: ring vs #d13434 3.3:1, text 4.9:1);
#          other focus borders #155a9c vs #ffffff 7.1:1, vs tab background #f7f8fa 6.6:1;
#          drop zone border #64748b on #f7f8fa 4.48:1 (non-text, needs 3:1), text #475569 on #f7f8fa 7.1:1.
#   dark:  link #90caf9 on #1f2937 8.4:1, on #111827 10.1:1;
#          button focus: ring #ffffff vs page 14.7-17.7:1, vs focused fill #4794cc 3.3:1,
#          text #102135 on #4794cc 4.9:1 (danger: ring vs #f25349 3.4:1, text #111827 5.2:1);
#          other focus borders #90caf9 vs #1f2937 8.4:1, vs tab background #111827 10.1:1;
#          drop zone border #94a3b8 on #111827 6.9:1, text #cbd5e1 on #111827 12:1.
LIGHT_COLORS = {
    "text": "#172033",
    "secondary": "#475569",
    "surface": "#ffffff",
    "page": "#f7f8fa",
    "border": "#cbd5e1",
    "accent": "#155a9c",
    "on_accent": "#ffffff",
    "focus_ring": "#172033",
    "focus_fill": "#3772b8",
    "link": "#155a9c",
    "zone_border": "#64748b",
    "zone_active_bg": "#e8f1fb",
    "danger": "#b91c1c",
    "danger_hover": "#991b1b",
    "danger_focus_fill": "#d13434",
    "on_danger": "#ffffff",
    "error_bg": "#fef2f2",
    "error_text": "#b91c1c",
    "success": "#15803d",
}

DARK_COLORS = {
    "text": "#f3f4f6",
    "secondary": "#cbd5e1",
    "surface": "#1f2937",
    "page": "#111827",
    "border": "#475569",
    "accent": "#90caf9",
    "on_accent": "#102135",
    "focus_ring": "#ffffff",
    "focus_fill": "#4794cc",
    "link": "#90caf9",
    "zone_border": "#94a3b8",
    "zone_active_bg": "#1e3a5f",
    "danger": "#f87171",
    "danger_hover": "#fca5a5",
    "danger_focus_fill": "#f25349",
    "on_danger": "#111827",
    "error_bg": "#3b1d1d",
    "error_text": "#fca5a5",
    "success": "#86efac",
}


def _shared_rules(c: Dict[str, str]) -> str:
    """Rules that are identical in structure for both themes, filled with theme colors."""
    return (
        # Keyboard focus for buttons. Qt style sheets ignore outline/box-shadow on QPushButton and
        # one ring color cannot reach 3:1 against both the page and the button fill, so the
        # focused button gets a ring in the existing 2px border slot (same box, no layout shift)
        # plus a shifted fill that the ring contrasts with and that keeps text at >= 4.5:1.
        f"QPushButton:focus, QPushButton:focus:hover {{ border-color: {c['focus_ring']}; background: {c['focus_fill']}; }}\n"
        # Check boxes and radio buttons: a visible accent border around the whole control.
        f"QCheckBox, QRadioButton {{ border: 2px solid transparent; border-radius: 4px; padding: 2px; }}\n"
        f"QCheckBox:focus, QRadioButton:focus {{ border-color: {c['accent']}; }}\n"
        # Screenshot drop zone (image_widgets.MultiImageDropArea)
        f"QLabel#dropZone {{ color: {c['secondary']}; font-size: 14px; padding: 20px; border: 2px dashed {c['zone_border']}; border-radius: 8px; background: {c['page']}; }}\n"
        f"QLabel#dropZone[dragActive=\"true\"] {{ color: {c['accent']}; font-weight: 500; border-color: {c['accent']}; background: {c['zone_active_bg']}; }}\n"
        # Screenshot thumbnails (image_widgets.ImageThumbnail)
        f"QLabel#thumbnailImage {{ border: 1px solid {c['border']}; border-radius: 4px; background: {c['page']}; color: {c['secondary']}; }}\n"
        f"QLabel#thumbnailImage[state=\"error\"] {{ border-color: {c['error_text']}; background: {c['error_bg']}; color: {c['error_text']}; font-size: 12px; }}\n"
        f"QPushButton#thumbnailRemove {{ background: {c['danger']}; color: {c['on_danger']}; border: 2px solid transparent; border-radius: 10px; padding: 0; min-height: 0; min-width: 0; font-weight: bold; font-size: 12px; }}\n"
        f"QPushButton#thumbnailRemove:hover {{ background: {c['danger_hover']}; }}\n"
        f"QPushButton#thumbnailRemove:focus {{ background: {c['page']}; color: {c['danger']}; border: 2px solid {c['danger']}; padding: 0; }}\n"
        # Destructive buttons keep the shared focus ring (only fill/text are set here).
        f"QPushButton#dangerButton {{ background: {c['danger']}; color: {c['on_danger']}; }}\n"
        f"QPushButton#dangerButton:hover {{ background: {c['danger_hover']}; }}\n"
        f"QPushButton#dangerButton:focus, QPushButton#dangerButton:focus:hover {{ background: {c['danger_focus_fill']}; }}\n"
        # Status panels (api_key_dialog validation output)
        f"QTextEdit[state=\"success\"] {{ border: 1px solid {c['success']}; }}\n"
        f"QTextEdit[state=\"error\"] {{ border: 1px solid {c['error_text']}; }}\n"
        f"QFrame#infoPanel {{ border: 1px solid {c['border']}; border-radius: 4px; padding: 5px; }}\n"
    )


class SimpleThemeManager:
    """
    Simple theme manager for Win Sayver GUI.

    Provides light/dark mode switching and stylesheet management.
    """

    def __init__(self, settings=None):
        """
        Initialize the theme manager.

        Args:
            settings: QSettings instance for persistent storage (optional)
        """
        self.settings = settings
        self.current_theme = ThemeMode.LIGHT  # Changed from ThemeMode.SYSTEM to make light mode default

        # Define theme stylesheets
        self._stylesheets = {ThemeMode.LIGHT: self._get_light_stylesheet(), ThemeMode.DARK: self._get_dark_stylesheet()}

        # Load saved theme preference if settings available
        if self.settings:
            self._load_theme_settings()

    def _get_light_stylesheet(self) -> str:
        return 'QMainWindow, QDialog { background: #f7f8fa; color: #172033; }\nQWidget { background: #ffffff; color: #172033; font-family: "Segoe UI"; font-size: 13px; }\nQLabel { background: transparent; }\nQLabel[role="secondary"] { color: #475569; }\nQFrame, QScrollArea, QTabWidget::pane { background: #ffffff; border: none; }\nQGroupBox { background: #ffffff; border: 1px solid #cbd5e1; border-radius: 8px; margin-top: 12px; padding: 18px 12px 12px; }\nQGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 5px; color: #172033; font-weight: 600; }\nQPushButton { background: #155a9c; color: #ffffff; border: 2px solid transparent; border-radius: 6px; padding: 7px 12px; min-height: 20px; font-weight: 600; }\nQPushButton:hover { background: #104a82; }\nQPushButton:disabled { background: #cbd5e1; color: #475569; }\nQLineEdit, QTextEdit, QTextBrowser, QComboBox, QSpinBox { background: #ffffff; color: #172033; border: 1px solid #cbd5e1; border-radius: 5px; padding: 6px; selection-background-color: #155a9c; selection-color: #ffffff; }\nQLineEdit:focus, QTextEdit:focus, QTextBrowser:focus, QComboBox:focus, QSpinBox:focus { border: 2px solid #155a9c; }\nQComboBox QAbstractItemView { background: #ffffff; color: #172033; selection-background-color: #155a9c; selection-color: #ffffff; }\nQTabBar::tab { padding: 9px 16px; color: #475569; background: #f7f8fa; border-bottom: 2px solid transparent; }\nQTabBar::tab:selected { color: #155a9c; border-bottom-color: #155a9c; }\nQTabBar::tab:focus { border: 2px solid #155a9c; }\nQProgressBar { border: 1px solid #cbd5e1; border-radius: 4px; background: #f7f8fa; text-align: center; min-height: 16px; }\nQProgressBar::chunk { background: #155a9c; }\nQStatusBar, QMenuBar, QMenu { background: #ffffff; color: #172033; }\nQToolTip { background: #ffffff; color: #172033; border: 1px solid #cbd5e1; }\n' + _shared_rules(LIGHT_COLORS)

    def _get_dark_stylesheet(self) -> str:
        return 'QMainWindow, QDialog { background: #111827; color: #f3f4f6; }\nQWidget { background: #1f2937; color: #f3f4f6; font-family: "Segoe UI"; font-size: 13px; }\nQLabel { background: transparent; }\nQLabel[role="secondary"] { color: #cbd5e1; }\nQFrame, QScrollArea, QTabWidget::pane { background: #1f2937; border: none; }\nQGroupBox { background: #1f2937; border: 1px solid #475569; border-radius: 8px; margin-top: 12px; padding: 18px 12px 12px; }\nQGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 5px; color: #f3f4f6; font-weight: 600; }\nQPushButton { background: #90caf9; color: #102135; border: 2px solid transparent; border-radius: 6px; padding: 7px 12px; min-height: 20px; font-weight: 600; }\nQPushButton:hover { background: #bbdefb; }\nQPushButton:disabled { background: #475569; color: #cbd5e1; }\nQLineEdit, QTextEdit, QTextBrowser, QComboBox, QSpinBox { background: #1f2937; color: #f3f4f6; border: 1px solid #475569; border-radius: 5px; padding: 6px; selection-background-color: #90caf9; selection-color: #102135; }\nQLineEdit:focus, QTextEdit:focus, QTextBrowser:focus, QComboBox:focus, QSpinBox:focus { border: 2px solid #90caf9; }\nQComboBox QAbstractItemView { background: #1f2937; color: #f3f4f6; selection-background-color: #90caf9; selection-color: #102135; }\nQTabBar::tab { padding: 9px 16px; color: #cbd5e1; background: #111827; border-bottom: 2px solid transparent; }\nQTabBar::tab:selected { color: #90caf9; border-bottom-color: #90caf9; }\nQTabBar::tab:focus { border: 2px solid #90caf9; }\nQProgressBar { border: 1px solid #475569; border-radius: 4px; background: #111827; text-align: center; min-height: 16px; }\nQProgressBar::chunk { background: #90caf9; }\nQStatusBar, QMenuBar, QMenu { background: #1f2937; color: #f3f4f6; }\nQToolTip { background: #1f2937; color: #f3f4f6; border: 1px solid #475569; }\n' + _shared_rules(DARK_COLORS)

    def get_current_theme(self) -> ThemeMode:
        """Get the current theme mode."""
        return self.current_theme

    def set_theme(self, theme: ThemeMode) -> None:
        """
        Set the application theme.

        Args:
            theme: Theme mode to apply
        """
        if theme != self.current_theme:
            self.current_theme = theme
            if self.settings:
                self._save_theme_settings()
            self._apply_theme()

    def toggle_theme(self) -> None:
        """Toggle between light and dark themes."""
        if self.current_theme == ThemeMode.LIGHT:
            self.set_theme(ThemeMode.DARK)
        elif self.current_theme == ThemeMode.DARK:
            self.set_theme(ThemeMode.LIGHT)
        else:
            # If system theme, switch to light
            self.set_theme(ThemeMode.LIGHT)

    def get_theme_name(self, theme: Optional[ThemeMode] = None) -> str:
        """
        Get display name for specified theme.

        Args:
            theme: Theme mode (uses current theme if None)

        Returns:
            Theme display name
        """
        if theme is None:
            theme = self._get_effective_theme()

        names = {ThemeMode.LIGHT: "Light Theme", ThemeMode.DARK: "Dark Theme", ThemeMode.SYSTEM: "System Default"}

        return names.get(theme, "Unknown Theme")

    def _get_effective_theme(self) -> ThemeMode:
        """Get the effective theme (resolves system theme)."""
        if self.current_theme == ThemeMode.SYSTEM:
            return self._get_system_theme()
        return self.current_theme

    @staticmethod
    def _get_system_theme() -> ThemeMode:
        """Resolve the OS color scheme (Qt 6.5+). Unknown or unavailable falls back to Light."""
        if not PYQT6_AVAILABLE:
            return ThemeMode.LIGHT
        try:
            from PyQt6.QtCore import Qt
            from PyQt6.QtGui import QGuiApplication

            if QGuiApplication.instance() is None:
                return ThemeMode.LIGHT
            scheme = QGuiApplication.styleHints().colorScheme()
            if scheme == Qt.ColorScheme.Dark:
                return ThemeMode.DARK
        except Exception:
            pass
        return ThemeMode.LIGHT

    def _connect_system_scheme_signal(self) -> None:
        """Re-apply the theme when the OS switches light/dark while System Default is selected."""
        if getattr(self, "_system_scheme_connected", False):
            return
        try:
            from PyQt6.QtGui import QGuiApplication

            if QGuiApplication.instance() is None:
                return
            QGuiApplication.styleHints().colorSchemeChanged.connect(self._on_system_color_scheme_changed)
            self._system_scheme_connected = True
        except Exception:
            # Qt < 6.5 has no colorSchemeChanged; System Default then resolves once at startup.
            pass

    def _on_system_color_scheme_changed(self, *_args) -> None:
        """Slot for QStyleHints.colorSchemeChanged."""
        if self.current_theme == ThemeMode.SYSTEM:
            self._apply_theme()

    def _apply_theme(self) -> None:
        """Apply the current theme to the application."""
        if not PYQT6_AVAILABLE:
            return

        try:
            # Import QApplication safely
            if not PYQT6_AVAILABLE:
                return

            from PyQt6.QtWidgets import QApplication  # type: ignore

            app = QApplication.instance()  # type: ignore
            if not app:
                return

            self._connect_system_scheme_signal()

            effective_theme = self._get_effective_theme()
            stylesheet = self._stylesheets.get(effective_theme, "")

            # Apply stylesheet to application (with type checking)
            from PyQt6.QtGui import QPalette, QColor
            palette = app.palette()
            dark = effective_theme == ThemeMode.DARK
            colors = DARK_COLORS if dark else LIGHT_COLORS
            palette.setColor(QPalette.ColorRole.Window, QColor(colors["page"]))
            palette.setColor(QPalette.ColorRole.Base, QColor(colors["surface"]))
            palette.setColor(QPalette.ColorRole.Text, QColor(colors["text"]))
            palette.setColor(QPalette.ColorRole.WindowText, QColor(colors["text"]))
            # Rich-text links (QLabel/QTextBrowser) take their color from the palette, not the
            # style sheet; set both roles so visited links keep the same contrast.
            palette.setColor(QPalette.ColorRole.Link, QColor(colors["link"]))
            palette.setColor(QPalette.ColorRole.LinkVisited, QColor(colors["link"]))
            app.setPalette(palette)
            if hasattr(app, "setStyleSheet"):
                app.setStyleSheet(stylesheet)  # type: ignore
            self._refresh_link_labels(app)
        except Exception:
            # Ignore theme application errors
            pass

    @staticmethod
    def _refresh_link_labels(app) -> None:
        """Re-lay out rich-text labels with links so they pick up the new palette link color.

        QLabel bakes the link color into its text layout when the text is set, so a label
        created under one theme would otherwise keep that theme's link color after a switch.
        """
        try:
            from PyQt6.QtWidgets import QLabel

            for widget in app.allWidgets():
                if isinstance(widget, QLabel):
                    text = widget.text()
                    if "<a " in text or "<a\n" in text:
                        # setText() ignores an unchanged string, so clear it first.
                        widget.clear()
                        widget.setText(text)
        except Exception:
            pass

    def _load_theme_settings(self) -> None:
        """Load theme settings from persistent storage."""
        if not self.settings:
            return

        try:
            theme_value = self.settings.value("theme/mode", ThemeMode.SYSTEM.value)
            self.current_theme = ThemeMode(theme_value)
        except (ValueError, TypeError):
            self.current_theme = ThemeMode.SYSTEM

        # Apply the loaded theme
        self._apply_theme()

    def _save_theme_settings(self) -> None:
        """Save theme settings to persistent storage."""
        if self.settings:
            self.settings.setValue("theme/mode", self.current_theme.value)

    def get_available_themes(self) -> List[ThemeMode]:
        """Get list of available theme modes."""
        return list(ThemeMode)


class SettingsManager:
    """
    Simple settings manager for Win Sayver GUI.

    Manages application configuration and user preferences.
    """

    def __init__(self, organization: str = "WinSayver", application: str = "WinSayver"):
        """
        Initialize settings manager.

        Args:
            organization: Organization name for settings
            application: Application name for settings
        """
        # Initialize settings if PyQt6 is available
        if PYQT6_AVAILABLE:
            try:
                from PyQt6.QtCore import QSettings

                self.settings = QSettings(organization, application)
            except ImportError:
                self.settings = None
        else:
            self.settings = None

        # Initialize theme manager
        self.theme_manager = SimpleThemeManager(self.settings)

        # Default settings
        self._defaults = {
            "ai/api_key": "",
            "ai/model": "gemini-flash-latest",
            "ai/thinking_budget": "AUTO",
            "ai/enable_streaming": True,
            "ui/last_directory": str(Path.home()),
            "analysis/auto_collect_specs": True,
            "analysis/save_results": True,
            "analysis/results_directory": str(Path.home() / "WinSayver_Results"),
        }

    def get(self, key: str, default: Any = None) -> Any:
        """
        Get setting value.

        Args:
            key: Setting key
            default: Default value if key not found

        Returns:
            Setting value
        """
        if default is None:
            default = self._defaults.get(key)

        if self.settings:
            return self.settings.value(key, default)
        else:
            return default

    def set(self, key: str, value: Any) -> None:
        """
        Set setting value.

        Args:
            key: Setting key
            value: Setting value
        """
        if self.settings:
            self.settings.setValue(key, value)

    def sync(self) -> None:
        """Synchronize settings to persistent storage."""
        if self.settings:
            self.settings.sync()

    def get_all_keys(self) -> List[str]:
        """Get all setting keys."""
        if self.settings:
            return self.settings.allKeys()
        else:
            return list(self._defaults.keys())

"""Regression tests for UI audit 001 items 1-4, 10 (own files), 13 and 15."""
import re
from pathlib import Path

import pytest
from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtGui import QGuiApplication, QPalette
from PyQt6.QtWidgets import QApplication, QLabel

import theme_manager
from theme_manager import DARK_COLORS, LIGHT_COLORS, SimpleThemeManager, ThemeMode

POC = Path(__file__).resolve().parents[1] / "win_sayver_poc"


def _luminance(hex_color: str) -> float:
    value = hex_color.lstrip("#")
    channels = [int(value[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a: str, b: str) -> float:
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.fixture
def app(qapp):
    yield qapp
    qapp.setStyleSheet("")


# --- #1 drop zone follows the theme -------------------------------------------------------

def test_drop_zone_is_theme_driven(app, qtbot):
    from image_widgets import MultiImageDropArea

    area = MultiImageDropArea()
    qtbot.addWidget(area)
    label = area.instructions_label
    assert label.objectName() == "dropZone"
    assert label.styleSheet() == ""  # no hardcoded light colors on the widget
    manager = SimpleThemeManager()
    for sheet in (manager._get_light_stylesheet(), manager._get_dark_stylesheet()):
        rule = re.search(r"QLabel#dropZone \{([^}]*)\}", sheet).group(1)
        assert "dashed" in rule
        assert 'QLabel#dropZone[dragActive="true"]' in sheet

    area._set_drag_style(True)
    assert label.property("dragActive") is True
    area._set_drag_style(False)
    assert label.property("dragActive") is False


def test_drop_zone_renders_dark_in_dark_theme(app, qtbot):
    from image_widgets import MultiImageDropArea

    manager = SimpleThemeManager()
    manager.current_theme = ThemeMode.DARK
    manager._apply_theme()
    area = MultiImageDropArea()
    qtbot.addWidget(area)
    area.resize(800, 300)
    area.show()
    qtbot.waitExposed(area)
    image = area.instructions_label.grab().toImage()
    corner = image.pixelColor(8, image.height() // 2).name()  # inside border, left of text
    assert _luminance(corner) < 0.1, corner


# --- #2 links ------------------------------------------------------------------------------

@pytest.mark.parametrize("colors", [LIGHT_COLORS, DARK_COLORS])
def test_link_color_contrast(colors):
    assert contrast(colors["link"], colors["surface"]) >= 4.5
    assert contrast(colors["link"], colors["page"]) >= 4.5


def test_palette_links_follow_theme_and_existing_labels_refresh(app, qtbot):
    label = QLabel('<a href="https://example.com">GitHub</a>')
    qtbot.addWidget(label)
    manager = SimpleThemeManager()
    for mode, colors in ((ThemeMode.LIGHT, LIGHT_COLORS), (ThemeMode.DARK, DARK_COLORS)):
        manager.current_theme = mode
        manager._apply_theme()
        palette = app.palette()
        assert palette.color(QPalette.ColorRole.Link).name() == colors["link"]
        assert palette.color(QPalette.ColorRole.LinkVisited).name() == colors["link"]
    label.adjustSize()
    image = label.grab().toImage()
    names = {image.pixelColor(x, y).name() for x in range(image.width()) for y in range(image.height())}
    assert DARK_COLORS["link"] in names
    assert LIGHT_COLORS["link"] not in names


# --- #3 focus indicators -------------------------------------------------------------------

@pytest.mark.parametrize("colors", [LIGHT_COLORS, DARK_COLORS])
def test_button_focus_ring_contrast(colors):
    ring = colors["focus_ring"]
    assert contrast(ring, colors["page"]) >= 3
    assert contrast(ring, colors["surface"]) >= 3
    assert contrast(ring, colors["focus_fill"]) >= 3
    assert contrast(colors["on_accent"], colors["focus_fill"]) >= 4.5
    assert contrast(ring, colors["danger_focus_fill"]) >= 3
    assert contrast(colors["on_danger"], colors["danger_focus_fill"]) >= 4.5
    # Other controls use the accent as a focus border
    assert contrast(colors["accent"], colors["surface"]) >= 3
    assert contrast(colors["accent"], colors["page"]) >= 3


@pytest.mark.parametrize("getter, colors", [("_get_light_stylesheet", LIGHT_COLORS),
                                             ("_get_dark_stylesheet", DARK_COLORS)])
def test_stylesheet_contains_focus_rules(getter, colors):
    sheet = getattr(SimpleThemeManager(), getter)()
    focus = re.search(r"QPushButton:focus, QPushButton:focus:hover \{([^}]*)\}", sheet).group(1)
    assert colors["focus_ring"] in focus and colors["focus_fill"] in focus
    assert re.search(r"QCheckBox:focus, QRadioButton:focus \{[^}]*border-color", sheet)
    assert "QTabBar::tab:focus" in sheet
    assert re.search(r"QComboBox:focus[^{]*\{[^}]*border: 2px solid", sheet)
    assert "outline" not in sheet  # Qt ignores outline on these widgets


def test_focused_button_draws_ring(app, qtbot):
    from PyQt6.QtWidgets import QPushButton, QVBoxLayout, QWidget

    manager = SimpleThemeManager()
    manager.current_theme = ThemeMode.LIGHT
    manager._apply_theme()
    host = QWidget()
    qtbot.addWidget(host)
    layout = QVBoxLayout(host)
    button = QPushButton("Focus me")
    layout.addWidget(button)
    host.show()
    qtbot.waitExposed(host)
    host.activateWindow()
    button.setFocus(Qt.FocusReason.TabFocusReason)
    qtbot.waitUntil(button.hasFocus)
    image = button.grab().toImage()
    assert image.pixelColor(image.width() // 2, 0).name() == LIGHT_COLORS["focus_ring"]


# --- #4 System Default follows the OS -----------------------------------------------------

class FakeStyleHints(QObject):
    colorSchemeChanged = pyqtSignal(Qt.ColorScheme)

    def __init__(self, scheme):
        super().__init__()
        self.scheme = scheme

    def colorScheme(self):
        return self.scheme


@pytest.fixture
def fake_hints(app, monkeypatch):
    hints = FakeStyleHints(Qt.ColorScheme.Dark)
    monkeypatch.setattr(QGuiApplication, "styleHints", staticmethod(lambda: hints))
    return hints


@pytest.mark.parametrize("scheme, expected", [(Qt.ColorScheme.Dark, ThemeMode.DARK),
                                              (Qt.ColorScheme.Light, ThemeMode.LIGHT),
                                              (Qt.ColorScheme.Unknown, ThemeMode.LIGHT)])
def test_system_theme_resolves_via_style_hints(fake_hints, scheme, expected):
    fake_hints.scheme = scheme
    manager = SimpleThemeManager()
    manager.current_theme = ThemeMode.SYSTEM
    assert manager._get_effective_theme() == expected


def test_system_theme_reapplies_on_os_change(app, fake_hints):
    manager = SimpleThemeManager()
    manager.set_theme(ThemeMode.SYSTEM)
    assert app.styleSheet() == manager._get_dark_stylesheet()
    fake_hints.scheme = Qt.ColorScheme.Light
    fake_hints.colorSchemeChanged.emit(Qt.ColorScheme.Light)
    assert app.styleSheet() == manager._get_light_stylesheet()


def test_explicit_theme_ignores_os_change(app, fake_hints):
    manager = SimpleThemeManager()
    manager.set_theme(ThemeMode.SYSTEM)
    manager.set_theme(ThemeMode.LIGHT)
    fake_hints.scheme = Qt.ColorScheme.Dark
    fake_hints.colorSchemeChanged.emit(Qt.ColorScheme.Dark)
    assert app.styleSheet() == manager._get_light_stylesheet()


def test_saved_theme_preference_roundtrip(app, fake_hints):
    from PyQt6.QtCore import QSettings

    settings = QSettings()
    first = SimpleThemeManager(settings)
    first.set_theme(ThemeMode.SYSTEM)
    assert SimpleThemeManager(settings).get_current_theme() == ThemeMode.SYSTEM
    first.set_theme(ThemeMode.DARK)
    assert SimpleThemeManager(settings).get_current_theme() == ThemeMode.DARK


# --- #10 / #13 / #15 -------------------------------------------------------------------------

EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿⬀-⯿️]")


@pytest.mark.parametrize("name", ["theme_manager.py", "image_widgets.py", "ai_config_panel.py", "api_key_dialog.py"])
def test_no_emoji_in_owned_ui_files(name):
    text = (POC / name).read_text(encoding="utf-8")
    # The thumbnail remove button keeps a plain multiplication-x glyph with an accessible name.
    hits = [ch for ch in EMOJI.findall(text) if ch != "✕"]
    assert hits == []


@pytest.fixture
def panel(app, qtbot, monkeypatch):
    from ai_config_panel import AIConfigurationPanel, APIKeyWidget

    monkeypatch.setattr(APIKeyWidget, "_perform_save", lambda self: None)
    view = AIConfigurationPanel()
    qtbot.addWidget(view)
    return view


def test_credit_line_removed_from_ai_panel(panel):
    texts = [label.text() for label in panel.findChildren(QLabel)]
    assert not any("Developed by" in text or "github.com" in text for text in texts)


def test_jargon_settings_have_plain_language_help(panel):
    for label in (panel.thinking_help_label, panel.performance_help_label,
                  panel.grounding_help_label, panel.url_context_help_label):
        assert len(label.text()) > 30
    assert "longer" in panel.thinking_help_label.text()
    assert "slower" in panel.performance_help_label.text()
    assert panel.thinking_combo.toolTip() and panel.performance_combo.toolTip()
    # stored option values are unchanged
    assert [panel.thinking_combo.itemData(i) for i in range(panel.thinking_combo.count())] == \
        ["-1", "4096", "2048", "1024", "512", "0"]
    assert [panel.performance_combo.itemData(i) for i in range(panel.performance_combo.count())] == \
        ["balanced", "quality", "speed"]

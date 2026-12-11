"""Offline tests never read the user's credentials or settings."""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "win_sayver_poc"))

import pytest
from PyQt6.QtCore import QSettings


@pytest.fixture(autouse=True)
def isolated_user_data(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_GENAI_USE_VERTEXAI", raising=False)
    original = QSettings

    class TemporarySettings(original):
        def __init__(self, *args, **kwargs):
            super().__init__(str(tmp_path / "settings.ini"), original.Format.IniFormat)

    monkeypatch.setattr("PyQt6.QtCore.QSettings", TemporarySettings)

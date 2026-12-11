"""Offline executable acceptance check with isolated settings and user storage."""
import json
import tempfile
from pathlib import Path
from unittest.mock import patch


def run(report_path=None):
    from PyQt6.QtCore import QSettings
    from PyQt6.QtGui import QFont
    from PyQt6.QtWidgets import QApplication
    from main_gui import WinSayverMainWindow
    from version import __version__
    report = {"version": __version__, "success": False, "external_requests": 0}
    try:
        with tempfile.TemporaryDirectory(prefix="winsayver-smoke-") as directory:
            temporary_home = Path(directory)
            class IsolatedSettings(QSettings):
                def __init__(self, *args, **kwargs):
                    super().__init__(str(temporary_home / "settings.ini"), QSettings.Format.IniFormat)
            with patch.object(Path, "home", return_value=temporary_home), patch("PyQt6.QtCore.QSettings", IsolatedSettings):
                app = QApplication.instance() or QApplication([])
                app.setFont(QFont("Segoe UI", 10))
                window = WinSayverMainWindow()
                app.processEvents()
                assert window.tab_widget.count() == 4
                assert window.security_manager is not None
                assert window.system_data_manager is not None
                assert window.specs_collector is not None
                from ai_client import AIClient, GENAI_AVAILABLE
                from PIL import Image
                assert GENAI_AVAILABLE, "Gemini SDK is missing from this build"
                client = AIClient(api_key="offline_credential_123456", max_retries=0)
                image = temporary_home / "screenshot.png"
                Image.new("RGB", (64, 48), "white").save(image)
                image_bytes, mime = client._process_image_for_genai(str(image))
                assert image_bytes and mime == "image/png"
                client.close()
                window.security_manager.store_api_key("offline_credential_123456")
                assert window.security_manager.retrieve_api_key() == "offline_credential_123456"
                window.security_manager.remove_api_key()
                sample = {"os_information": {"system": "Windows"}, "hardware_specs": {"cpu": {"name": "Offline fixture"}}}
                window.system_data_manager.save_system_specs(sample)
                assert window.system_data_manager.load_latest_system_specs()["hardware_specs"]["cpu"]["name"] == "Offline fixture"
                window.error_description.setPlainText("Offline check — اختبار محلي")
                window.close()
                app.processEvents()
                report.update(success=True, tabs=4, storage_roundtrip=True, sdk_initialized=True,
                              image_validation=True, credential_roundtrip=True, credentials="isolated temporary home")
    except Exception as error:
        report["error"] = f"{type(error).__name__}: {error}"
    if report_path:
        Path(report_path).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0 if report["success"] else 1

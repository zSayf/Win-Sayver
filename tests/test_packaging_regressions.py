from pathlib import Path
import runpy
from unittest.mock import patch


def test_package_contains_runtime_modules_and_correct_sdk():
    root = Path(__file__).resolve().parents[1]
    with patch("setuptools.setup") as setup:
        runpy.run_path(str(root / "setup.py"), run_name="packaging_test")
    config = setup.call_args.kwargs
    assert {"main_gui", "ai_client", "system_context", "public_http", "runtime_smoke", "version"} <= set(config["py_modules"])
    assert "main_gui_backup" not in config["py_modules"]
    assert any(item.startswith("google-genai") for item in config["install_requires"])
    assert not any(item.startswith("google-generativeai") for item in config["install_requires"])
    assert config["version"] == "3.3.0"

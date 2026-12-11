"""Model list fetched from Google for the Settings picker."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from google.genai import types

import ai_client
import model_catalog as mc
from ai_client import AIClient


def sdk_model(name, actions=("generateContent",), **extra):
    return types.Model(name=f"models/{name}", supported_actions=list(actions), **extra)


RAW = [
    sdk_model("gemini-2.5-flash", display_name="Gemini 2.5 Flash", input_token_limit=1048576,
              output_token_limit=65536, thinking=True),
    sdk_model("gemini-2.5-pro", display_name="Gemini 2.5 Pro", thinking=True),
    sdk_model("gemini-3-pro-preview", display_name="Gemini 3 Pro Preview"),
    sdk_model("gemini-2.5-flash-lite", display_name="Gemini 2.5 Flash-Lite", thinking=False),
    sdk_model("gemini-flash-latest"),  # alias: offered separately, not duplicated
    sdk_model("gemini-2.0-flash"),  # retired
    sdk_model("gemini-2.5-flash-image"),  # image model
    sdk_model("gemini-2.5-flash-preview-tts"),  # speech model
    sdk_model("text-embedding-004", actions=("embedContent",)),
    sdk_model("gemini-exp-1206", display_name="Gemini Experimental 1206"),
]


def test_filter_keeps_only_usable_text_models():
    ids = [m.id for m in (mc.from_sdk(x) for x in RAW) if m]
    assert set(ids) == {"gemini-2.5-flash", "gemini-2.5-pro", "gemini-3-pro-preview",
                        "gemini-2.5-flash-lite", "gemini-exp-1206"}


def test_sort_stable_newest_then_pro_flash_lite():
    ordered = [m.id for m in mc.sort_models(filter(None, map(mc.from_sdk, RAW)))]
    assert ordered == ["gemini-2.5-pro", "gemini-2.5-flash", "gemini-2.5-flash-lite",
                       "gemini-3-pro-preview", "gemini-exp-1206"]


def test_labels_and_summary_are_plain():
    flash = mc.from_sdk(RAW[0])
    assert flash.label() == "Gemini 2.5 Flash — gemini-2.5-flash"
    assert "1,048,576" in flash.summary() and "supports thinking" in flash.summary()
    preview = mc.from_sdk(RAW[2])
    assert "preview" in preview.label() and "Preview:" in preview.summary()
    assert "no thinking" in mc.from_sdk(RAW[3]).summary().lower()


def test_cache_roundtrip_is_tied_to_the_key(tmp_path):
    path = tmp_path / "catalog.json"
    models = mc.sort_models(filter(None, map(mc.from_sdk, RAW)))
    mc.save_cache(models, "key-one", path)
    assert "key-one" not in path.read_text(encoding="utf-8")  # only a fingerprint is stored
    cached = mc.load_cache("key-one", path)
    assert [m.id for m in cached.models] == [m.id for m in models]
    assert mc.load_cache("key-two", path) is None
    assert mc.load_cache("", path) is None


def test_cache_goes_stale_after_a_day(tmp_path):
    path = tmp_path / "catalog.json"
    old = datetime.now(timezone.utc) - timedelta(hours=25)
    mc.save_cache([], "k", path, now=old)
    assert mc.load_cache("k", path).is_stale()


def test_corrupt_cache_is_ignored(tmp_path):
    path = tmp_path / "catalog.json"
    path.write_text("{not json", encoding="utf-8")
    assert mc.load_cache("k", path) is None


@pytest.fixture
def sdk(monkeypatch):
    models = SimpleNamespace(list=Mock(return_value=iter(RAW)), generate_content=Mock())
    client = SimpleNamespace(models=models, close=Mock())
    monkeypatch.setattr(ai_client.genai, "Client", Mock(return_value=client))
    return client


def test_client_catalog_follows_pages_and_updates_fallback(sdk):
    client = AIClient(api_key="test")
    catalog = client.get_model_catalog()
    assert [m.id for m in catalog][:3] == ["gemini-2.5-pro", "gemini-2.5-flash", "gemini-2.5-flash-lite"]
    assert client.fallback_manager.fallback_chain == [m.id for m in catalog]
    assert sdk.models.list.call_count == 1


def test_client_catalog_is_bounded(sdk):
    sdk.models.list.return_value = iter([sdk_model(f"gemini-2.5-flash-{i}") for i in range(50)])
    assert len(AIClient(api_key="test").get_model_catalog(max_models=10)) == 10


# ---- Settings panel -------------------------------------------------------

@pytest.fixture
def panel(qtbot, sdk, monkeypatch):
    import ai_config_panel
    monkeypatch.setattr(ai_config_panel.APIKeyWidget, "_load_api_key", lambda self: None)
    widget = ai_config_panel.AIConfigurationPanel()
    qtbot.addWidget(widget)
    return widget


def combo_ids(panel):
    return [panel.model_combo.itemData(i) for i in range(panel.model_combo.count())
            if panel.model_combo.itemData(i)]


def test_opening_settings_sends_no_request(panel, sdk):
    assert combo_ids(panel)[:2] == ["gemini-flash-latest", "gemini-pro-latest"]
    sdk.models.list.assert_not_called()
    assert not panel.refresh_models_btn.isEnabled()  # no key yet
    assert "Add an API key" in panel.models_status_label.text()


def test_refresh_loads_account_models_and_keeps_selection(panel, qtbot, monkeypatch):
    monkeypatch.setattr(panel.api_key_widget, "get_api_key", lambda: "test")
    panel.model_combo.setCurrentIndex(panel.model_combo.findData("gemini-pro-latest"))
    panel.refresh_models()
    qtbot.waitUntil(lambda: not panel.catalog_worker.isRunning(), timeout=5000)
    qtbot.waitUntil(lambda: "gemini-2.5-flash" in combo_ids(panel), timeout=5000)
    assert panel.model_combo.currentData() == "gemini-pro-latest"
    assert "5 models from your Google account" in panel.models_status_label.text()
    assert panel.refresh_models_btn.text() == "Refresh list"


def test_saved_model_missing_from_list_is_kept_and_explained(panel, qtbot, monkeypatch):
    monkeypatch.setattr(panel.api_key_widget, "get_api_key", lambda: "test")
    panel.model_combo.addItem("gemini-2.5-flash-old — saved model", "gemini-2.5-flash-old")
    panel.model_combo.setCurrentIndex(panel.model_combo.findData("gemini-2.5-flash-old"))
    panel.refresh_models()
    qtbot.waitUntil(lambda: not panel.catalog_worker.isRunning(), timeout=5000)
    qtbot.waitUntil(lambda: panel._catalog_loaded, timeout=5000)
    assert panel.model_combo.currentData() == "gemini-2.5-flash-old"
    assert "not in your list" in panel.model_combo.currentText()
    assert "not in the list Google returned" in panel.model_info_label.text()


def test_model_without_thinking_disables_the_thinking_setting(panel, qtbot, monkeypatch):
    monkeypatch.setattr(panel.api_key_widget, "get_api_key", lambda: "test")
    panel.refresh_models()
    qtbot.waitUntil(lambda: "gemini-2.5-flash-lite" in combo_ids(panel), timeout=5000)
    panel.model_combo.setCurrentIndex(panel.model_combo.findData("gemini-2.5-flash-lite"))
    assert not panel.thinking_combo.isEnabled()
    panel.model_combo.setCurrentIndex(panel.model_combo.findData("gemini-2.5-flash"))
    assert panel.thinking_combo.isEnabled()


def test_rejected_key_shows_a_plain_message(panel, qtbot, monkeypatch, sdk):
    monkeypatch.setattr(panel.api_key_widget, "get_api_key", lambda: "test")
    sdk.models.list.side_effect = RuntimeError("400 API key not valid. Please pass a valid API key.")
    panel.refresh_models()
    qtbot.waitUntil(lambda: not panel.catalog_worker.isRunning(), timeout=5000)
    qtbot.waitUntil(lambda: "rejected" in panel.models_status_label.text(), timeout=5000)
    assert combo_ids(panel)[:2] == ["gemini-flash-latest", "gemini-pro-latest"]

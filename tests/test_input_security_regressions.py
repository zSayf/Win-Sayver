"""Regression cases for untrusted attachments, URLs, and credential persistence."""
import asyncio
import json
import socket
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from PIL import Image

from image_validator import ImageValidator, ImageValidationError, ValidationLevel
from link_validator import LinkValidator, AIResponseLinkValidator, LinkValidationResult
from mcp_link_finder import MCPLinkFinder, SearchResult
from public_http import public_target, probe_url
from security_manager import SecurityManager, SecurityError, _DPAPI_MARKER
from cryptography.fernet import Fernet
from windows_settings_validator import WindowsSettingsValidator


def validator():
    return ImageValidator(validation_level=ValidationLevel.COMPREHENSIVE)


def test_image_requires_real_pixels_and_matching_extension(tmp_path):
    corrupt = tmp_path / "fake.png"
    corrupt.write_text("this is not a screenshot")
    with pytest.raises(ImageValidationError):
        validator().validate_image(corrupt)
    Image.new("RGB", (20, 20)).save(corrupt, format="JPEG")
    with pytest.raises(ImageValidationError, match="extension"):
        validator().validate_image(corrupt)


def test_safe_image_metadata_and_unsupported_formats(tmp_path):
    path = tmp_path / "screenshot.png"
    Image.new("RGB", (320, 180)).save(path)
    metadata = validator().validate_image(path)
    assert metadata.is_valid and metadata.is_secure
    assert metadata.mime_type == "image/png"
    bmp = tmp_path / "capture.bmp"
    Image.new("RGB", (20, 20)).save(bmp)
    with pytest.raises(ImageValidationError, match="PNG"):
        validator().validate_image(bmp)


def test_pixel_limit_before_decode(tmp_path, monkeypatch):
    path = tmp_path / "large.png"
    Image.new("RGB", (100, 100)).save(path)
    check = validator()
    monkeypatch.setattr(check, "MAX_ANALYSIS_PIXELS", 100)
    with pytest.raises(ImageValidationError, match="limits"):
        check.validate_image(path)


def test_upper_dimension_rejected_before_any_pixel_decode(tmp_path, monkeypatch):
    import image_validator
    path = tmp_path / "wide.png"
    path.write_bytes(b"header-only-test-double")
    class HeaderOnlyImage:
        format = "PNG"
        size = (ImageValidator.MAX_ANALYSIS_EDGE + 1, 1)
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def verify(self):
            pytest.fail("Oversize image reached structure verification")
        def load(self):
            pytest.fail("Oversize image decoded pixels")
    monkeypatch.setattr(image_validator.PILImage, "open", lambda *a, **k: HeaderOnlyImage())
    with pytest.raises(ImageValidationError, match="dimensions"):
        validator().validate_image(path)


def test_content_color_analysis_is_bounded(tmp_path, monkeypatch):
    import image_validator
    path = tmp_path / "screenshot.png"
    Image.new("RGBA", (1920, 1080), (20, 40, 60, 127)).save(path)
    original_stat = image_validator.ImageStat.Stat
    observed = []
    def bounded_stat(image, *args, **kwargs):
        observed.append(image.size)
        assert max(image.size) <= ImageValidator.CONTENT_SAMPLE_EDGE
        return original_stat(image, *args, **kwargs)
    monkeypatch.setattr(image_validator.ImageStat, "Stat", bounded_stat)
    # New Pillow API is used when present; fallback stays compatible with older Pillow.
    if hasattr(Image.Image, "get_flattened_data"):
        monkeypatch.setattr(Image.Image, "getdata", lambda *a, **k: pytest.fail("Deprecated full-image getdata used"))
    metadata = validator().validate_image(path)
    assert observed and metadata.is_screenshot
    assert not any("Content analysis failed" in warning for warning in metadata.security_warnings)


def test_image_widget_uses_real_validation_and_metadata(tmp_path):
    from PyQt6.QtWidgets import QApplication
    from image_widgets import MultiImageDropArea
    app = QApplication.instance() or QApplication([])
    widget = MultiImageDropArea()
    path = tmp_path / "safe.png"
    Image.new("RGB", (320, 180)).save(path)
    fake = tmp_path / "fake.png"
    fake.write_text("text")
    accepted = widget._filter_image_files([str(path), str(fake)])
    assert accepted == [str(path)]
    widget._add_images(accepted)
    summary = widget.get_validation_summary()
    assert summary["total_images"] == summary["valid_images"] == summary["secure_images"] == 1
    assert summary["total_size_bytes"] == path.stat().st_size
    assert str(fake) in widget.validation_errors
    widget.close()


@pytest.mark.parametrize("url", ["file:///c:/secret", "http://127.0.0.1", "http://[::1]",
    "https://user:secret@example.com/", "http://example.com\\@127.0.0.1/", "http://2130706433/",
    "http://224.0.0.1/", "http://[ff02::1]/", "http://169.254.169.254/", "http://240.0.0.1/"])
def test_local_and_credential_urls_rejected(url):
    with pytest.raises(ValueError):
        public_target(url)


def test_dns_all_answers_must_be_public(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443)),
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.1", 443))])
    with pytest.raises(ValueError, match="Non-public"):
        public_target("https://example.com")


def test_safe_probe_pins_dns_and_blocks_private_redirect(monkeypatch):
    import public_http
    resolutions = []
    def resolve(host, port, **kwargs):
        resolutions.append(host)
        address = "127.0.0.1" if host == "private.example" else "8.8.8.8"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))]
    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    calls = []
    class Pool:
        def __init__(self, address, **kwargs):
            assert address == "8.8.8.8"
            assert kwargs["server_hostname"] == kwargs["assert_hostname"] == "example.com"
        def urlopen(self, method, path, **kwargs):
            calls.append(method)
            assert kwargs["redirect"] is False
            return SimpleNamespace(status=302, headers={"Location": "https://private.example/"}, close=lambda: None)
        def close(self):
            pass
    monkeypatch.setattr(public_http.urllib3, "HTTPSConnectionPool", Pool)
    with pytest.raises(ValueError, match="Non-public"):
        probe_url("https://example.com/article")
    assert calls == ["HEAD"] and resolutions == ["example.com", "private.example"]


def test_head_refusal_retries_without_downloading_body(monkeypatch):
    import public_http
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443))])
    calls = []
    class Pool:
        def __init__(self, *args, **kwargs):
            pass
        def urlopen(self, method, path, **kwargs):
            calls.append(method)
            assert kwargs["preload_content"] is False
            return SimpleNamespace(status=405 if method == "HEAD" else 200, headers={}, close=lambda: None)
        def close(self):
            pass
    monkeypatch.setattr(public_http.urllib3, "HTTPSConnectionPool", Pool)
    assert probe_url("https://example.com/article")[0] == 200
    assert calls == ["HEAD", "GET"]


def test_hostname_trust_is_bounded_and_link_specificity_preserved():
    check = LinkValidator()
    assert check._is_trusted_domain("https://support.microsoft.com/kb/123")
    assert not check._is_trusted_domain("https://support.microsoft.com.attacker.example/kb/123")
    assert not check._is_trusted_domain("https://attacker.example/support.microsoft.com")
    assert not check._is_trusted_domain("https://evil@support.microsoft.com/")
    original = {"source": "https://support.microsoft.com/kb/123"}
    result = AIResponseLinkValidator()._replace_invalid_urls(original, {
        original["source"]: LinkValidationResult(original["source"], False, status_code=403)})
    assert result == original
    assert check.find_alternative_links("arbitrary driver").found_links == []


def test_mcp_does_not_invent_search_results():
    finder = MCPLinkFinder()
    assert not finder.available
    assert asyncio.run(finder.find_working_urls("Windows Defender")) == []
    attacker = SearchResult("Fake", "https://support.microsoft.com.attacker.example/", "")
    assert finder._filter_by_domains([attacker], ["support.microsoft.com"]) == []


def test_credential_storage_roundtrip_dpapi_and_legacy_migration(tmp_path):
    secret = "AIzaSafeTemporaryCredential123456789"
    key = Fernet.generate_key()
    (tmp_path / ".security_key").write_bytes(key)
    (tmp_path / ".encrypted_config").write_text(json.dumps({"api_key_set": True,
        "api_key": Fernet(key).encrypt(secret.encode()).decode()}))
    manager = SecurityManager(config_dir=tmp_path)
    assert manager.retrieve_api_key() == secret
    if __import__("os").name == "nt":
        assert manager.key_file.read_bytes().startswith(_DPAPI_MARKER)
        assert key not in manager.key_file.read_bytes()
    assert SecurityManager(config_dir=tmp_path).retrieve_api_key() == secret
    assert secret not in manager.encrypted_data_file.read_text()
    assert manager.remove_api_key()
    assert manager.retrieve_api_key() is None


def test_concurrent_secure_writes_do_not_drop_values(tmp_path):
    def store(index):
        return SecurityManager(config_dir=tmp_path).store_secure_data(str(index), f"value-{index}")
    with ThreadPoolExecutor(max_workers=6) as pool:
        assert all(pool.map(store, range(12)))
    manager = SecurityManager(config_dir=tmp_path)
    assert [manager.retrieve_secure_data(str(i)) for i in range(12)] == [f"value-{i}" for i in range(12)]
    assert len(list(tmp_path.glob(".encrypted_config.*"))) == 0


def test_corrupt_storage_preserved_and_missing_key_fails_closed(tmp_path):
    manager = SecurityManager(config_dir=tmp_path)
    manager.encrypted_data_file.write_text("broken json")
    with pytest.raises(SecurityError):
        manager.store_api_key("temporary-secret", validate=False)
    assert manager.encrypted_data_file.read_text() == "broken json"
    manager.encrypted_data_file.write_text('{"secure_old":"encrypted"}')
    assert not manager.store_secure_data("next", "value")
    assert manager.encrypted_data_file.read_text() == '{"secure_old":"encrypted"}'
    assert not manager.key_file.exists()


def test_settings_validation_never_executes_input(monkeypatch):
    import subprocess
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("Validation executed a process"))
    validator = WindowsSettingsValidator()
    assert not validator.test_url_accessibility('ms-settings:display"; Write-Output pwned')
    assert validator.test_url_accessibility("ms-settings:display")

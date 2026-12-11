"""Offline regressions for snapshot contracts, history and WMI ownership."""
import copy
import json
import logging
import sqlite3
import threading
import time
from unittest.mock import MagicMock, patch
from types import SimpleNamespace

import pytest

import specs_collector as collector_module
from specs_collector import SystemSpecsCollector
from system_context import normalize_system_specs
from system_data_manager import SystemDataManager
from prompt_engineer import PromptEngineer


@pytest.fixture
def snapshot():
    return {
        "collection_timestamp": "old", "collection_duration_seconds": 2,
        "os_information": {"os_name": "Windows", "build_number": "26100"},
        "hardware_specs": {
            "cpu": {"name": "Example CPU", "physical_cores": 8, "logical_cores": 16, "current_frequency": 1400},
            "memory": {"total": 32 * 1024**3, "total_formatted": "32 GB", "available": 1024, "percentage": 90},
            "gpu": [{"name": "Example GPU", "video_memory_formatted": "8 GB"}],
            "storage": {"partitions": [{"device": "C:", "total_bytes": 1024, "free_bytes": 512, "usage_percent": 50}], "physical_drives": [{"model": "Example Drive", "io_stats": {"read_count": 1, "write_bytes": 2}}]},
        },
        "software_inventory": {"installed_programs": [{"name": "Example App", "version": "1"}]},
        "network_information": {"interfaces": {"Ethernet": []}, "statistics": {"bytes_sent": 10}},
        "system_health": {"cpu_usage_percent": 96, "memory_usage_percent": 90},
    }


@pytest.fixture
def manager(tmp_path):
    with patch("system_data_manager.Path.home", return_value=tmp_path):
        return SystemDataManager("OfflineTest")


def test_context_preserves_real_collector_fields(snapshot):
    context = PromptEngineer().format_system_context(snapshot)
    for expected in ("Example CPU", "32 GB", "Example GPU", "Example App", "96", "Ethernet", "C:"):
        assert expected in context
    assert "Recent restart" not in context


def test_normalizer_reads_legacy_without_mutation():
    source = {"hardware_specs": {"processor": {"name": "CPU"}, "graphics": {"controllers": [{"name": "GPU"}]}, "memory": {"total_gb": 32}}, "installed_software": [{"name": "App"}], "network_configuration": {"interfaces": {}}}
    before = copy.deepcopy(source)
    actual = normalize_system_specs(source)
    assert actual["hardware_specs"]["cpu"]["name"] == "CPU"
    assert actual["hardware_specs"]["gpu"][0]["name"] == "GPU"
    assert actual["hardware_specs"]["memory"]["total"] == 32 * 1024**3
    assert source == before


def test_snapshot_refresh_does_not_create_false_inventory_changes(manager, snapshot):
    assert manager.save_system_specs(snapshot)
    changed = copy.deepcopy(snapshot)
    changed.update(collection_timestamp="later", collection_duration_seconds=7)
    changed["hardware_specs"]["cpu"]["current_frequency"] = 3500
    changed["hardware_specs"]["memory"].update(available=2048, percentage=70)
    changed["hardware_specs"]["storage"]["partitions"][0].update(free_bytes=42, usage_percent=95)
    changed["hardware_specs"]["storage"]["physical_drives"][0]["io_stats"].update(read_count=999, write_bytes=999)
    changed["system_health"]["cpu_usage_percent"] = 5
    changed["network_information"]["statistics"]["bytes_sent"] = 100000
    assert manager.save_system_specs(changed)
    assert len(manager.get_specs_history()) == 1
    assert manager.load_latest_system_specs()["system_health"]["cpu_usage_percent"] == 5
    changed["software_inventory"]["installed_programs"][0]["version"] = "2"
    assert manager.save_system_specs(changed)
    assert len(manager.get_specs_history()) == 2


def test_component_history_and_old_hash_migration(manager, snapshot):
    assert manager.save_system_specs(snapshot)
    for component in ("cpu", "gpu", "memory", "disk", "os", "network", "installed_software"):
        assert manager.get_component_history(component)
    with sqlite3.connect(manager.db_path) as conn:
        conn.execute("UPDATE system_specs SET specs_hash = 'legacy-hash'")
    assert manager.save_system_specs(snapshot)
    assert len(manager.get_specs_history()) == 1


def test_database_connections_close(manager):
    connections = []
    connect = sqlite3.connect
    def track(*args, **kwargs):
        conn = connect(*args, **kwargs)
        connections.append(conn)
        return conn
    with patch("system_data_manager.sqlite3.connect", side_effect=track):
        manager.load_latest_system_specs()
        manager.get_specs_history()
        manager.get_database_stats()
    assert connections
    for conn in connections:
        with pytest.raises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")


def test_legacy_database_migration_backfills_component_index(manager, snapshot):
    assert manager.save_system_specs(snapshot)
    with sqlite3.connect(manager.db_path) as conn:
        conn.execute("DELETE FROM system_components")
        conn.execute("PRAGMA user_version = 0")
    manager._init_database()
    assert manager.get_component_history("cpu")
    assert manager.get_component_history("installed_software")
    assert len(manager.get_specs_history()) == 1


def test_wmi_connection_is_owned_by_current_thread():
    collector = SystemSpecsCollector()
    barrier = threading.Barrier(2)
    def connect():
        return threading.get_ident()
    def operation():
        owner = collector.wmi_connection
        barrier.wait(timeout=2)
        assert collector.wmi_connection == owner == threading.get_ident()
        return owner
    with patch.object(collector, "_create_thread_safe_wmi_connection", side_effect=connect):
        with collector_module.concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: collector._safe_hardware_operation(operation, "test"), range(2)))
    assert len(set(results)) == 2


def test_timeout_returns_promptly_and_releases_com_on_owner_thread():
    collector = SystemSpecsCollector()
    finished = threading.Event()
    events = []
    class FakeCOM:
        COINIT_APARTMENTTHREADED = 2
        def CoInitializeEx(self, _):
            events.append(("init", threading.get_ident()))
        def CoUninitialize(self):
            events.append(("uninit", threading.get_ident()))
            finished.set()
    def slow():
        collector._ensure_thread_com()
        time.sleep(0.15)
        return {"ok": True}
    with patch.object(collector_module, "pythoncom", FakeCOM()):
        start = time.monotonic()
        result = collector._execute_with_improved_timeout(slow, 0.02, "slow")
        assert time.monotonic() - start < 0.12
        assert "error" in result
        assert finished.wait(1)
    assert events[0][0] == "init" and events[1] == ("uninit", events[0][1])


def test_section_failure_preserves_successful_sections():
    collector = SystemSpecsCollector()
    with patch.object(collector, "get_os_information", return_value={"os_name": "Windows"}), patch.object(collector, "get_hardware_specs", return_value={"cpu": {"name": "CPU"}}), patch.object(collector, "get_software_inventory", side_effect=RuntimeError("failed")), patch.object(collector, "get_driver_information", return_value={}), patch.object(collector, "get_system_health", return_value={}), patch.object(collector, "get_network_information", return_value={}):
        result = collector.collect_all_specs()
    assert result["os_information"]["os_name"] == "Windows"
    assert result["hardware_specs"]["cpu"]["name"] == "CPU"
    assert result["partial_data"] is True
    assert "error" in result["software_inventory"]


def test_hardware_deadline_preserves_completed_components():
    collector = SystemSpecsCollector()
    original_timeout = collector._execute_with_improved_timeout
    def slow():
        time.sleep(0.2)
        return {"name": "late"}
    def short_timeout(func, timeout, name):
        return original_timeout(func, 0.02, name)
    with patch.object(collector, "_execute_with_improved_timeout", side_effect=short_timeout), patch.object(collector, "_get_cpu_info", side_effect=slow), patch.object(collector, "_get_memory_info", return_value={"total": 32}), patch.object(collector, "_get_gpu_info", return_value=[]), patch.object(collector, "_get_motherboard_info", return_value={}), patch.object(collector, "_get_storage_info", return_value={}):
        start = time.monotonic()
        result = collector.get_hardware_specs()
    assert time.monotonic() - start < 0.15
    assert result["cpu"]["timed_out"]
    assert result["memory"]["total"] == 32


def test_connection_released_before_own_com_uninitialization():
    collector = SystemSpecsCollector()
    events = []
    class FakeCOM:
        COINIT_APARTMENTTHREADED = 2
        def CoInitializeEx(self, _):
            events.append("init")
        def CoUninitialize(self):
            events.append("uninit")
    class Connection:
        def __del__(self):
            events.append("released")
    with patch.object(collector_module, "pythoncom", FakeCOM()), patch.object(collector_module, "wmi", SimpleNamespace(WMI=Connection)):
        assert collector._execute_with_improved_timeout(lambda: bool(collector.wmi_connection), 1, "ownership")
    assert events == ["init", "released", "uninit"]

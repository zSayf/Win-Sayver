"""Canonical system snapshots shared by collection, persistence and diagnostics.

The collector's field names are the contract. Older saved snapshots are adapted
on read without modifying their source or inventing measurements.
"""

import re
from copy import deepcopy
from typing import Any, Dict

# Values that identify a machine or a person and never help a diagnosis.
# They stay on this computer (the System Info tab shows them) and are removed
# from everything sent to the AI service.
IDENTIFYING_KEYS = frozenset({
    "computer_name", "node", "hostname", "domain", "workgroup", "user", "username",
    "registered_user", "registered_owner", "organization",
    "serial_number", "os_serial_number", "processor_id", "uuid", "product_id",
    "address", "netmask", "broadcast", "mac", "mac_address", "ip", "ip_address",
})
_USER_PATH = re.compile(r"(?i)([a-z]:[\\/]+users[\\/]+)[^\\/\s\"']+")


def redact_identifiers(value: Any) -> Any:
    """Return a copy without serial numbers, names, network addresses or user folders."""
    if isinstance(value, dict):
        return {key: redact_identifiers(item) for key, item in value.items()
                if str(key).lower() not in IDENTIFYING_KEYS}
    if isinstance(value, list):
        return [redact_identifiers(item) for item in value]
    if isinstance(value, str):
        return _USER_PATH.sub(r"\1<user>", value)
    return value


def normalize_system_specs(specs: Dict[str, Any]) -> Dict[str, Any]:
    """Return a detached snapshot with supported legacy names normalized."""
    data = deepcopy(specs) if isinstance(specs, dict) else {}
    hardware = data.get("hardware_specs")
    if isinstance(hardware, dict):
        for old, current in (("processor", "cpu"), ("graphics", "gpu")):
            if current not in hardware and old in hardware:
                hardware[current] = hardware[old]
            hardware.pop(old, None)
        if isinstance(hardware.get("gpu"), dict) and "controllers" in hardware["gpu"]:
            hardware["gpu"] = hardware["gpu"]["controllers"]
        memory = hardware.get("memory")
        if isinstance(memory, dict):
            for old, current in (("total_physical", "total"), ("total_physical_formatted", "total_formatted")):
                if current not in memory and old in memory:
                    memory[current] = memory[old]
                memory.pop(old, None)
            for key in ("total", "available"):
                old_key = key + "_gb"
                if key not in memory and isinstance(memory.get(old_key), (int, float)):
                    memory[key] = int(memory[old_key] * 1024**3)
                memory.pop(old_key, None)
    if "network_information" not in data and "network_configuration" in data:
        data["network_information"] = data["network_configuration"]
    data.pop("network_configuration", None)
    if "software_inventory" not in data and isinstance(data.get("software_environment"), dict):
        data["software_inventory"] = data["software_environment"]
    data.pop("software_environment", None)
    if "installed_software" in data:
        software = data.setdefault("software_inventory", {})
        if isinstance(software, dict) and "installed_programs" not in software:
            installed = data["installed_software"]
            software["installed_programs"] = installed.get("installed_programs", installed) if isinstance(installed, dict) else installed
        data.pop("installed_software", None)
    if "system_health" not in data and isinstance(data.get("performance_metrics"), dict):
        data["system_health"] = data["performance_metrics"]
    data.pop("performance_metrics", None)
    return data


# Runtime observations should refresh the snapshot, not create hardware history.
_VOLATILE_KEYS = frozenset({
    "timestamp", "collection_time", "collection_timestamp", "collection_duration_seconds",
    "collection_duration", "system_health", "statistics", "io_stats", "running_processes", "system_services",
    "current_frequency", "current_clock_speed", "per_core_usage", "cpu_usage_percent", "memory_usage_percent",
    "available", "available_formatted", "used", "used_formatted", "free", "free_formatted",
    "used_bytes", "free_bytes", "percentage", "percent", "usage_percent",
    "bytes_sent", "bytes_recv", "packets_sent", "packets_recv", "boot_time", "uptime",
    "last_boot_time", "last_boot_up_time", "os_last_boot_time", "local_date_time", "temperature", "temperatures",
    "load_percentage", "error", "partial_data", "timed_out", "sin", "sout", "temperature_celsius",
})


def stable_system_inventory(specs: Dict[str, Any]) -> Dict[str, Any]:
    """Project a snapshot onto stable inventory fields for change detection."""
    import json

    def stable(value):
        if isinstance(value, dict):
            return {
                key: stable(item) for key, item in value.items()
                if not key.startswith("_") and key not in _VOLATILE_KEYS
                and not key.endswith("_usage_percent") and not key.endswith("_temperature")
            }
        if isinstance(value, list):
            return sorted((stable(item) for item in value), key=lambda item: json.dumps(item, sort_keys=True))
        return value

    return stable(normalize_system_specs(specs))

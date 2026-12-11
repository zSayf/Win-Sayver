"""Identifiers stay on the computer; only diagnostic facts reach the AI service."""

from types import SimpleNamespace
from unittest.mock import Mock

import ai_client
from ai_client import AIClient
from prompt_engineer import PromptEngineer

SPECS = {
    "os_information": {"os_caption": "Microsoft Windows 11 Pro", "os_version": "10.0.26300",
                       "os_serial_number": "00330-80000-00000-AA123", "computer_name": "SAYF-PC",
                       "node": "SAYF-PC", "domain": "WORKGROUP", "workgroup": "WORKGROUP",
                       "system_directory": "C:\\Windows\\system32"},
    "hardware_specs": {
        "cpu": {"name": "AMD Ryzen 5 5600X 6-Core Processor", "processor_id": "178BFBFF00A20F10"},
        "memory": {"total": 17_000_000_000, "memory_devices": [
            {"capacity": 8_589_934_592, "speed": 3200, "serial_number": "E1B2C3D4", "manufacturer": "Kingston"}]},
        "motherboard": {"manufacturer": "ASUSTeK", "product": "TUF B550", "serial_number": "MB-SERIAL-778899"},
        "storage": {"physical_drives": [{"model": "Patriot M.2 P300", "serial_number": "P300NDBB2207"}]},
    },
    "software_inventory": {"installed_programs": [
        {"name": "Steam", "version": "2.10", "publisher": "Valve", "install_location": "C:\\Users\\eldjo\\Games\\Steam"}]},
    "driver_information": {"display_drivers": [{"name": "AMD Radeon RX 6600 XT", "driver_version": "32.0.21030.2001"}]},
    "network_information": {"interfaces": {"Ethernet": [
        {"family": "AddressFamily.AF_INET", "address": "192.168.1.23", "netmask": "255.255.255.0", "broadcast": None},
        {"family": "AddressFamily.AF_LINK", "address": "A8-5E-45-12-34-56", "netmask": None, "broadcast": None}]},
        "statistics": {"bytes_sent": 2_000_000_000}},
}
IDENTIFIERS = ("SAYF-PC", "WORKGROUP", "00330-80000", "178BFBFF", "E1B2C3D4", "MB-SERIAL", "P300NDBB",
               "192.168.1.23", "255.255.255.0", "A8-5E-45", "eldjo")


def test_prompt_context_keeps_diagnostics_and_drops_identifiers():
    context = PromptEngineer().format_system_context(SPECS)
    for value in IDENTIFIERS:
        assert value not in context, value
    for value in ("Windows 11", "Ryzen 5 5600X", "Kingston", "Patriot M.2 P300", "Steam",
                  "32.0.21030.2001", "Ethernet", "C:\\\\Users\\\\<user>\\\\Games"):
        assert value in context, value


def test_the_request_sent_to_gemini_has_no_identifiers(monkeypatch):
    response = SimpleNamespace(text='{"diagnosis_summary":"x","confidence_score":0.5,"solutions":[]}',
                               candidates=[], usage_metadata=None, model_version="m")
    models = SimpleNamespace(generate_content=Mock(return_value=response), list=Mock())
    monkeypatch.setattr(ai_client.genai, "Client", Mock(return_value=SimpleNamespace(models=models, close=Mock())))
    client = AIClient(api_key="key-for-tests", enable_search_grounding=False)
    client.analyze_text_only("driver error", SPECS)
    sent = str(models.generate_content.call_args.kwargs["contents"])
    for value in IDENTIFIERS:
        assert value not in sent, value


def test_collected_snapshot_itself_is_not_changed():
    PromptEngineer().format_system_context(SPECS)
    assert SPECS["os_information"]["computer_name"] == "SAYF-PC"

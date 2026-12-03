import json
import socket
import subprocess
from types import SimpleNamespace

import psutil
import pytest

import network.diagnostics as diagnostics
import network.interface as interface
from network.oui import lookup_manufacturer


@pytest.fixture(autouse=True)
def clear_windows_config_cache():
    interface.clear_windows_network_config_cache()
    yield
    interface.clear_windows_network_config_cache()


def test_network_information_parses_interface_and_windows_config(monkeypatch):
    addresses = {
        "WiFi": [
            SimpleNamespace(
                family=socket.AF_INET,
                address="192.0.2.10",
                netmask="255.255.255.0",
                broadcast="192.0.2.255"
            ),
            SimpleNamespace(family=psutil.AF_LINK, address="AA-BB-CC-DD-EE-FF")
        ]
    }
    monkeypatch.setattr(psutil, "net_if_addrs", lambda: addresses)
    monkeypatch.setattr(
        psutil,
        "net_if_stats",
        lambda: {"WiFi": SimpleNamespace(isup=True)}
    )
    monkeypatch.setattr(
        interface.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(
            stdout=json.dumps({
                "InterfaceAlias": "WiFi",
                "Gateway": "192.0.2.1",
                "DNS": "192.0.2.1"
            })
        )
    )

    result = interface.get_network_info()

    assert result["primary_interface"]["ip_address"] == "192.0.2.10"
    assert result["primary_interface"]["network"] == "192.0.2.0/24"
    assert result["windows_configuration"][0]["DNS"] == ["192.0.2.1"]
    assert "windows_configuration_error" not in result


def test_windows_config_is_cached_without_sharing_mutable_values(monkeypatch):
    calls = []

    def run(*args, **kwargs):
        calls.append(True)
        return SimpleNamespace(
            stdout=json.dumps({
                "InterfaceAlias": "WiFi",
                "Gateway": "192.0.2.1",
                "DNS": "192.0.2.1"
            })
        )

    monkeypatch.setattr(interface.subprocess, "run", run)

    first = interface.get_windows_network_config()
    first[0]["DNS"].clear()
    second = interface.get_windows_network_config()

    assert len(calls) == 1
    assert second[0]["DNS"] == ["192.0.2.1"]


def test_network_information_degrades_with_explicit_powershell_error(monkeypatch):
    monkeypatch.setattr(interface, "get_network_interfaces", lambda: [])
    monkeypatch.setattr(
        interface.subprocess,
        "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            subprocess.CalledProcessError(
                1,
                ["powershell"],
                stderr="NetTCPIP module unavailable"
            )
        )
    )

    result = interface.get_network_info()

    assert result["windows_configuration"] == []
    assert "NetTCPIP module unavailable" in result["windows_configuration_error"]


def test_router_icmp_failure_is_not_reported_as_offline(monkeypatch):
    monkeypatch.setattr(
        diagnostics.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=1, stdout="")
    )

    result = diagnostics.check_router("192.0.2.1")

    assert result["status"] == "degraded"
    assert "does not prove" in result["error"]


def test_oui_lookup_uses_only_local_dataset(tmp_path):
    dataset = tmp_path / "oui.csv"
    dataset.write_text(
        "prefix,manufacturer\nAABBCC,Example Network Devices\nAABBCCD,More Specific Vendor\n",
        encoding="utf-8"
    )

    assert lookup_manufacturer("AA-BB-CC-DD-EE-FF", dataset) == (
        "More Specific Vendor"
    )
    assert lookup_manufacturer("00-00-00-00-00-01", dataset) == "Unknown"

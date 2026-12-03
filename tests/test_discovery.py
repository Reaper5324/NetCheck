import pytest

import network.discovery as discovery


@pytest.fixture
def local_network_info():
    return {
        "primary_interface": {
            "name": "WiFi",
            "ip_address": "192.0.2.1",
            "network": "192.0.2.0/30"
        },
        "windows_configuration": [{
            "InterfaceAlias": "WiFi",
            "Gateway": "192.0.2.2",
            "DNS": ["192.0.2.1"]
        }]
    }


def test_discovery_filters_neighbors_and_persists_results(
    db,
    monkeypatch,
    local_network_info
):
    monkeypatch.setattr(
        discovery,
        "get_network_info",
        lambda: local_network_info
    )
    pinged = []

    def ping_device(ip_address):
        pinged.append(ip_address)
        return False

    monkeypatch.setattr(discovery, "ping_device", ping_device)
    monkeypatch.setattr(discovery, "get_arp_neighbors", lambda _: [
        {
            "IPAddress": "192.0.2.2",
            "LinkLayerAddress": "AA-BB-CC-DD-EE-FF",
            "State": "Reachable"
        },
        {
            "IPAddress": "192.0.2.0",
            "LinkLayerAddress": "AA-BB-CC-DD-EE-01",
            "State": "Reachable"
        },
        {
            "IPAddress": "192.0.2.3",
            "LinkLayerAddress": "AA-BB-CC-DD-EE-02",
            "State": "Reachable"
        },
        {
            "IPAddress": "192.0.2.5",
            "LinkLayerAddress": "AA-BB-CC-DD-EE-03",
            "State": "Reachable"
        },
        {
            "IPAddress": "192.0.2.2",
            "LinkLayerAddress": "01-BB-CC-DD-EE-04",
            "State": "Reachable"
        },
        {
            "IPAddress": "192.0.2.2",
            "LinkLayerAddress": "AA-BB-CC-DD-EE-05",
            "State": "Incomplete"
        }
    ])

    result = discovery.discover_devices()

    assert pinged == ["192.0.2.2"]
    assert result["addresses_tested"] == 1
    assert result["devices_found"] == 1
    assert result["devices"][0]["ip_address"] == "192.0.2.2"
    assert result["devices"][0]["ping_reachable"] is False
    assert result["devices"][0]["manufacturer"] == "Unknown"
    history = db.get_device_history()
    assert len(history) == 1
    assert history[0]["is_gateway"] is True
    assert history[0]["last_ping_reachable"] is False


def test_discovery_rejects_subnets_larger_than_slash_24(
    monkeypatch,
    local_network_info
):
    local_network_info["primary_interface"]["network"] = "192.0.2.0/23"
    monkeypatch.setattr(
        discovery,
        "get_network_info",
        lambda: local_network_info
    )

    with pytest.raises(ValueError, match="too large"):
        discovery.discover_devices()

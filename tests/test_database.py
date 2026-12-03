from datetime import datetime, timedelta, timezone

import pytest


def test_device_upsert_preserves_first_seen_and_latest_scan(db):
    first_seen = datetime(2026, 1, 1, tzinfo=timezone.utc)
    last_seen = first_seen + timedelta(days=2)

    db.save_device_observations(
        [{
            "ip_address": "192.0.2.10",
            "mac_address": "aa:bb:cc:dd:ee:ff",
            "arp_state": "Reachable",
            "ping_reachable": False
        }],
        gateway_ip="192.0.2.10",
        observed_at=first_seen
    )
    db.update_device_friendly_name(1, "Living room")

    db.save_device_observations(
        [{
            "ip_address": "192.0.2.10",
            "mac_address": "AA-BB-CC-DD-EE-FF",
            "arp_state": "Stale",
            "ping_reachable": True
        }],
        gateway_ip="192.0.2.1",
        observed_at=last_seen
    )

    devices = db.get_device_history()
    assert len(devices) == 1
    device = devices[0]
    assert device["first_seen"] == first_seen.isoformat()
    assert device["last_seen"] == last_seen.isoformat()
    assert device["last_arp_state"] == "Stale"
    assert device["last_ping_reachable"] is True
    assert device["is_gateway"] is False
    assert device["friendly_name"] == "Living room"
    assert device["seen_in_latest_scan"] is True

    db.save_device_observations([], observed_at=last_seen + timedelta(days=1))
    device = db.get_device_history()[0]
    assert device["seen_in_latest_scan"] is False
    assert device["last_seen"] == last_seen.isoformat()


def test_friendly_name_update_is_parameterized(db):
    db.save_device_observations([{
        "ip_address": "192.0.2.10",
        "mac_address": "AA-BB-CC-DD-EE-FF"
    }])

    name = "Living room'); DROP TABLE devices;--"
    updated = db.update_device_friendly_name(1, name)

    assert updated["friendly_name"] == name
    assert len(db.get_device_history()) == 1
    assert db.update_device_friendly_name(999, "Missing") is None


def test_latency_history_filters_time_and_preserves_missing_values(db):
    now = datetime(2026, 1, 2, tzinfo=timezone.utc)
    db.save_diagnostics(
        {
            "router": {
                "status": "online",
                "target": "gateway",
                "latency_ms": 8.0
            }
        },
        observed_at=now - timedelta(hours=25)
    )
    db.save_diagnostics(
        {
            "router": {
                "status": "online",
                "target": "gateway",
                "latency_ms": 10.0
            },
            "internet": {
                "status": "offline",
                "target": "8.8.8.8:443",
                "latency_ms": None
            }
        },
        observed_at=now - timedelta(minutes=5)
    )

    history = db.get_latency_history(hours=24, limit=1, now=now)
    assert len(history["data"]) == 1
    assert history["data"][0]["check_type"] == "internet"
    assert history["data"][0]["latency_ms"] is None
    assert history["data"][0]["status"] == "offline"
    assert history["from"] < history["to"]


def test_database_limits_are_validated(db):
    with pytest.raises(ValueError):
        db.get_recent_results(0)
    with pytest.raises(ValueError):
        db.get_device_history(1001)
    with pytest.raises(ValueError):
        db.get_latency_history(hours=721)

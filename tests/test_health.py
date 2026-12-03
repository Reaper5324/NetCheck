from datetime import datetime, timedelta, timezone

import pytest

from network.health import assess_network_health


def _results(router_status="online", latency=20):
    return {
        "router": {
            "status": router_status,
            "target": "gateway",
            "latency_ms": latency if router_status == "online" else None
        },
        "internet": {
            "status": "online",
            "target": "8.8.8.8:443",
            "latency_ms": 35
        },
        "dns": {
            "status": "online",
            "domain": "example.test",
            "latency_ms": 15
        }
    }


def test_health_reports_healthy_components_and_thresholds(db, monkeypatch):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    monkeypatch.setenv("NETCHECK_HEALTH_LATENCY_WARN_MS", "100")
    db.save_diagnostics(_results(), observed_at=now)

    health = assess_network_health(now=now + timedelta(seconds=1))

    assert health["overall_status"] == "Healthy"
    assert health["components"]["router"]["status"] == "Healthy"
    assert health["thresholds"]["latency_warning_ms"] == 100
    assert health["last_successful_monitoring_timestamp"] == now.isoformat()


def test_health_degrades_for_repeated_failures_and_high_latency(
    db,
    monkeypatch
):
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)
    monkeypatch.setenv("NETCHECK_HEALTH_LATENCY_WARN_MS", "100")
    db.save_diagnostics(
        _results(router_status="degraded"),
        observed_at=now - timedelta(minutes=2)
    )
    db.save_diagnostics(
        _results(router_status="degraded"),
        observed_at=now - timedelta(minutes=1)
    )
    db.save_diagnostics(
        _results(latency=150),
        observed_at=now
    )

    health = assess_network_health(now=now + timedelta(seconds=1))

    assert health["overall_status"] == "Degraded"
    assert health["components"]["router"]["recent_failures"] == 2
    assert health["components"]["router"]["status"] == "Degraded"
    assert health["components"]["router"]["latency_ms"] == 150
    assert health["problems"]


def test_health_is_unknown_without_recent_measurements(db):
    health = assess_network_health(now=datetime(2026, 1, 1, tzinfo=timezone.utc))

    assert health["overall_status"] == "Unknown"
    assert all(
        component["status"] == "Unknown"
        for component in health["components"].values()
    )


def test_invalid_health_threshold_is_explicit(db, monkeypatch):
    monkeypatch.setenv("NETCHECK_HEALTH_WINDOW_MINUTES", "0")

    with pytest.raises(ValueError, match="between 1 and 1440"):
        assess_network_health()

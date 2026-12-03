import asyncio

import httpx
import pytest


@pytest.fixture
def api_request(db):
    import main

    async def request(method, path, **kwargs):
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://netcheck.test"
        ) as client:
            return await client.request(method, path, **kwargs)

    def run(method, path, **kwargs):
        return asyncio.run(request(method, path, **kwargs))

    return run


def test_dashboard_and_existing_health_api(api_request, monkeypatch):
    import main

    monkeypatch.setattr(
        main,
        "assess_network_health",
        lambda: {"overall_status": "Healthy"}
    )

    page = api_request("GET", "/")
    health = api_request("GET", "/api/health")
    assessment = api_request("GET", "/api/health/assessment")

    assert page.status_code == 200
    assert "NetCheck Home" in page.text
    assert health.json()["status"] == "running"
    assert assessment.json()["overall_status"] == "Healthy"


def test_known_device_and_friendly_name_api(api_request, db):
    db.save_device_observations([{
        "ip_address": "192.0.2.10",
        "mac_address": "AA-BB-CC-DD-EE-FF"
    }])

    devices = api_request("GET", "/api/devices/known")
    updated = api_request(
        "PATCH",
        "/api/devices/1",
        json={"friendly_name": "Office laptop"}
    )
    saved = api_request("GET", "/api/devices/known")

    assert devices.status_code == 200
    assert devices.json()[0]["manufacturer"] == "Unknown"
    assert updated.json()["friendly_name"] == "Office laptop"
    assert saved.json()[0]["friendly_name"] == "Office laptop"


def test_invalid_device_name_and_id_are_rejected(api_request, db):
    db.save_device_observations([{
        "ip_address": "192.0.2.10",
        "mac_address": "AA-BB-CC-DD-EE-FF"
    }])

    invalid_name = api_request(
        "PATCH",
        "/api/devices/1",
        json={"friendly_name": "bad\nname"}
    )
    missing_device = api_request(
        "PATCH",
        "/api/devices/999",
        json={"friendly_name": "Unknown"}
    )
    invalid_id = api_request(
        "PATCH",
        "/api/devices/0",
        json={"friendly_name": "Unknown"}
    )

    assert invalid_name.status_code == 422
    assert missing_device.status_code == 404
    assert invalid_id.status_code == 422


def test_latency_api_validates_range_and_returns_points(api_request, db):
    invalid = api_request("GET", "/api/history/latency?hours=0")
    valid = api_request("GET", "/api/history/latency?hours=24&limit=2")

    assert invalid.status_code == 422
    assert valid.status_code == 200
    assert valid.json()["data"] == []


def test_existing_device_scan_api_is_preserved(api_request, monkeypatch):
    import main

    monkeypatch.setattr(
        main,
        "discover_devices",
        lambda: {
            "network": "192.0.2.0/24",
            "addresses_tested": 1,
            "devices_found": 0,
            "devices": []
        }
    )

    response = api_request("GET", "/api/devices")
    assert response.status_code == 200
    assert response.json()["devices_found"] == 0


def test_device_scan_error_is_a_service_unavailable_response(
    api_request,
    monkeypatch
):
    import main

    def fail_scan():
        raise RuntimeError("No primary interface")

    monkeypatch.setattr(main, "discover_devices", fail_scan)
    response = api_request("GET", "/api/devices")

    assert response.status_code == 503
    assert response.json()["detail"] == "No primary interface"


def test_app_lifespan_starts_and_stops_monitoring(db, monkeypatch):
    import main

    stopped = []

    async def idle_monitoring_loop(stop_event):
        await stop_event.wait()
        stopped.append(True)

    monkeypatch.setattr(main, "monitoring_loop", idle_monitoring_loop)

    async def run_lifespan():
        async with main.app.router.lifespan_context(main.app):
            assert not main.app.state.monitoring_task.done()

    asyncio.run(run_lifespan())
    assert stopped == [True]

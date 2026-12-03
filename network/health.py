import os
from datetime import datetime, timezone

from database.db import get_health_measurements

CHECK_TYPES = ("router", "internet", "dns")


def _read_thresholds():
    try:
        latency_warning_ms = float(
            os.getenv("NETCHECK_HEALTH_LATENCY_WARN_MS", "150")
        )
        failure_window_minutes = int(
            os.getenv("NETCHECK_HEALTH_WINDOW_MINUTES", "5")
        )
        failure_count_threshold = int(
            os.getenv("NETCHECK_HEALTH_FAILURE_COUNT", "2")
        )
    except ValueError as error:
        raise ValueError("Invalid NetCheck health threshold environment value") from error

    if latency_warning_ms <= 0:
        raise ValueError("NETCHECK_HEALTH_LATENCY_WARN_MS must be positive")
    if not 1 <= failure_window_minutes <= 1440:
        raise ValueError(
            "NETCHECK_HEALTH_WINDOW_MINUTES must be between 1 and 1440"
        )
    if failure_count_threshold < 1:
        raise ValueError("NETCHECK_HEALTH_FAILURE_COUNT must be at least 1")

    return {
        "latency_warning_ms": latency_warning_ms,
        "failure_window_minutes": failure_window_minutes,
        "failure_count_threshold": failure_count_threshold
    }


def assess_network_health(now=None):
    timestamp = now or datetime.now(timezone.utc)
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    timestamp = timestamp.astimezone(timezone.utc)
    thresholds = _read_thresholds()
    measurements, last_success = get_health_measurements(
        thresholds["failure_window_minutes"],
        now=timestamp
    )

    latest = {}
    failures = {check_type: 0 for check_type in CHECK_TYPES}
    for measurement in measurements:
        check_type = measurement["check_type"]
        if check_type not in failures:
            continue
        if check_type not in latest:
            latest[check_type] = measurement
        if measurement["status"].lower() != "online":
            failures[check_type] += 1

    components = {}
    problems = []
    for check_type in CHECK_TYPES:
        measurement = latest.get(check_type)
        if measurement is None:
            components[check_type] = {
                "status": "Unknown",
                "probe_status": None,
                "latency_ms": None,
                "last_checked": None,
                "recent_failures": 0
            }
            problems.append(
                f"No {check_type} measurement in the last "
                f"{thresholds['failure_window_minutes']} minutes."
            )
            continue

        probe_status = measurement["status"].lower()
        latency_ms = measurement["latency_ms"]
        reasons = []
        if probe_status != "online":
            reasons.append(f"Latest {check_type} probe reported {probe_status}.")
        if failures[check_type] >= thresholds["failure_count_threshold"]:
            reasons.append(
                f"{failures[check_type]} failed {check_type} checks in the "
                f"last {thresholds['failure_window_minutes']} minutes."
            )
        if (
            latency_ms is not None
            and latency_ms > thresholds["latency_warning_ms"]
        ):
            reasons.append(
                f"{check_type.capitalize()} latency was {latency_ms:.1f} ms "
                f"(warning threshold: "
                f"{thresholds['latency_warning_ms']:.1f} ms)."
            )

        component_status = "Degraded" if reasons else "Healthy"
        if reasons:
            problems.extend(reasons)
        components[check_type] = {
            "status": component_status,
            "probe_status": probe_status,
            "latency_ms": latency_ms,
            "last_checked": measurement["timestamp"],
            "recent_failures": failures[check_type]
        }

    available = [latest.get(check_type) for check_type in CHECK_TYPES]
    if all(measurement is None for measurement in available):
        overall_status = "Unknown"
    elif all(
        measurement is not None
        and measurement["status"].lower() in ("offline", "error", "degraded")
        for measurement in available
    ):
        overall_status = "Offline"
        problems.append(
            "All three connectivity probes failed in the assessment window. "
            "This suggests an outage; probe failures alone cannot identify its cause."
        )
    elif any(measurement is None for measurement in available):
        overall_status = "Degraded"
    elif any(
        component["status"] == "Degraded"
        for component in components.values()
    ):
        overall_status = "Degraded"
    else:
        overall_status = "Healthy"

    return {
        "overall_status": overall_status,
        "components": components,
        "problems": problems,
        "thresholds": thresholds,
        "last_successful_monitoring_timestamp": last_success,
        "timestamp": timestamp.isoformat()
    }

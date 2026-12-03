import ipaddress
import json
import os
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

DB_PATH = Path(
    os.getenv(
        "NETCHECK_DB_PATH",
        str(Path(__file__).resolve().parents[1] / "netcheck.db")
    )
).expanduser().resolve()


@contextmanager
def get_connection():
    connection = sqlite3.connect(DB_PATH, timeout=30)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def _utc_timestamp(value=None):
    timestamp = value or datetime.now(timezone.utc)
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=timezone.utc)
    return timestamp.astimezone(timezone.utc).isoformat()


def normalize_mac_address(mac_address):
    compact = re.sub(r"[-:.]", "", str(mac_address))
    if not re.fullmatch(r"[0-9A-Fa-f]{12}", compact):
        raise ValueError(f"Invalid MAC address: {mac_address!r}")
    return "-".join(
        compact[index:index + 2].upper()
        for index in range(0, 12, 2)
    )


def init_db():
    with get_connection() as connection:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS monitoring_results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                check_type TEXT NOT NULL,
                target TEXT,
                status TEXT NOT NULL,
                latency_ms REAL,
                details TEXT
            )
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_monitoring_timestamp
            ON monitoring_results(timestamp, id)
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_monitoring_type_timestamp
            ON monitoring_results(check_type, timestamp, id)
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_monitoring_status_timestamp
            ON monitoring_results(status, timestamp)
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS device_discovery_runs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                completed_at TEXT NOT NULL
            )
        """)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS devices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ip_address TEXT NOT NULL,
                mac_address TEXT NOT NULL,
                first_seen TEXT NOT NULL,
                last_seen TEXT NOT NULL,
                last_arp_state TEXT NOT NULL DEFAULT 'Unknown',
                last_ping_reachable INTEGER
                    CHECK (last_ping_reachable IS NULL OR last_ping_reachable IN (0, 1)),
                is_gateway INTEGER NOT NULL DEFAULT 0
                    CHECK (is_gateway IN (0, 1)),
                friendly_name TEXT,
                last_seen_scan_id INTEGER,
                UNIQUE (ip_address, mac_address),
                FOREIGN KEY (last_seen_scan_id)
                    REFERENCES device_discovery_runs(id)
            )
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_devices_last_seen
            ON devices(last_seen, id)
        """)

        legacy_exists = connection.execute("""
            SELECT 1 FROM sqlite_master
            WHERE type = 'table' AND name = 'device_observations'
        """).fetchone()
        if legacy_exists:
            _migrate_legacy_device_observations(connection)


def _migrate_legacy_device_observations(connection):
    columns = {
        row["name"]
        for row in connection.execute(
            "PRAGMA table_info(device_observations)"
        ).fetchall()
    }
    required = {
        "ip_address",
        "mac_address",
        "first_seen",
        "last_seen",
        "arp_state",
        "ping_reachable"
    }
    if not required.issubset(columns):
        raise RuntimeError(
            "The existing device_observations table has an unsupported schema"
        )

    rows = connection.execute("""
        SELECT ip_address, mac_address, first_seen, last_seen,
               arp_state, ping_reachable
        FROM device_observations
    """).fetchall()
    for row in rows:
        ip_address = ipaddress.ip_address(row["ip_address"]).compressed
        mac_address = normalize_mac_address(row["mac_address"])
        connection.execute("""
            INSERT INTO devices (
                ip_address, mac_address, first_seen, last_seen,
                last_arp_state, last_ping_reachable
            )
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(ip_address, mac_address) DO NOTHING
        """, (
            ip_address,
            mac_address,
            row["first_seen"],
            row["last_seen"],
            row["arp_state"] or "Unknown",
            row["ping_reachable"]
        ))


def save_diagnostics(results, observed_at=None):
    timestamp = _utc_timestamp(observed_at)
    records = []

    for check_type, result in results.items():
        if not isinstance(result, dict):
            raise TypeError(f"Diagnostic result {check_type!r} must be a mapping")
        records.append((
            timestamp,
            check_type,
            result.get("target") or result.get("domain"),
            result.get("status", "unknown"),
            result.get("latency_ms"),
            json.dumps(result)
        ))

    if not records:
        return

    with get_connection() as connection:
        connection.executemany("""
            INSERT INTO monitoring_results
            (timestamp, check_type, target, status, latency_ms, details)
            VALUES (?, ?, ?, ?, ?, ?)
        """, records)


def get_recent_results(limit=50):
    if not 1 <= limit <= 500:
        raise ValueError("limit must be between 1 and 500")

    with get_connection() as connection:
        rows = connection.execute("""
            SELECT *
            FROM monitoring_results
            ORDER BY timestamp DESC, id DESC
            LIMIT ?
        """, (limit,)).fetchall()

    return [dict(row) for row in rows]


def save_device_observations(devices, gateway_ip=None, observed_at=None):
    init_db()
    timestamp = _utc_timestamp(observed_at)
    normalized_gateway = (
        ipaddress.ip_address(gateway_ip).compressed if gateway_ip else None
    )
    records_by_identity = {}

    for device in devices:
        ip_address = ipaddress.ip_address(
            device["ip_address"]
        ).compressed
        mac_address = normalize_mac_address(device["mac_address"])
        identity = (ip_address, mac_address)
        ping_reachable = device.get("ping_reachable")
        records_by_identity[identity] = (
            ip_address,
            mac_address,
            timestamp,
            device.get("arp_state") or "Unknown",
            None if ping_reachable is None else int(bool(ping_reachable)),
            int(ip_address == normalized_gateway)
        )

    with get_connection() as connection:
        cursor = connection.execute(
            "INSERT INTO device_discovery_runs (completed_at) VALUES (?)",
            (timestamp,)
        )
        scan_id = cursor.lastrowid
        connection.executemany("""
            INSERT INTO devices (
                ip_address, mac_address, first_seen, last_seen,
                last_arp_state, last_ping_reachable, is_gateway,
                last_seen_scan_id
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(ip_address, mac_address)
            DO UPDATE SET
                last_seen = excluded.last_seen,
                last_arp_state = excluded.last_arp_state,
                last_ping_reachable = excluded.last_ping_reachable,
                is_gateway = excluded.is_gateway,
                last_seen_scan_id = excluded.last_seen_scan_id
        """, [
            (
                ip_address,
                mac_address,
                timestamp,
                timestamp,
                arp_state,
                ping_reachable,
                is_gateway,
                scan_id
            )
            for (
                ip_address,
                mac_address,
                timestamp,
                arp_state,
                ping_reachable,
                is_gateway
            ) in records_by_identity.values()
        ])


def get_device_history(limit=100):
    if not 1 <= limit <= 1000:
        raise ValueError("limit must be between 1 and 1000")

    with get_connection() as connection:
        latest_scan = connection.execute(
            "SELECT MAX(id) FROM device_discovery_runs"
        ).fetchone()[0]
        rows = connection.execute("""
            SELECT devices.*,
                CASE WHEN last_seen_scan_id = ? THEN 1 ELSE 0 END
                    AS seen_in_latest_scan
            FROM devices
            ORDER BY last_seen DESC, id DESC
            LIMIT ?
        """, (latest_scan, limit)).fetchall()

    results = [dict(row) for row in rows]
    for device in results:
        device["is_gateway"] = bool(device["is_gateway"])
        device["seen_in_latest_scan"] = bool(
            device["seen_in_latest_scan"]
        )
        if device["last_ping_reachable"] is not None:
            device["last_ping_reachable"] = bool(
                device["last_ping_reachable"]
            )
    return results


def update_device_friendly_name(device_id, friendly_name):
    with get_connection() as connection:
        cursor = connection.execute("""
            UPDATE devices
            SET friendly_name = ?
            WHERE id = ?
        """, (friendly_name, device_id))
        if cursor.rowcount == 0:
            return None

        row = connection.execute(
            "SELECT * FROM devices WHERE id = ?",
            (device_id,)
        ).fetchone()
    return dict(row)


def get_health_measurements(window_minutes, now=None):
    cutoff = _utc_timestamp(
        (now or datetime.now(timezone.utc))
        - timedelta(minutes=window_minutes)
    )
    with get_connection() as connection:
        rows = connection.execute("""
            SELECT id, timestamp, check_type, status, latency_ms
            FROM monitoring_results
            WHERE timestamp >= ?
              AND check_type IN ('router', 'internet', 'dns')
            ORDER BY timestamp DESC, id DESC
        """, (cutoff,)).fetchall()
        last_success = connection.execute("""
            SELECT MAX(timestamp)
            FROM monitoring_results
            WHERE status = 'online'
        """).fetchone()[0]
    return [dict(row) for row in rows], last_success


def get_latency_history(hours=24, limit=5000, now=None):
    if not 1 <= hours <= 720:
        raise ValueError("hours must be between 1 and 720")
    if not 1 <= limit <= 10000:
        raise ValueError("limit must be between 1 and 10000")

    end = now or datetime.now(timezone.utc)
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    end = end.astimezone(timezone.utc)
    start = end - timedelta(hours=hours)
    start_text = start.isoformat()

    with get_connection() as connection:
        rows = connection.execute("""
            SELECT id, timestamp, check_type, status, latency_ms
            FROM (
                SELECT id, timestamp, check_type, status, latency_ms
                FROM monitoring_results
                WHERE timestamp >= ?
                  AND check_type IN ('router', 'internet', 'dns')
                ORDER BY timestamp DESC, id DESC
                LIMIT ?
            )
            ORDER BY timestamp ASC, id ASC
        """, (start_text, limit)).fetchall()

    return {
        "from": start_text,
        "to": end.isoformat(),
        "hours": hours,
        "data": [dict(row) for row in rows]
    }

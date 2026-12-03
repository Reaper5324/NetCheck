import subprocess
import re
import socket
import time

from network.interface import get_network_info

def check_router(gateway):
    if not gateway:
        return {
            "status": "unknown",
            "target": None,
            "latency_ms": None,
            "error": "No gateway found"
        }

    try:
        result = subprocess.run(
            ["ping", "-n", "1", "-w", "1000", gateway],
            capture_output=True,
            text=True,
            timeout=3
        )
        if result.returncode != 0:
            return {
                "status": "degraded",
                "target": gateway,
                "latency_ms": None,
                "error": "No ICMP response; this does not prove the router is offline"
            }

        match = re.search(
            r"time[=<]\s*(\d+)ms",
            result.stdout,
            re.IGNORECASE
        )
        latency = float(match.group(1)) if match else None

        return {
            "status": "online",
            "target": gateway,
            "latency_ms": latency,
            "method": "ICMP"
        }

    except subprocess.TimeoutExpired:
        return {
            "status": "degraded",
            "target": gateway,
            "latency_ms": None,
            "error": "ICMP probe timed out; this does not prove the router is offline"
        }
    except OSError as error:
        return {
            "status": "error",
            "target": gateway,
            "latency_ms": None,
            "error": str(error)
        }



def check_internet(host="8.8.8.8", port=443):
    """Test external connectivity using TCP."""

    start = time.perf_counter()

    try:
        with socket.create_connection((host, port), timeout=4):
            latency = (time.perf_counter() - start) * 1000

        return {
            "status": "online",
            "target": f"{host}:{port}",
            "latency_ms": round(latency, 2),
            "method": "TCP"
        }
    except OSError as error:
        return {
            "status": "offline",
            "target": f"{host}:{port}",
            "latency_ms": None,
            "error": str(error)
        }

def check_dns(domain="google.com"):
    """Test DNS resolution and measure its duration."""

    start = time.perf_counter()

    try:
        addresses = socket.getaddrinfo(
            domain,
            None,
            family=socket.AF_INET
        )

        latency = (time.perf_counter() - start) * 1000

        resolved_addresses = sorted({
            item[4][0] for item in addresses
        })

        return {
            "status": "online",
            "domain": domain,
            "resolved_addresses": resolved_addresses,
            "latency_ms": round(latency, 2),
            "method": "DNS"
        }

    except socket.gaierror as error:
        return {
            "status": "offline",
            "domain": domain,
            "resolved_addresses": [],
            "latency_ms": None,
            "error": str(error)
        }


def run_diagnostics():
    """Run all initial connectivity checks."""

    network = get_network_info()
    config = network["windows_configuration"]

    gateway = config[0]["Gateway"] if config else None

    results = {
        "router": check_router(gateway),
        "internet": check_internet(),
        "dns": check_dns()
    }
    if network.get("windows_configuration_error"):
        results["router"]["configuration_error"] = network[
            "windows_configuration_error"
        ]
    return results
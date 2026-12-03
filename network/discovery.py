
import ipaddress
import json
import subprocess

from concurrent.futures import ThreadPoolExecutor, as_completed

from database.db import normalize_mac_address, save_device_observations
from network.interface import get_network_info
from network.oui import lookup_manufacturer


def ping_device(ip_address):
    """Attempt one ICMP ping to a local device."""

    try:
        result = subprocess.run(
            ["ping", "-n", "1", "-w", "500", ip_address],
            capture_output=True,
            text=True,
            timeout=3
        )

        return result.returncode == 0

    except (subprocess.TimeoutExpired, OSError):
        return False


def get_arp_neighbors(interface_name):
    """Retrieve Windows IPv4 neighbour information."""

    if any(ord(character) < 32 for character in interface_name):
        raise ValueError("Invalid network interface name")
    escaped_interface_name = interface_name.replace("'", "''")
    command = [
        "powershell",
        "-NoProfile",
        "-NonInteractive",
        "-Command",
        (
            f"Get-NetNeighbor -InterfaceAlias '{escaped_interface_name}' "
            "-AddressFamily IPv4 | "
            "Select-Object IPAddress,LinkLayerAddress,State | "
            "ConvertTo-Json -Compress"
        )
    ]

    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=10,
        check=True
    )

    if not result.stdout.strip():
        return []

    data = json.loads(result.stdout)

    if isinstance(data, dict):
        data = [data]

    return data


def discover_devices():
    """Discover visible devices on the primary local subnet."""

    network_info = get_network_info()
    primary = network_info["primary_interface"]

    if not primary:
        configuration_error = network_info.get(
            "windows_configuration_error"
        )
        if configuration_error:
            raise RuntimeError(configuration_error)
        raise RuntimeError("No primary network interface found")

    if not primary.get("network"):
        raise RuntimeError("The primary interface has no IPv4 subnet")
    network = ipaddress.ip_network(primary["network"], strict=False)

    # Keep discovery conservative: only scan /24 or smaller networks.
    if network.prefixlen < 24:
        raise ValueError(
            f"Network {network} is too large for automatic discovery"
        )

    local_ip = primary["ip_address"]
    interface_name = primary["name"]

    targets = [
        str(ip)
        for ip in network.hosts()
        if str(ip) != local_ip
    ]

    ping_results = {}

    # Limit concurrency to avoid flooding the local network.
    with ThreadPoolExecutor(max_workers=32) as executor:

        futures = {
            executor.submit(ping_device, ip): ip
            for ip in targets
        }

        for future in as_completed(futures):
            ip = futures[future]
            ping_results[ip] = future.result()

    neighbors = get_arp_neighbors(interface_name)

    devices = {}

    for neighbor in neighbors:

        ip = neighbor.get("IPAddress")
        mac = neighbor.get("LinkLayerAddress")
        state = neighbor.get("State", "Unknown")

        if not ip or not mac:
            continue

        # Exclude invalid, broadcast and multicast MAC addresses.
        try:
            normalized_mac = normalize_mac_address(mac)
        except ValueError:
            continue

        if normalized_mac in (
            "00-00-00-00-00-00",
            "FF-FF-FF-FF-FF-FF"
        ):
            continue
        if int(normalized_mac[:2], 16) & 1:
            continue

        # Windows may return numeric neighbour states.
        state_mapping = {
            0: "Unreachable",
            1: "Incomplete",
            2: "Probe",
            3: "Delay",
            4: "Stale",
            5: "Reachable",
            6: "Permanent"
        }

        if isinstance(state, int):
            state = state_mapping.get(state, f"Unknown ({state})")

        if state in ("Incomplete", "Unreachable"):
            continue

        try:
            parsed_ip = ipaddress.ip_address(ip)

            if parsed_ip not in network:
                continue

             # Exclude network and broadcast addresses.
            if parsed_ip == network.network_address:
                continue

            if parsed_ip == network.broadcast_address:
                continue

        except ValueError:
            continue

        if ip == local_ip:
            continue

        normalized_ip = parsed_ip.compressed
        device = {
            "ip_address": normalized_ip,
            "mac_address": normalized_mac,
            "arp_state": state,
            "ping_reachable": ping_results.get(normalized_ip, False),
            "discovery_method": "ARP",
            "manufacturer": lookup_manufacturer(normalized_mac)
        }
        devices[(device["ip_address"], device["mac_address"])] = device

    discovered_devices = sorted(
        devices.values(),
        key=lambda device: ipaddress.ip_address(device["ip_address"])
    )
    gateway = (
        network_info["windows_configuration"][0].get("Gateway")
        if network_info["windows_configuration"]
        else None
    )
    save_device_observations(discovered_devices, gateway_ip=gateway)

    return {
        "network": str(network),
        "local_interface": interface_name,
        "local_ip": local_ip,
        "addresses_tested": len(targets),
        "devices_found": len(discovered_devices),
        "devices": discovered_devices
    }

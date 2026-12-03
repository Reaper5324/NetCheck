
import copy
import psutil
import socket
import ipaddress
import subprocess
import json
import logging
import time
from threading import Lock


class WindowsNetworkConfigError(RuntimeError):
    """Raised when Windows network configuration cannot be read."""


logger = logging.getLogger(__name__)
_WINDOWS_CONFIG_CACHE_SECONDS = 30
_WINDOWS_CONFIG_ERROR_CACHE_SECONDS = 5
_windows_config_lock = Lock()
_windows_config_cache = None
_windows_config_cache_error = None
_windows_config_cache_expires_at = 0


def get_network_interfaces():
    interfaces = psutil.net_if_addrs()
    stats = psutil.net_if_stats()

    results = []

    for name, addresses in interfaces.items():

        info = {
            "name": name,
            "is_up": stats[name].isup if name in stats else False,
            "ip_address": None,
            "netmask": None,
            "network": None,
            "broadcast": None,
            "mac_address": None
        }

        for address in addresses:

            if address.family == socket.AF_INET:
                info["ip_address"] = address.address
                info["netmask"] = address.netmask
                info["broadcast"] = address.broadcast

                if address.address and address.netmask:
                    network = ipaddress.ip_interface(
                        f"{address.address}/{address.netmask}"
                    ).network

                    info["network"] = str(network)

            elif address.family == psutil.AF_LINK:
                info["mac_address"] = address.address

        results.append(info)

    return results


def _parse_windows_network_config(output):
    if not output.strip():
        return []

    data = json.loads(output)
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list) or not all(
        isinstance(item, dict) for item in data
    ):
        raise ValueError("Unexpected Get-NetIPConfiguration output")

    for item in data:
        dns = item.get("DNS", [])
        if isinstance(dns, str):
            item["DNS"] = [dns]
        elif isinstance(dns, dict) and "value" in dns:
            item["DNS"] = dns["value"]
    return data


def _cache_windows_config(data=None, error=None, duration=0):
    global _windows_config_cache
    global _windows_config_cache_error
    global _windows_config_cache_expires_at
    _windows_config_cache = copy.deepcopy(data)
    _windows_config_cache_error = error
    _windows_config_cache_expires_at = time.monotonic() + duration


def clear_windows_network_config_cache():
    with _windows_config_lock:
        _cache_windows_config()


def _text_output(value):
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value or ""


def get_windows_network_config():
    global _windows_config_cache
    global _windows_config_cache_error
    global _windows_config_cache_expires_at

    with _windows_config_lock:
        if time.monotonic() < _windows_config_cache_expires_at:
            if _windows_config_cache_error:
                raise WindowsNetworkConfigError(
                    _windows_config_cache_error
                )
            return copy.deepcopy(_windows_config_cache or [])

        command = [
            "powershell",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            """
            Get-NetIPConfiguration |
            Where-Object {$_.IPv4DefaultGateway -ne $null} |
            Select-Object InterfaceAlias,
            @{Name='Gateway';Expression={$_.IPv4DefaultGateway.NextHop}},
            @{Name='DNS';Expression={@($_.DNSServer.ServerAddresses)}} |
            ConvertTo-Json -Depth 4 -Compress
            """
        ]
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                check=True,
                timeout=10
            )
        except subprocess.TimeoutExpired as error:
            output = _text_output(error.stdout)
            if output.strip():
                try:
                    data = _parse_windows_network_config(output)
                except (json.JSONDecodeError, ValueError):
                    data = None
                if data is not None:
                    logger.warning(
                        "Get-NetIPConfiguration timed out after returning "
                        "valid configuration"
                    )
                    _cache_windows_config(
                        data,
                        duration=_WINDOWS_CONFIG_CACHE_SECONDS
                    )
                    return copy.deepcopy(data)
            details = _text_output(error.stderr).strip()
            message = "Get-NetIPConfiguration timed out after 10 seconds"
            if details:
                message = f"{message}: {details}"
            _cache_windows_config(
                error=message,
                duration=_WINDOWS_CONFIG_ERROR_CACHE_SECONDS
            )
            raise WindowsNetworkConfigError(message) from error
        except (subprocess.CalledProcessError, OSError) as error:
            if isinstance(error, subprocess.CalledProcessError):
                details = _text_output(error.stderr or error.stdout).strip()
                message = (
                    "Get-NetIPConfiguration exited with status "
                    f"{error.returncode}"
                )
            else:
                details = str(error)
                message = "Unable to run Get-NetIPConfiguration"
            if details:
                message = f"{message}: {details}"
            _cache_windows_config(
                error=message,
                duration=_WINDOWS_CONFIG_ERROR_CACHE_SECONDS
            )
            raise WindowsNetworkConfigError(message) from error

        try:
            data = _parse_windows_network_config(result.stdout)
        except (json.JSONDecodeError, ValueError) as error:
            message = f"Could not parse Get-NetIPConfiguration output: {error}"
            _cache_windows_config(
                error=message,
                duration=_WINDOWS_CONFIG_ERROR_CACHE_SECONDS
            )
            raise WindowsNetworkConfigError(message) from error

        _cache_windows_config(
            data,
            duration=_WINDOWS_CONFIG_CACHE_SECONDS
        )
        return copy.deepcopy(data)


def get_network_info():

    interfaces = get_network_interfaces()
    configuration_error = None
    try:
        windows_config = get_windows_network_config()
    except WindowsNetworkConfigError as error:
        windows_config = []
        configuration_error = str(error)

    primary_network = None

    if windows_config:
        primary_name = windows_config[0]["InterfaceAlias"]

        for interface in interfaces:
            if interface["name"] == primary_name:
                primary_network = interface
                break

    network_info = {
        "primary_interface": primary_network,
        "interfaces": interfaces,
        "windows_configuration": windows_config
    }
    if configuration_error:
        network_info["windows_configuration_error"] = configuration_error
    return network_info

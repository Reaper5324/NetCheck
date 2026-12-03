# NetCheck Home

NetCheck Home is a local Windows dashboard for network diagnostics, periodic
connectivity monitoring, and manually requested neighbour-cache discovery.
It uses FastAPI, SQLite, `psutil`, Windows PowerShell networking cmdlets, and a
vanilla HTML/CSS/JavaScript dashboard.

The application binds to `127.0.0.1` by default. It does not collect router
credentials, contact a manufacturer lookup service, or identify the person
using a device.

## Features

- Active IPv4 interface, subnet, gateway, DNS, and MAC address information.
- Router ICMP, internet TCP, and DNS checks with latency measurements.
- A configurable health assessment based on recent measurements.
- Automatic monitoring every 30 seconds with SQLite history.
- Manual discovery limited to the configured local `/24` or smaller subnet.
- Persistent device observations, first/last-seen times, gateway flag, and
  optional user-assigned friendly names.
- Optional manufacturer labels from a locally maintained OUI CSV; missing
  entries are shown as `Unknown`.
- Historical latency API and native SVG charts with selectable time ranges.

## Architecture

- `main.py` defines the FastAPI application, API routes, and application
  lifespan.
- `network/interface.py` reads interface and Windows network configuration.
- `network/diagnostics.py` performs router, internet, and DNS checks.
- `network/discovery.py` performs the user-triggered local neighbour scan.
- `network/health.py` assesses recent stored results and configured thresholds.
- `network/oui.py` reads an optional local manufacturer-prefix dataset.
- `monitoring/monitor.py` serializes and stores monitoring cycles.
- `database/db.py` owns SQLite schemas, migrations, queries, and upserts.
- `templates/index.html` contains the responsive dashboard and SVG chart.
- `tests/` contains automated tests with network operations mocked.

## Project structure

```text
NetCheck/
├── main.py
├── database/
│   └── db.py
├── monitoring/
│   └── monitor.py
├── network/
│   ├── diagnostics.py
│   ├── discovery.py
│   ├── health.py
│   ├── interface.py
│   └── oui.py
├── templates/
│   └── index.html
├── tests/
├── requirements.txt
└── README.md
```

## Installation

Python 3.15 is the target runtime. From PowerShell in the project directory:

```powershell
py -3.15 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

If Python 3.15 is registered under a different launcher tag, use the matching
`py -3.x` command.

## Run the application

```powershell
Set-Location C:\Users\User\Downloads\NetCheck
.\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000` in a browser. Stop the server with `Ctrl+C`.
The default monitor interval is 30 seconds. It can be changed before startup:

```powershell
$env:NETCHECK_MONITOR_INTERVAL_SECONDS = "30"
```

Do not bind this application to `0.0.0.0` or expose it to a LAN or the internet.
It has no authentication or authorization layer.

## Configuration

Health assessment thresholds can be configured before starting Uvicorn:

```powershell
$env:NETCHECK_HEALTH_LATENCY_WARN_MS = "150"
$env:NETCHECK_HEALTH_WINDOW_MINUTES = "5"
$env:NETCHECK_HEALTH_FAILURE_COUNT = "2"
```

The default database path is `netcheck.db` in the project root. To use a
different local file:

```powershell
$env:NETCHECK_DB_PATH = "C:\Users\User\AppData\Local\NetCheck\netcheck.db"
```

Defaults warn when a successful probe exceeds 150 ms, count failures within a
5-minute window, and mark repeated failures at two or more. These are warning
thresholds, not proof of a fault. All three probes failing in the window yields
an overall `Offline` assessment with a caveat; an ICMP failure by itself is
reported as degraded and does not prove that the router or a device is offline.

### Optional local OUI data

No manufacturer dataset is bundled. To add one, create `data\oui.csv` with
columns `prefix,manufacturer`, for example:

```csv
prefix,manufacturer
A1B2C3,Example Vendor Name
A1B2C3D,More Specific Vendor Name
```

Prefixes may contain 6, 7, 9, or 12 hexadecimal digits and may use common
separators. The longest matching prefix is used. Missing or invalid MAC
addresses and unmatched prefixes display `Unknown`. The lookup is local and
does not transmit MAC addresses to third parties. Restart the application
after updating the CSV.

## API

FastAPI's interactive API documentation is available at `http://127.0.0.1:8000/docs`.

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/health` | Application liveness |
| `GET` | `/api/health/assessment` | Component health, recent failures, thresholds, and last successful measurement |
| `GET` | `/api/network` | Interface and Windows network configuration |
| `GET` | `/api/diagnostics` | Run router, internet, and DNS probes |
| `GET` | `/api/history?limit=50` | Recent monitoring records; limit is 1–500 |
| `GET` | `/api/history/latency?hours=24&limit=5000` | Time-filtered chart measurements; hours is 1–720 |
| `GET` | `/api/devices` | Manually scan the configured local subnet and persist observations |
| `GET` | `/api/devices/known?limit=100` | Retrieve saved devices; limit is 1–1000 |
| `PATCH` | `/api/devices/{device_id}` | Set or clear a friendly name with `{"friendly_name":"Office laptop"}` |
| `POST` | `/api/monitor/run` | Run and store one monitoring cycle |

`GET /api/devices` is intentionally a scan action to preserve the existing
endpoint. It should only be called when the user requests discovery.

## Database

The SQLite database is `netcheck.db` in the project root.

- `monitoring_results` stores timestamped router, internet, and DNS results.
- `devices` stores a unique IP/MAC observation with first and last seen
  timestamps, latest ARP state, the latest ICMP response flag, gateway status,
  friendly name, and the most recent discovery scan.
- `device_discovery_runs` identifies the latest successful manual scan. A
  previously known device absent from that scan is retained and marked as not
  seen in the latest scan; records are not deleted.

All timestamps are stored as timezone-aware UTC ISO 8601 strings and rendered
in the dashboard's South African time zone. Database statements use
parameterized values. Existing `device_observations` tables are copied into
the current device table during initialization when their schema is supported.

## Testing

Install the requirements, then run:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

The automated tests mock network probing and Windows PowerShell calls. They
cover parsing, connectivity diagnostics, local-subnet filtering, SQLite
upserts and history, health thresholds, API validation, and monitor-cycle
serialization.

## Limitations

- Discovery reports entries visible in the Windows neighbour cache and results
  from ICMP checks. Wi-Fi client isolation, sleeping devices, firewalls, and
  router cache behavior can hide connected devices. It cannot guarantee that
  every connected client is discovered.
- A missing ICMP reply is not proof that a device is offline. The dashboard
  labels it as no ICMP response.
- Manufacturer identification requires a user-provided local OUI CSV.
  Manufacturer data identifies a registered address block, not a particular
  device model or person.
- Health results are based on probes to a fixed public TCP endpoint and DNS
  resolution. Firewalls and filtering can affect these tests.
- Network configuration and neighbour discovery use Windows PowerShell
  networking cmdlets; other operating systems are not supported.
- The database is local and has no authentication or encryption layer.

## Troubleshooting

- **PowerShell reports missing network cmdlets:** check Windows PowerShell and
  the built-in `NetTCPIP` module. The network endpoint returns partial interface
  data with an explicit configuration error when the command fails.
- **No primary interface:** verify that Windows has an active IPv4 interface
  with a default gateway.
- **No devices appear:** use the manual discovery button while connected to the
  expected network. The router may hide clients or the Windows neighbour cache
  may not contain them yet.
- **Health is `Unknown`:** wait for the first monitoring cycle or run
  `POST /api/monitor/run`.
- **Port 8000 is in use:** choose another port while keeping the loopback bind,
  for example `--port 8001`.
- **Tests cannot import dependencies:** run
  `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`.

## Future improvements

- Add a user-configurable OUI data import and refresh workflow.
- Add retention controls for long-running monitoring databases.
- Add authenticated access only if remote access becomes a deliberate
  requirement and receives a separate security design.

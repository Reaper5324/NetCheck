import time
from concurrent.futures import ThreadPoolExecutor
from threading import Lock

import monitoring.monitor as monitor


def test_monitoring_cycles_do_not_overlap(db, monkeypatch):
    guard = Lock()
    active_cycles = 0
    maximum_active_cycles = 0

    def run_diagnostics():
        nonlocal active_cycles, maximum_active_cycles
        with guard:
            active_cycles += 1
            maximum_active_cycles = max(
                maximum_active_cycles,
                active_cycles
            )
        time.sleep(0.03)
        with guard:
            active_cycles -= 1
        return {
            "router": {
                "status": "online",
                "target": "gateway",
                "latency_ms": 1
            }
        }

    monkeypatch.setattr(monitor, "run_diagnostics", run_diagnostics)
    monkeypatch.setattr(monitor, "save_diagnostics", lambda results: None)

    with ThreadPoolExecutor(max_workers=4) as executor:
        results = list(executor.map(lambda _: monitor.run_once(), range(4)))

    assert len(results) == 4
    assert maximum_active_cycles == 1

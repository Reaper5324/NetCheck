
import logging
import time
from threading import Lock

from network.diagnostics import run_diagnostics
from database.db import save_diagnostics
from database.db import init_db

_cycle_lock = Lock()
logger = logging.getLogger(__name__)


def run_once():
    """Run one monitoring cycle and save its results."""

    with _cycle_lock:
        results = run_diagnostics()

        save_diagnostics(results)

        return results


def start_monitoring(interval=30):
    """Continuously monitor the network."""

    if interval < 1:
        raise ValueError("Monitoring interval must be at least one second")

    init_db()

    print("NetCheck monitoring started.")
    print(f"Monitoring interval: {interval} seconds")
    print("Press CTRL+C to stop.\n")

    try:
        while True:
            cycle_started = time.monotonic()
            try:
                results = run_once()
                print("\nMonitoring cycle completed:")
                for check_type, result in results.items():
                    print(
                        f"{check_type.upper()}: "
                        f"{result['status']} | "
                        f"{result.get('latency_ms')} ms"
                    )
            except Exception:
                logger.exception("Monitoring cycle failed")
            time.sleep(max(0, interval - (time.monotonic() - cycle_started)))

    except KeyboardInterrupt:
        print("\nNetCheck monitoring stopped.")

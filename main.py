
import asyncio
import logging
import os
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Path as PathParameter, Query
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from network.interface import get_network_info
from network.diagnostics import run_diagnostics
from network.health import assess_network_health
from network.oui import lookup_manufacturer
from monitoring.monitor import run_once

from database.db import (
    get_device_history,
    get_latency_history,
    get_recent_results,
    init_db,
    update_device_friendly_name
)
from network.discovery import discover_devices


BASE_DIR = Path(__file__).resolve().parent
logger = logging.getLogger(__name__)
MONITORING_INTERVAL_SECONDS = int(
    os.getenv("NETCHECK_MONITOR_INTERVAL_SECONDS", "30")
)
if MONITORING_INTERVAL_SECONDS < 1:
    raise ValueError("NETCHECK_MONITOR_INTERVAL_SECONDS must be at least 1")


class FriendlyNameUpdate(BaseModel):
    friendly_name: str | None = Field(..., max_length=60)


async def monitoring_loop(stop_event):
    """Collect measurements without allowing cycles to overlap."""

    while not stop_event.is_set():
        loop = asyncio.get_running_loop()
        cycle_started = loop.time()
        try:
            await asyncio.to_thread(run_once)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Monitoring cycle failed")

        remaining = MONITORING_INTERVAL_SECONDS - (loop.time() - cycle_started)
        if remaining > 0:
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=remaining)
            except asyncio.TimeoutError:
                pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()

    task = getattr(app.state, "monitoring_task", None)
    if task is None or task.done():
        stop_event = asyncio.Event()
        task = asyncio.create_task(monitoring_loop(stop_event))
        app.state.monitoring_stop_event = stop_event
    app.state.monitoring_task = task

    try:
        yield
    finally:
        app.state.monitoring_stop_event.set()
        await task


app = FastAPI(
    title="NetCheck Home",
    description="Home network monitoring and diagnostics",
    version="1.0.0",
    lifespan=lifespan
)


app.mount(
    "/static",
    StaticFiles(directory=BASE_DIR / "static"),
    name="static"
)


@app.get("/")
def dashboard():
    return FileResponse(BASE_DIR / "templates" / "index.html")


@app.get("/api/health")
def health():
    return {
        "application": "NetCheck Home",
        "status": "running"
    }


@app.get("/api/network")
def network():
    return get_network_info()


@app.get("/api/diagnostics")
def diagnostics():
    return run_diagnostics()


@app.get("/api/history")
def history(limit: int = Query(default=50, ge=1, le=500)):
    return get_recent_results(limit)


@app.get("/api/history/latency")
def latency_history(
    hours: int = Query(default=24, ge=1, le=720),
    limit: int = Query(default=5000, ge=1, le=10000)
):
    return get_latency_history(hours=hours, limit=limit)


@app.get("/api/health/assessment")
def health_assessment():
    return assess_network_health()


@app.get("/api/devices/known")
def known_devices(limit: int = Query(default=100, ge=1, le=1000)):
    devices = get_device_history(limit)
    for device in devices:
        device["manufacturer"] = lookup_manufacturer(device["mac_address"])
    return devices


@app.patch("/api/devices/{device_id}")
def set_device_friendly_name(
    payload: FriendlyNameUpdate,
    device_id: int = PathParameter(ge=1)
):
    friendly_name = payload.friendly_name
    if friendly_name is not None:
        friendly_name = friendly_name.strip()
        if any(ord(character) < 32 for character in friendly_name):
            raise HTTPException(
                status_code=422,
                detail="Friendly name cannot contain control characters"
            )
        if not friendly_name:
            friendly_name = None

    device = update_device_friendly_name(device_id, friendly_name)
    if device is None:
        raise HTTPException(status_code=404, detail="Device not found")
    device["manufacturer"] = lookup_manufacturer(device["mac_address"])
    return device


@app.post("/api/monitor/run")
def monitor_now():
    return run_once()


@app.get("/api/devices")
def devices():
    try:
        return discover_devices()
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except (RuntimeError, subprocess.SubprocessError, OSError) as error:
        raise HTTPException(status_code=503, detail=str(error)) from error

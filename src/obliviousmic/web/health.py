"""Standalone, read-only diagnostics for the local backend."""

import json
import shutil
import sys
import tempfile
from os import SEEK_END
from pathlib import Path

from fastapi import HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask

from obliviousmic import __version__
from obliviousmic.diagnostics import (
    DEFAULT_LOG_RETENTION,
    log_file,
    log_history,
    log_status,
)
from obliviousmic.graph.dag import DAGGraph

LOG_PREVIEW_BYTES = 128 * 1024
FAILURE_FIELDS = (
    "at",
    "event",
    "reason",
    "phase",
    "node_id",
    "module_id",
    "module_version",
    "endpoint",
)


def _tail(path):
    with path.open("rb") as stream:
        offset = max(0, stream.seek(0, SEEK_END) - LOG_PREVIEW_BYTES)
        stream.seek(max(0, offset - 1))
        previous = stream.read(1) if offset else b"\n"
        data = stream.read(LOG_PREVIEW_BYTES)
    if previous != b"\n" and b"\n" in data:
        data = data.split(b"\n", 1)[1]
    return {"text": data.decode("utf-8", errors="replace"), "truncated": offset > 0}


def _latest_failure(root, current):
    if current is None:
        return None
    try:
        text = _tail(log_file(root, current))["text"]
    except (OSError, ValueError, KeyError):
        return None
    for line in reversed(text.splitlines()):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        name = event.get("event") if isinstance(event, dict) else None
        if isinstance(name, str) and name.endswith("_failed"):
            return {key: event[key] for key in FAILURE_FIELDS if key in event}
    return None


def _endpoint_rows(status):
    if not status["requires_named_device_controls"]:
        device = status["devices"]
        if "negotiated_input_rate" not in device:
            return []
        return [
            {
                "id": "capture",
                "direction": "input",
                "sample_rate": device["negotiated_input_rate"],
                "overruns": device["overruns"],
            },
            {
                "id": "playback",
                "direction": "output",
                "sample_rate": device["negotiated_output_rate"],
                "queued_frames": device["output_buffer_frames"],
                "underruns": device["underruns"],
            },
        ]
    return [
        {
            "id": key,
            "direction": direction,
            **{
                field: data[field]
                for field in (
                    "sample_rate",
                    "queued_frames",
                    "capacity_frames",
                    "peak_queued_blocks",
                    "underruns",
                )
                if field in data
            },
        }
        for direction in ("input", "output")
        for key, data in status["endpoint_devices"].get(direction + "s", {}).items()
    ]


def _graph_snapshot(service, read_metrics):
    if not service.control_lock.acquire(blocking=False):
        return {"graph": {"state": "busy"}}
    try:
        status = read_metrics()
        host = (
            status["endpoint_devices"]
            if status["requires_named_device_controls"]
            else (status["devices"])
        )
        try:
            graph_state = service.graph_status()["state"]
        except (OSError, ValueError, KeyError, TypeError):
            graph_state = "unavailable"
        runtime = status["runtime"]
        node_status = {node["id"]: node for node in runtime.get("nodes", [])}
        plan = service.manager.compiled
        nodes = (plan.nodes if isinstance(plan, DAGGraph) else plan.stages) if plan else ()
        modules = []
        for node in nodes:
            if node.registration is None:
                continue
            manifest = node.registration.manifest
            current = node_status.get(node.node_id, {})
            modules.append(
                {
                    "id": node.node_id,
                    "module": manifest.module_id,
                    "version": manifest.document["module_version"],
                    "request": current.get("request_status", {}),
                }
            )
        failure = host.get("failure") or next(
            (event["failure"] for event in reversed(status["events"]) if event.get("failure")),
            None,
        )
        return {
            "graph": {
                "name": service.manager.graph_name,
                "state": graph_state,
                "runtime": runtime["state"],
                "session": host["state"],
                "revision": status["active_revision"],
            },
            "endpoints": _endpoint_rows(status),
            "merge_warnings": runtime.get("merge_warnings", []),
            "modules": modules,
            "startup_errors": service.startup_errors,
            "failure": {key: failure[key] for key in FAILURE_FIELDS if key in failure}
            if failure
            else None,
        }
    finally:
        service.control_lock.release()


def _preferences(service):
    try:
        return service.workspaces.preferences()
    except (OSError, ValueError):
        return {}


def add_health_routes(app, service, static, read_metrics):
    assets = Path(__file__).with_name("health_assets")
    app.mount("/health-assets", StaticFiles(directory=assets), name="health-assets")

    @app.get("/health", include_in_schema=False)
    def health_page():
        return FileResponse(assets / "index.html", media_type="text/html")

    @app.get("/api/v1/health")
    def health_status():
        preferences = _preferences(service)
        try:
            logs = log_status(service.root)
        except (OSError, ValueError):
            logs = {"directory": str(service.root / "logs"), "current": None, "recording": False}
        try:
            free_bytes = shutil.disk_usage(service.root).free
        except OSError:
            free_bytes = None
        graph = _graph_snapshot(service, read_metrics)
        failure = _latest_failure(service.root, logs["current"])
        if failure and (
            not graph.get("failure") or failure.get("at", "") >= graph["failure"].get("at", "")
        ):
            graph["failure"] = failure
        return {
            "version": __version__,
            "python": sys.version.split()[0],
            "language": preferences.get("language", "zh-CN"),
            "webui_built": (static / "index.html").is_file(),
            "data_directory": str(service.root),
            "temporary_directory": tempfile.gettempdir(),
            "free_bytes": free_bytes,
            "logs": {**logs, "retention": preferences.get("log_retention", DEFAULT_LOG_RETENTION)},
            **graph,
        }

    @app.get("/api/v1/health/logs")
    def health_logs():
        try:
            return {
                **log_history(service.root),
                "language": _preferences(service).get("language", "zh-CN"),
            }
        except (OSError, ValueError):
            raise HTTPException(503, detail="diagnostic_logs_unavailable") from None

    @app.get("/api/v1/health/logs/{name}")
    def read_health_log(name: str, full: bool = False):
        try:
            path = log_file(service.root, name)
            if full:
                stream = path.open("rb")
                return StreamingResponse(
                    iter(lambda: stream.read(64 * 1024), b""),
                    media_type="text/plain",
                    background=BackgroundTask(stream.close),
                )
            return _tail(path)
        except (KeyError, FileNotFoundError):
            raise HTTPException(404, detail="diagnostic_log_not_found") from None
        except (OSError, ValueError):
            raise HTTPException(503, detail="diagnostic_logs_unavailable") from None

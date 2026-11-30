"""Re-enumerate audio devices after an explicit idle-only refresh."""

from .sdk import PublicModuleError


def refresh_devices(service, host):
    """The API owns service.control_lock; no start/stop may race reinitialization."""
    hosts = [h for h in (service.devices, service.endpoint_devices) if h is not None]
    if (
        service.manager.pending
        or service.manager.verifying
        or any(
            h.state in {"starting", "running", "stopping"}
            or h._has_streams()
            or h.worker
            and h.worker.is_alive()
            or getattr(h, "cleanup_pending", False)
            for h in hosts
        )
        or any(
            j["state"] in {"queued", "running"}
            and j["kind"]
            in {
                "device_start",
                "device_stop",
                "endpoint_device_start",
                "endpoint_device_stop",
                "graph_transaction",
            }
            for j in service.jobs.list()
        )
    ):
        raise PublicModuleError("device_refresh_busy")
    return {
        "devices": host.refresh_inventory(),
        "configuration": service.workspace()["configuration"],
    }

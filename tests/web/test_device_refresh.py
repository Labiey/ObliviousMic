import pytest

from obliviousmic.device_identity import inventory, resolve_device
from obliviousmic.devices import DeviceHost
from obliviousmic.endpoint_devices import EndpointDeviceHost
from obliviousmic.sdk import PublicModuleError
from obliviousmic.web.service import WebService
from tests.graph.test_endpoints import graph
from tests.web.test_api import client, login


def info(name, inputs=0, outputs=0):
    return {
        "name": name,
        "max_input_channels": inputs,
        "max_output_channels": outputs,
        "default_samplerate": 48000,
        "hostapi": 0,
    }


class Backend:
    def __init__(self):
        self.devices = [info("mic", inputs=1), info("speaker", outputs=2)]
        self.upcoming = [info("USB", outputs=2), *self.devices]
        self._initialized = 1
        self.terminations = self.initializations = 0
        self.fail = False

    def query_devices(self, device=None, direction=None):
        if not self._initialized:
            raise RuntimeError("uninitialized")
        if direction is None:
            return self.devices
        return self.devices[device or 0]

    def query_hostapis(self):
        return [{"name": "Windows WASAPI"}]

    def _terminate(self):
        self.terminations += 1
        self._initialized -= 1

    def _initialize(self):
        self.initializations += 1
        if self.fail:
            raise RuntimeError("private driver diagnostic")
        self._initialized += 1
        self.devices = self.upcoming


def fixture(tmp_path):
    service = WebService(tmp_path)
    backend = Backend()
    service.devices = DeviceHost(service.manager, backend)
    service.endpoint_devices = EndpointDeviceHost(service.manager, backend)
    return service, backend


def test_refresh_reenumerates_without_rewriting_saved_stable_bindings(tmp_path):
    service, backend = fixture(tmp_path)
    mic, output = (row["stable_id"] for row in service.devices.list())
    bindings = {"inputs": {"mic": mic}, "outputs": {"out": output, "default": None}}
    other = service.workspaces.create("other")["profile_id"]
    saved = {}
    for pid in (None, other):
        config = service.workspaces.load(pid)
        routes = {**config["routes"], "input_device": mic, "output_device": output}
        service.workspaces.save(
            pid,
            {"routes": routes, "device_bindings": bindings},
            expected_revision=config["revision"],
        )
        path = service.workspaces.path_for(pid)
        saved[path] = path.read_bytes()
    service.devices.routes = dict(routes)
    service.endpoint_devices.bindings = bindings
    doc = graph(
        [("mic", "core.capture"), ("out", "core.device_sink")], [("mic.audio", "out.audio")]
    )
    tx = service.manager.stage(doc, expected_revision=0, snapshot_context={"routes": routes})
    assert tx.state == "READY", tx.error
    service.manager.request_commit(tx.id, idle=True)
    main_path = service.manager.store.main_path
    saved[main_path] = main_path.read_bytes()
    with client(service) as c:
        assert c.post("/api/v1/devices/refresh").status_code == 401
        login(c)
        refreshed = c.post("/api/v1/devices/refresh")
        assert refreshed.status_code == 200, refreshed.text
        result = refreshed.json()
        assert [d["name"] for d in result["devices"]] == ["USB", "mic", "speaker"]
        assert backend.terminations == backend.initializations == 1
        assert service.devices.routes == routes
        assert service.endpoint_devices.bindings == bindings
        assert result["configuration"]["device_bindings"] == bindings
        assert service.devices._resolve_device(mic, "input") == 1
        assert service.endpoint_devices._resolve_device(output, "output") == 2
        assert all(path.read_bytes() == data for path, data in saved.items())
        assert service.jobs.list() == []


@pytest.mark.parametrize("kind", ["legacy", "named", "queued", "handle"])
def test_refresh_never_reinitializes_active_or_pending_audio(tmp_path, monkeypatch, kind):
    service, backend = fixture(tmp_path)
    if kind == "legacy":
        service.devices.state = "running"
    elif kind == "named":
        service.endpoint_devices.state = "starting"
    elif kind == "queued":
        monkeypatch.setattr(
            service.jobs, "list", lambda: [{"state": "queued", "kind": "device_start"}]
        )
    else:
        service.devices.input_stream = object()
    with client(service) as c:
        login(c)
        response = c.post("/api/v1/devices/refresh")
        assert response.status_code == 400
        assert response.json()["error"] == "device_refresh_busy"
        assert backend.terminations == 0
        service.devices.state = service.endpoint_devices.state = "stopped"
        service.devices.input_stream = None


def test_removed_device_cannot_be_replaced_by_another_device_reusing_its_index(tmp_path):
    service, backend = fixture(tmp_path)
    original = service.devices.list()[1]["stable_id"]
    backend.upcoming = [backend.devices[0], info("unrelated headset", outputs=2)]
    config = service.workspaces.load(None)
    service.workspaces.save(
        None,
        {"routes": {**config["routes"], "output_device": original}},
        expected_revision=config["revision"],
    )
    with client(service) as c:
        login(c)
        result = c.post("/api/v1/devices/refresh").json()
        assert result["configuration"]["routes"]["output_device"] == original
        assert result["configuration"]["routes"]["input_device"] is None
        with pytest.raises(PublicModuleError, match="device_unavailable"):
            resolve_device(backend, original, "output")
        with pytest.raises(PublicModuleError, match="device_selection_required"):
            resolve_device(backend, "unselected", "output")


def test_failed_initialization_is_sanitized_and_can_be_retried(tmp_path):
    service, backend = fixture(tmp_path)
    with client(service) as c:
        login(c)
        backend.fail = True
        response = c.post("/api/v1/devices/refresh")
        assert response.status_code == 400
        assert response.json()["error"] == "device_refresh_failed"
        assert "private" not in response.text
        backend.fail = False
        result = c.post("/api/v1/devices/refresh").json()
        assert [d["name"] for d in result["devices"]] == ["USB", "mic", "speaker"]
        assert backend._initialized == 1 and backend.terminations == 1


def test_ambiguous_duplicate_device_names_require_reselection():
    backend = Backend()
    backend.devices = [info("same", inputs=1)] * 2
    first, second = inventory(backend)
    assert first["stable_id"] == second["stable_id"]
    assert not first["selectable"] and not second["selectable"]
    with pytest.raises(PublicModuleError, match="device_ambiguous"):
        resolve_device(backend, first["stable_id"], "input")

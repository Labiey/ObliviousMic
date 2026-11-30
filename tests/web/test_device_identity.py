"""Selections survive enumeration churn and never open an unrelated endpoint."""

import json

import pytest

from obliviousmic import device_identity
from obliviousmic.device_identity import inventory, resolve_device
from obliviousmic.endpoint_devices import EndpointDeviceHost
from obliviousmic.graph_store import GraphStore
from obliviousmic.sdk import PublicModuleError
from tests.graph.test_endpoints import graph
from tests.web.test_devices import Stream
from tests.web.test_endpoint_devices import manager


def info(name, *, inputs=0, outputs=0, api=0):
    return {
        "name": name,
        "hostapi": api,
        "max_input_channels": inputs,
        "max_output_channels": outputs,
        "default_samplerate": 48000,
    }


class Backend:
    def __init__(self):
        self.devices = [info("mic", inputs=1), info("speaker", outputs=2)]
        self.opened = []

    def query_devices(self, device=None, direction=None):
        if device is None and direction is None:
            return self.devices
        if device is None:
            device = 0 if direction == "input" else 1
        return self.devices[device]

    def query_hostapis(self):
        return [{"name": "Windows WASAPI"}, {"name": "MME"}]

    def check_input_settings(self, **_options):
        pass

    check_output_settings = check_input_settings

    def InputStream(self, **options):
        self.opened.append(("input", options["device"]))
        return Stream(**options)

    def OutputStream(self, **options):
        self.opened.append(("output", options["device"]))
        return Stream(**options)


def test_stable_selection_survives_add_remove_restart_and_replug(tmp_path):
    backend = Backend()
    mic, speaker = [d["id"] for d in inventory(backend)]
    doc = graph(
        [("mic", "core.capture"), ("out", "core.device_sink")], [("mic.audio", "out.audio")]
    )
    control = manager(tmp_path, doc)
    store = GraphStore(tmp_path, control.registry)

    def open_host():
        return EndpointDeviceHost(
            control,
            backend,
            bindings=store.load(None)["device_bindings"],
            persist_bindings=lambda bindings: store.save_device_bindings(None, bindings),
        )

    host = open_host()
    bindings = {"inputs": {"mic": mic}, "outputs": {"out": speaker}}
    path = store.path_for(None)
    try:
        host.start(bindings)
        assert backend.opened == [("output", 1), ("input", 0)]
        host.stop()
        saved = path.read_bytes()
        # A different endpoint takes the old numeric index.
        original_mic = backend.devices[0]
        backend.devices = [info("unrelated output", outputs=2), backend.devices[1]]
        backend.opened.clear()
        restarted = open_host()
        assert restarted.bindings == bindings
        with pytest.raises(PublicModuleError, match="device_unavailable"):
            restarted.start()
        assert not backend.opened
        assert path.read_bytes() == saved
        backend.devices = [*backend.devices, original_mic]
        restarted.start()
        assert backend.opened == [("output", 1), ("input", 2)]
        assert restarted.bindings == bindings
        assert json.loads(path.read_text())["device_bindings"] == bindings
        restarted.stop()
    finally:
        host.stop()
        control.close()


def test_windows_endpoint_id_distinguishes_same_names_and_survives_rename(monkeypatch):
    backend = Backend()
    backend.devices = [info("same", outputs=2), info("same", outputs=2)]
    monkeypatch.setattr(
        device_identity, "endpoint_ids", lambda *_: {0: "endpoint-A", 1: "endpoint-B"}
    )
    first, second = inventory(backend)
    assert first["id"] != second["id"] and first["selectable"] and second["selectable"]
    backend.devices[0]["name"] = "renamed in Windows"
    assert inventory(backend)[0]["id"] == first["id"]
    # A new process enumerates B before A: both still resolve to their own device.
    monkeypatch.setattr(
        device_identity, "endpoint_ids", lambda *_: {0: "endpoint-B", 1: "endpoint-A"}
    )
    assert resolve_device(backend, first["id"], "output") == 1
    assert resolve_device(backend, second["id"], "output") == 0


def test_unavailable_native_endpoint_identity_cannot_fall_back_to_name(monkeypatch):
    backend = Backend()
    monkeypatch.setattr(device_identity, "endpoint_ids", lambda *_: {})
    row = inventory(backend)[0]
    assert not row["selectable"]
    with pytest.raises(PublicModuleError, match="device_selection_required"):
        resolve_device(backend, row["id"], "input")


def test_name_fallback_requires_unique_api_direction_and_channels():
    backend = Backend()
    key = inventory(backend)[0]["id"]
    backend.devices = [info("mic", inputs=1), info("mic", inputs=1)]
    assert all(not d["selectable"] for d in inventory(backend))
    with pytest.raises(PublicModuleError, match="device_ambiguous"):
        resolve_device(backend, key, "input")
    backend.devices = [info("mic", inputs=1, api=1)]
    with pytest.raises(PublicModuleError, match="device_unavailable"):
        resolve_device(backend, key, "input")


@pytest.mark.parametrize("selection", [0, 33, 2147483647, True, "33", "audio:bad"])
def test_native_resolution_refuses_unproven_numeric_or_malformed_selections(selection):
    with pytest.raises(PublicModuleError, match="device_selection_required"):
        resolve_device(Backend(), selection, "input")


def test_explicit_system_default_and_wrong_device_direction():
    backend = Backend()
    assert resolve_device(backend, None, "input") is None
    selection = inventory(backend)[0]["id"]
    with pytest.raises(PublicModuleError, match="device_unavailable"):
        resolve_device(backend, selection, "output")


def test_probe_resolves_in_its_own_inventory_before_opening(monkeypatch):
    import sys

    from obliviousmic.device_probe import main

    parent = Backend()
    mic, speaker = [d["id"] for d in inventory(parent)]
    child = Backend()
    child.devices = [info("new USB", outputs=2), *child.devices]
    monkeypatch.setitem(sys.modules, "sounddevice", child)
    options = {
        "routes": [
            {"direction": "input", "device": mic, "rate": 48000, "channels": 1},
            {"direction": "output", "device": speaker, "rate": 48000, "channels": 1},
        ]
    }
    monkeypatch.setattr(sys, "argv", ["probe", json.dumps(options)])
    main()
    assert child.opened == [("output", 2), ("input", 1)]


def test_native_api_refreshes_before_open_and_rejects_stale_browser_indices(tmp_path, monkeypatch):
    from obliviousmic.devices import DeviceHost
    from obliviousmic.web.service import WebService
    from tests.web.test_api import client, login, wait

    class ChangingBackend(Backend):
        _initialized = 1
        resets = 0

        def _terminate(self):
            self._initialized -= 1

        def _initialize(self):
            self._initialized += 1
            self.resets += 1
            if self.resets == 1:
                self.devices.insert(0, info("new USB", outputs=2))

    backend = ChangingBackend()
    mic, speaker = [d["id"] for d in inventory(backend)]
    service = WebService(tmp_path)
    tx = service.manager.stage(
        graph([("mic", "core.capture"), ("out", "core.device_sink")], [("mic.audio", "out.audio")]),
        expected_revision=0,
    )
    service.manager.request_commit(tx.id, idle=True)
    service.devices = DeviceHost(service.manager, backend)
    host = service.endpoint_devices = EndpointDeviceHost(service.manager, backend)
    host.native_backend = True
    monkeypatch.setattr(host, "_preflight", lambda *_: {"stage": "ready"})
    with client(service) as c:
        login(c)
        payload = {"inputs": {"mic": mic}, "outputs": {"out": speaker}}
        response = c.post("/api/v1/endpoint-devices/start", json=payload)
        assert response.status_code == 200, response.text
        assert wait(service, response.json())["state"] == "completed"
        assert backend.resets == 1
        assert backend.opened == [("output", 2), ("input", 1)]
        # A start while active must never reinitialize process-global PortAudio.
        assert c.post("/api/v1/endpoint-devices/start", json=payload).status_code == 400
        assert backend.resets == 1
        host.stop()
        backend.opened.clear()
        stale = c.post(
            "/api/v1/endpoint-devices/start",
            json={
                "inputs": {"mic": 0},
                "outputs": {"out": 1},
            },
        )
        failed = wait(service, stale.json())
        assert failed["state"] == "failed"
        assert failed["error_code"] == "device_selection_required"
        assert not backend.opened

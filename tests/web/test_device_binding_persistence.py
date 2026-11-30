"""Per-graph device choices persist without opening hardware or changing topology."""

import copy
import json

import pytest

from obliviousmic import endpoint_devices
from obliviousmic.device_identity import inventory
from obliviousmic.endpoint_devices import EndpointDeviceHost
from obliviousmic.sdk import PublicModuleError
from obliviousmic.web.service import WebService
from tests.web.test_api import client, login, wait
from tests.web.test_device_identity import Backend, info


@pytest.fixture
def backend(monkeypatch):
    result = Backend()
    monkeypatch.setattr(
        endpoint_devices,
        "EndpointDeviceHost",
        lambda manager, **kwargs: EndpointDeviceHost(manager, result, **kwargs),
    )
    return result


def apply(service):
    config = service.workspace()["configuration"]
    job = service.save_apply_graph(
        {"graph": config["graph"]}, config["revision"], service.manager.revision
    )["job"]
    assert wait(service, job)["result"]["state"] == "COMMITTED"


def selection(backend):
    mic, out = inventory(backend)
    return {"inputs": {"capture_1": mic["id"]}, "outputs": {"device_sink_1": out["id"]}}


def save(c, bindings, snapshot=None, **headers):
    snapshot = snapshot or c.get("/api/v1/endpoint-devices").json()
    return c.put(
        "/api/v1/endpoint-devices/routes",
        json={
            "bindings": bindings,
            "expected_bindings": snapshot["host"]["bindings"],
            "graph_revision": snapshot["graph_revision"],
        },
        headers=headers,
    )


def test_select_without_start_survives_restart_and_does_not_change_graph(tmp_path, backend):
    bindings = selection(backend)
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        apply(service)
        before = service.workspace()["configuration"]
        runtime = service.manager.active
        jobs = copy.deepcopy(service.jobs.list())
        assert save(c, bindings).status_code == 200
        after = service.workspace()["configuration"]
        assert after["device_bindings"] == bindings
        assert after["graph"] == before["graph"]
        assert after["routes"] == before["routes"]
        assert service.manager.active is runtime
        assert service.graph_status()["state"] == "applied"
        assert service.jobs.list() == jobs
        assert not backend.opened
        assert (
            json.loads(service.workspaces.path_for(None).read_text())["device_bindings"] == bindings
        )
        assert not (service.workspaces.state_for(None) / "endpoint_device_routes.json").exists()
        # Repeating a choice does not manufacture a new configuration revision.
        assert save(c, bindings).status_code == 200
        assert service.workspace()["configuration"]["revision"] == after["revision"]
    with client(WebService(tmp_path)) as c:
        login(c)
        restored = c.get("/api/v1/endpoint-devices").json()
        assert restored["host"]["bindings"] == bindings
        assert restored["endpoints"] is not None
        assert not backend.opened


def test_bindings_survive_graph_edits_and_copy_but_new_graph_is_independent(tmp_path, backend):
    service = WebService(tmp_path)
    bindings = selection(backend)
    with client(service) as c:
        login(c)
        apply(service)
        assert save(c, bindings).status_code == 200
        config = service.workspace()["configuration"]
        edited = copy.deepcopy(config["graph"])
        edited["nodes"][0]["position"] = {"x": 123, "y": 456}
        service.workspaces.save(None, {"graph": edited}, expected_revision=config["revision"])
        copied = service.duplicate_graph(None)["profile_id"]
        assert service.workspaces.load(copied)["device_bindings"] == bindings
        fresh = service.create_workspace("Other microphone")["profile_id"]
        assert service.workspaces.load(fresh)["device_bindings"] == {"inputs": {}, "outputs": {}}
        service.activate_profile(fresh)
        apply(service)
        defaults = {"inputs": {"capture_1": None}, "outputs": {"device_sink_1": None}}
        assert save(c, defaults).status_code == 200
        assert c.get("/api/v1/endpoint-devices").json()["workspace_profile_id"] == fresh
        service.activate_profile(None)
        assert c.get("/api/v1/endpoint-devices").json()["host"]["bindings"] == bindings
        assert service.workspaces.load(copied)["device_bindings"] == bindings


def test_missing_microphone_stays_bound_and_replug_resolves_new_index(tmp_path, backend):
    service = WebService(tmp_path)
    bindings = selection(backend)
    with client(service) as c:
        login(c)
        apply(service)
        original = backend.devices[0]
        backend.devices[0] = info("unrelated microphone", inputs=1)
        assert save(c, bindings).status_code == 200
        host = service.endpoint_devices
        with pytest.raises(PublicModuleError, match="device_unavailable"):
            host.start()
        assert host.bindings == bindings
        assert not backend.opened
        backend.devices.append(original)
        assert host._resolve_device(bindings["inputs"]["capture_1"], "input") == 2
        assert service.workspaces.load(None)["device_bindings"] == bindings


def test_stale_tab_workspace_and_active_session_cannot_overwrite_selection(tmp_path, backend):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        apply(service)
        old = c.get("/api/v1/endpoint-devices").json()
        bindings = selection(backend)
        assert save(c, bindings, old).status_code == 200
        assert save(c, bindings, old).status_code == 409
        assert save(c, bindings, **{"X-Workspace-Id": "another-graph"}).status_code == 409
        host = service.endpoint_devices
        host.state = "running"
        try:
            assert save(c, bindings).json()["error"] == "device_routes_busy"
        finally:
            host.state = "stopped"
        assert host.bindings == bindings


def test_native_selections_accept_only_stable_identity_or_explicit_default(tmp_path, backend):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        apply(service)
        c.get("/api/v1/endpoint-devices")
        service.endpoint_devices.native_backend = True
        assert save(c, selection(backend)).status_code == 200
        numeric = {"inputs": {"capture_1": 0}, "outputs": {"device_sink_1": 1}}
        assert save(c, numeric).json()["error"] == "device_selection_required"
        assert service.endpoint_devices.bindings == selection(backend)
        assert not backend.opened


@pytest.mark.parametrize(
    "bad",
    [
        {"inputs": {}, "outputs": {}},
        {"inputs": {"wrong_node": None}, "outputs": {"device_sink_1": None}},
        {"inputs": {"capture_1": True}, "outputs": {"device_sink_1": None}},
    ],
)
def test_invalid_bindings_do_not_overwrite_saved_configuration(tmp_path, backend, bad):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        apply(service)
        bindings = selection(backend)
        assert save(c, bindings).status_code == 200
        before = service.workspaces.path_for(None).read_bytes()
        assert save(c, bad).status_code == 400
        assert service.workspaces.path_for(None).read_bytes() == before
        assert service.endpoint_devices.bindings == bindings


def test_only_graph_bindings_are_loaded_and_write_failure_keeps_previous_choice(
    tmp_path, backend, monkeypatch
):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        apply(service)
        bindings = selection(backend)
        path = service.workspaces.path_for(None)
        current = path.read_bytes()
        raw = json.loads(current)
        raw.pop("device_bindings")
        path.write_text(json.dumps(raw))
        state = service.workspaces.state_for(None) / "endpoint_device_routes.json"
        state.write_text(json.dumps(bindings))
        with pytest.raises(ValueError, match="processing graph format"):
            service.workspaces.load(None)
        path.write_bytes(current)
        assert save(c, bindings).status_code == 200
        assert json.loads(path.read_text())["device_bindings"] == bindings
        host = service.endpoint_devices

        def failed(_bindings):
            raise OSError("simulated write failure")

        monkeypatch.setattr(host, "persist_bindings", failed)
        with pytest.raises(OSError, match="simulated write failure"):
            host.configure({"inputs": {"capture_1": None}, "outputs": {"device_sink_1": None}})
        assert host.bindings == bindings
        assert service.workspaces.load(None)["device_bindings"] == bindings

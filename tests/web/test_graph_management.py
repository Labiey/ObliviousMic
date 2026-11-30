import json
from types import SimpleNamespace

import pytest

from obliviousmic.graph.execution import compile_graph
from obliviousmic.sdk import AudioFormat, ModuleRegistration, ModuleRegistry
from obliviousmic.sdk.declaration import parameter
from obliviousmic.web.service import WebService
from tests.graph.test_transactions import graph
from tests.web.test_api import client, login, wait


def test_graph_files_only_store_graph_owned_values_and_parameter_references(tmp_path):
    service = WebService(tmp_path)
    try:
        result = service.save_apply_graph({"graph": graph(config={"max_gain_db": 4})}, 0, 0)
        assert wait(service, result["job"])["result"]["state"] == "COMMITTED"
        raw = json.loads(service.workspaces.path_for(None).read_text())
        assert set(raw) == {
            "processing_graph_schema",
            "revision",
            "graph",
            "routes",
            "device_bindings",
            "updated_at",
        }
        node = raw["graph"]["nodes"][1]
        assert node["preset_id"] and "settings" not in node
        parameter = service.presets.get(node["type"], node["preset_id"])
        assert parameter["settings"]["max_gain_db"] == 4
        assert service.manager.parameter_state("module")["settings"]["max_gain_db"] == 4
    finally:
        service.close()


def test_graph_management_api_save_apply_prechecks_and_delete_keep_module_tables(tmp_path):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        before = service.workspace()["configuration"]
        service.devices = SimpleNamespace(state="running", worker=None, stop=lambda: None)
        response = c.post(
            "/api/v1/processing-graphs/save-apply",
            json={"change": {"graph": graph()}, "expected_revision": 0, "runtime_revision": 0},
        )
        assert (
            response.status_code == 400 and response.json()["error"] == "stop_devices_before_apply"
        )
        assert service.workspace()["configuration"] == before
        service.devices = None
        created = c.post("/api/v1/processing-graphs", json={"name": "Gaming"}).json()
        gid = created["profile_id"]
        assert (
            c.patch(f"/api/v1/processing-graphs/{gid}", json={"name": "Call"}).json()["name"]
            == "Call"
        )
        service.activate_profile(gid)
        before_tables = service.presets.records()
        assert c.delete("/api/v1/processing-graphs/default").status_code == 200
        assert c.get("/api/v1/workspace").status_code == 200
        assert service.presets.records() == before_tables
        assert (
            c.delete(f"/api/v1/processing-graphs/{gid}").json()["error"]
            == "processing_graph_active"
        )
        saved = c.post(
            "/api/v1/processing-graphs/save-apply",
            json={"change": {"graph": graph()}, "expected_revision": 0, "runtime_revision": 0},
        )
        assert saved.status_code == 200
        assert wait(service, saved.json()["job"])["state"] == "completed"


@pytest.mark.parametrize("node_count", [0, 1, 3])
def test_save_current_configuration_keeps_unfinished_draft_without_applying(tmp_path, node_count):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        before = service.workspace()["configuration"]
        runtime = service.manager.active
        unfinished = graph()
        unfinished["nodes"] = unfinished["nodes"][:node_count]
        unfinished["edges"] = []  # Structurally valid storage, invalid audio route.
        routes = {**before["routes"], "output_sample_rate": 44100}
        service.devices = SimpleNamespace(state="running", worker=None, stop=lambda: None)
        saved = c.put(
            "/api/v1/workspace/configuration",
            json={
                "change": {"graph": unfinished, "routes": routes},
                "expected_revision": 0,
            },
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["revision"] == 1
        assert service.manager.active is runtime
        assert service.jobs.list() == []
        assert service.workspace()["configuration"]["routes"] == routes
        service.devices = None
        applying = c.post(
            "/api/v1/processing-graphs/save-apply",
            json={
                "change": {"graph": unfinished, "routes": routes},
                "expected_revision": 1,
                "runtime_revision": 0,
            },
        )
        assert applying.status_code == 200
        assert wait(service, applying.json()["job"])["state"] == "failed"
        assert service.manager.active is runtime
        assert service.workspace()["configuration"]["graph"]["edges"] == []
        disk = json.loads(service.workspaces.path_for(None).read_text())
        assert disk["graph"]["edges"] == []
        assert disk["routes"] == routes


def test_module_parameters_cannot_be_stored_in_graph_configuration(tmp_path):
    service = WebService(tmp_path)
    try:
        with pytest.raises(ValueError, match="unknown configuration field"):
            service.workspaces.save(
                None,
                {"module_settings": {"example.unavailable": {"gain": 3}}},
                expected_revision=0,
            )
        assert "module_settings" not in service.workspaces.load(None)
    finally:
        service.close()


def test_apply_after_unrestorable_old_snapshot_allocates_a_new_revision(tmp_path):
    service = WebService(tmp_path)
    try:
        current = service.registry.get("org.obliviousmic.loudness")
        old_schema = current.settings_schema
        old_schema["properties"]["removed_setting"] = parameter("boolean", True)
        old_registry = ModuleRegistry()
        old_registry.register(ModuleRegistration(current.manifest, old_schema, current.factory))
        old_graph = graph(config={"removed_setting": True})
        old_plan = compile_graph(old_graph, old_registry, AudioFormat(16000))
        service.manager.store.save_stable(old_plan)
        snapshot = service.manager.store.main_path
    finally:
        service.close()
    restored = WebService(tmp_path)
    try:
        assert any(e["kind"] == "lkg" for e in restored.startup_errors)
        assert restored.manager.revision == 0
        report = restored.save_apply_graph({"graph": graph(config={"max_gain_db": 4})}, 0, 0)
        job = wait(restored, report["job"])
        assert job["state"] == "completed", job
        assert report["configuration"]["graph"]["revision"] == 2
        assert restored.manager.revision == restored.manager.stable_revision == 2
        assert restored.manager.store.load_stable()["graph"]["revision"] == 2
        assert json.loads(snapshot.read_text())["graph"]["revision"] == 2
        assert not (restored.manager.store.state / "graphs").exists()
    finally:
        restored.close()


def test_current_preview_and_main_survive_restart(tmp_path):
    service = WebService(tmp_path)
    config = service.save_configuration({"graph": graph()}, 0)
    preview = service.workspaces.path_for(None)
    before = preview.read_bytes()
    service.close()
    restored = WebService(tmp_path)
    try:
        assert preview.name == "preview.json"
        assert preview.read_bytes() == before
        assert restored.workspace()["configuration"]["revision"] == config["revision"]
        assert not restored.manager.store.main_path.exists()
        assert not (tmp_path / "workspaces").exists()
    finally:
        restored.close()

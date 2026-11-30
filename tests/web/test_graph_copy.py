import copy
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from obliviousmic.storage import atomic_json
from obliviousmic.web.service import WebService
from tests.graph.test_transactions import graph
from tests.web.test_api import client, login, wait


@pytest.mark.parametrize("named", [False, True])
def test_copy_saved_graph_routes_and_parameter_links_without_switching_or_runtime_copy(
    tmp_path, named
):
    service = WebService(tmp_path)
    with client(service) as c:
        assert c.post("/api/v1/processing-graphs/default/copy").status_code == 401
        login(c)
        source = service.create_workspace("Calls")["profile_id"] if named else None
        service.workspaces.rename(source, "原图")
        if source:
            service.activate_profile(source)
        doc = graph(config={"max_gain_db": 4})
        doc["execution"] = "dag"
        doc["nodes"][0]["type"] = "core.capture"
        doc["nodes"][-1]["type"] = "core.device_sink"
        doc["nodes"][1]["position"] = {"x": 120, "y": 240}
        result = service.save_apply_graph({"graph": doc}, 0, 0)
        assert wait(service, result["job"])["state"] == "completed"
        state = service.workspaces.state_for(source)
        bindings = {
            "inputs": {"source": "audio:" + "a" * 64},
            "outputs": {"sink": "audio:" + "b" * 64},
        }
        routes = {
            "routes": service.workspaces.load(source)["routes"],
            "input_format": {"sample_rate": 16000, "channels": 1},
            "negotiated_output_rate": 16000,
        }
        service.workspaces.save_device_bindings(source, bindings)
        atomic_json(state / "device_routes.json", routes)
        assert (state / "main.json").exists()
        before = service.workspaces.load(source)
        source_bytes = service.workspaces.path_for(source).read_bytes()
        runtime = service.manager.active
        service.devices = SimpleNamespace(state="running", worker=None, stop=lambda: None)
        response = c.post(f"/api/v1/processing-graphs/{source or 'default'}/copy")
        assert response.status_code == 200, response.text
        entry = response.json()
        assert entry["name"] == "分支 · 原图" and entry["profile_id"] != source
        assert service.active_profile == source and service.manager.active is runtime
        assert service.devices.state == "running"
        service.devices = None
        copied = service.workspaces.load(entry["profile_id"])
        assert copied["revision"] == 0
        expected = copy.deepcopy(before["graph"])
        expected["revision"] = 1
        assert copied["graph"] == expected and copied["routes"] == before["routes"]
        assert service.workspaces.path_for(source).read_bytes() == source_bytes
        target_state = service.workspaces.state_for(entry["profile_id"])
        assert copied["device_bindings"] == bindings
        assert not (target_state / "endpoint_device_routes.json").exists()
        assert json.loads((target_state / "device_routes.json").read_text()) == routes
        assert not (target_state / "main.json").exists()
        assert set(
            next(r for r in service.workspaces._records() if r["profile_id"] == entry["profile_id"])
        ) == {"profile_id", "name"}
        service.activate_profile(entry["profile_id"])
        assert service.manager.revision == 0 and not service.manager.compiled
        changed = copy.deepcopy(copied["graph"])
        changed["nodes"][1]["position"] = {"x": 700, "y": 800}
        applied = service.save_apply_graph({"graph": changed}, 0, 0)
        assert wait(service, applied["job"])["state"] == "completed"
        assert service.manager.parameter_state("module")["settings"]["max_gain_db"] == 4
        assert service.workspaces.path_for(source).read_bytes() == source_bytes
        service.workspaces.delete(source)
        assert service.workspaces.load(entry["profile_id"])["graph"]["nodes"][1]["position"] == {
            "x": 700,
            "y": 800,
        }


def test_copy_inactive_unfinished_saved_graph_and_unique_bounded_names(tmp_path):
    service = WebService(tmp_path)
    try:
        source = service.create_workspace("名" * 128)["profile_id"]
        unfinished = graph()
        unfinished["edges"] = []
        service.workspaces.save(source, {"graph": unfinished}, expected_revision=0)
        first, second = service.duplicate_graph(source), service.duplicate_graph(source)
        assert first["name"].startswith("分支 · ") and len(first["name"]) == 128
        assert second["name"].endswith(" (2)") and len(second["name"]) == 128
        assert first["profile_id"] != second["profile_id"]
        assert service.workspaces.load(first["profile_id"])["graph"]["edges"] == []
        assert service.active_profile is None
    finally:
        service.close()


def test_copy_failure_rolls_back_new_folder_and_index_only(tmp_path):
    service = WebService(tmp_path)
    try:
        entries = service.workspaces._records()
        folders = sorted(service.workspaces.directory.iterdir())
        source = service.workspaces.path_for(None).read_bytes()
        real = atomic_json

        def fail_index(path, value):
            if path == service.workspaces.index:
                raise OSError("disk full")
            return real(path, value)

        with patch("obliviousmic.graph_store.atomic_json", side_effect=fail_index):
            with pytest.raises(OSError, match="disk full"):
                service.duplicate_graph(None)
        assert service.workspaces._records() == entries
        assert sorted(service.workspaces.directory.iterdir()) == folders
        assert service.workspaces.path_for(None).read_bytes() == source
        with pytest.raises(KeyError):
            service.duplicate_graph("missing")
    finally:
        service.close()

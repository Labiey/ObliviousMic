import copy
import json
from unittest.mock import patch

import pytest

from obliviousmic.parameter_links import ParameterLinks
from obliviousmic.storage import atomic_json
from obliviousmic.web.service import WebService
from obliviousmic.workspaces import ConfigurationConflict
from tests.graph.test_transactions import graph
from tests.web.test_api import client, login, wait
from tests.web.test_presets import register

MID = "org.obliviousmic.loudness"


@pytest.fixture
def service(tmp_path):
    result = WebService(tmp_path)
    yield result
    result.close()


def linked_graph(preset, *, node_id="module"):
    result = graph()
    result["nodes"][1].update(id=node_id, preset_id=preset["preset_id"])
    result["edges"] = [
        {"from": "source.audio", "to": f"{node_id}.audio"},
        {"from": f"{node_id}.audio", "to": "sink.audio"},
    ]
    return result


def edit(record, **values):
    return {
        "module_id": record["module_id"],
        "preset_id": record["preset_id"],
        "version": record["module_version"],
        "expected_revision": record["revision"],
        "settings": {**record["settings"], **values},
    }


def test_shared_nodes_defaults_workspaces_and_restart_use_one_store(service):
    preset = service.presets.create(MID, "Calls", {"max_gain_db": 6})
    first = linked_graph(preset)
    first["nodes"].insert(2, {"id": "second", "type": MID, "preset_id": preset["preset_id"]})
    saved = service.save_configuration(
        {
            "graph": first,
        },
        0,
    )
    second_id = service.create_workspace("Second")["profile_id"]
    service.activate_profile(second_id)
    service.save_configuration({"graph": linked_graph(preset)}, 0)
    service.save_configuration({}, 1, preset_updates=[edit(preset, max_gain_db=4)])
    assert service.workspace()["configuration"]["graph"]["nodes"][1]["settings"]["max_gain_db"] == 4
    service.activate_profile(None)
    config = service.workspace()["configuration"]
    assert [n["settings"]["max_gain_db"] for n in config["graph"]["nodes"] if n["type"] == MID] == [
        4,
        4,
    ]
    assert "module_settings" not in config
    assert config["revision"] == saved["revision"]  # Shared changes do not rewrite every workspace.
    restored = WebService(service.root)
    try:
        assert (
            restored.workspace()["configuration"]["graph"]["nodes"][1]["settings"]["max_gain_db"]
            == 4
        )
        assert len(restored.workspace()["linked_presets"]) == 1
    finally:
        restored.close()


def test_credentials_belong_to_the_parameter_table_and_shared_save_is_atomic(service):
    register(service)
    preset = service.presets.create("example.voice", "Shared", {"threshold": 0.7})
    first = graph(kind="example.voice", config={"api_key": "first-only"})
    first["nodes"][1]["preset_id"] = preset["preset_id"]
    first["nodes"].insert(
        2,
        {
            "id": "second",
            "type": "example.voice",
            "preset_id": preset["preset_id"],
            "settings": {"api_key": "second-only"},
        },
    )
    service.save_configuration({"graph": first}, 0)
    before = service.workspace()
    updated = edit(preset, threshold=0.2, api_key="never-shared")
    with patch("obliviousmic.parameter_links.atomic_json", wraps=atomic_json) as write:

        def fail_once(path, payload):
            if write.call_count == 3:
                raise OSError("fixture disk error")
            return atomic_json(path, payload)

        write.side_effect = fail_once
        with pytest.raises(OSError):
            service.save_configuration({}, 1, preset_updates=[updated])
    assert service.workspace() == before
    assert not service.parameter_links.journal.exists()
    service.save_configuration({}, 1, preset_updates=[updated])
    after = service.workspace()["configuration"]
    nodes = [n for n in after["graph"]["nodes"] if n["type"] == "example.voice"]
    assert [n["settings"]["api_key"] for n in nodes] == ["never-shared", "never-shared"]
    assert all(n["settings"]["threshold"] == 0.2 for n in nodes)
    assert "never-shared" in service.presets._path("example.voice", preset["preset_id"]).read_text()
    with pytest.raises(ConfigurationConflict, match="preset_revision_conflict"):
        service.save_configuration(
            {"routes": {**after["routes"], "input_device": "audio:" + "a" * 64}},
            2,
            preset_updates=[updated],
        )
    assert service.workspace()["configuration"] == after


def test_link_updates_do_not_mutate_applied_graph_and_reapply_uses_canonical_values(service):
    preset = service.presets.create(MID, "Live", {"max_gain_db": 6})
    definition = linked_graph(preset)
    saved = service.save_configuration({"graph": definition}, 0)
    wait(service, service.graph_transaction(saved["graph"], 0, "warm"))
    assert service.manager.parameter_state("module")["settings"]["max_gain_db"] == 6
    service.save_configuration({}, 1, preset_updates=[edit(preset, max_gain_db=3)])
    assert service.manager.parameter_state("module")["settings"]["max_gain_db"] == 6
    forged = copy.deepcopy(definition)
    forged["revision"] = 2
    forged["nodes"][1]["settings"] = {"max_gain_db": 40}
    wait(service, service.graph_transaction(forged, 1, "warm"))
    assert service.manager.parameter_state("module")["settings"]["max_gain_db"] == 3


def test_delete_requires_unlink_and_missing_links_can_be_repaired_in_webui(service):
    preset = service.presets.create(MID, "Keep", {"max_gain_db": 6})
    service.save_configuration({"graph": linked_graph(preset)}, 0)
    with client(service) as c:
        login(c)
        url = f"/api/v1/modules/{MID}/presets/{preset['preset_id']}"
        assert (
            c.request("DELETE", url, json={"expected_revision": 1}).json()["error"]
            == "preset_in_use"
        )
        # An externally removed file must not lock the user out of the workbench.
        service.presets._path(MID, preset["preset_id"]).unlink()
        result = c.get("/api/v1/workspace")
        assert result.status_code == 200
        assert result.json()["linked_presets"][0]["compatible"] is False
        repaired = result.json()["configuration"]["graph"]
        del repaired["nodes"][1]["preset_id"]
        service.save_configuration({"graph": repaired}, 1)
        assert service.workspace()["linked_presets"][0]["compatible"]
        assert service.workspace()["configuration"]["graph"]["nodes"][1]["preset_id"]


@pytest.mark.parametrize("combined", [False, True])
def test_old_graph_cannot_block_table_save_but_is_still_rejected_on_apply(service, combined):
    register(service)
    preset = service.presets.create("example.voice", "Versions", {"threshold": 0.5})
    definition = graph(kind="example.voice")
    definition["nodes"][1].update(module_version="1.0.0", preset_id=preset["preset_id"])
    service.save_configuration({"graph": definition}, 0)
    register(service, "2.0.0", maximum=2)
    before_graph = service.workspaces.path_for(None).read_bytes()
    before_runtime = service.manager.active
    update = {**edit(preset, threshold=1.5), "version": "2.0.0"}
    if combined:
        service.save_configuration({}, 1, preset_updates=[update])
    else:
        saved = service.parameter_links.update(
            "example.voice", preset["preset_id"], {"settings": update["settings"]}, 1, "2.0.0"
        )
        assert saved["revision"] == 2
    assert (
        service.presets.get("example.voice", preset["preset_id"], "2.0.0")["settings"]["threshold"]
        == 1.5
    )
    if not combined:
        assert service.workspaces.path_for(None).read_bytes() == before_graph
    assert service.manager.active is before_runtime
    assert service.workspace()["linked_presets"][0]["compatible"] is False
    # Saving an unfinished old graph remains possible, without applying it.
    stored = service.save_configuration({"graph": definition}, 2 if combined else 1)
    assert stored["revision"] == (3 if combined else 2)
    assert stored["graph"]["nodes"][1]["module_version"] == "1.0.0"
    with pytest.raises(ValueError, match="preset_link_incompatible"):
        service.setup.graph(stored["graph"], None)
    with client(service) as c:
        login(c)
        assert c.post("/api/v1/graphs/main/validate", json=stored["graph"]).status_code == 400
        failed = wait(service, service.graph_transaction(stored["graph"], 0, "warm"))
        assert failed["state"] == "failed"
        assert failed["error_code"] == "preset_link_incompatible"
        repaired = copy.deepcopy(stored["graph"])
        repaired["nodes"][1]["module_version"] = "2.0.0"
        assert c.post("/api/v1/graphs/main/validate", json=repaired).status_code == 200
    assert service.manager.active is before_runtime


def test_interrupted_shared_save_recovers_and_api_saves_workspace_and_preset_together(service):
    preset = service.presets.create(MID, "Recovery", {})
    service.save_configuration({"graph": linked_graph(preset)}, 0)
    with client(service) as c:
        login(c)
        response = c.put(
            "/api/v1/workspace/configuration",
            json={
                "change": {},
                "expected_revision": 1,
                "preset_updates": [edit(preset, max_gain_db=5)],
            },
        )
        assert response.status_code == 200
        assert response.json()["graph"]["nodes"][1]["settings"]["max_gain_db"] == 5
        record = service.presets._read(MID, preset["preset_id"])
        record["settings"]["max_gain_db"] = 2
        record["revision"] += 1
        atomic_json(
            service.parameter_links.journal,
            [
                {
                    "path": str(
                        service.presets._path(MID, preset["preset_id"]).relative_to(service.root)
                    ),
                    "after": record,
                }
            ],
        )
        ParameterLinks(service.root, service.presets, service.workspaces)
        assert (
            service.workspace()["configuration"]["graph"]["nodes"][1]["settings"]["max_gain_db"]
            == 2
        )
        assert not service.parameter_links.journal.exists()
        assert (
            json.loads(service.presets._path(MID, preset["preset_id"]).read_text())["revision"] == 3
        )

"""Live table selection updates one node without reloading the audio graph."""

import copy

from obliviousmic.web.service import WebService
from tests.graph.test_transactions import graph, packet
from tests.web.test_api import client, login, wait


def table(service, name, **settings):
    record = service.presets.new_table("org.obliviousmic.loudness", name)
    service.parameter_links.update(
        record["module_id"],
        record["preset_id"],
        {"settings": {**record["settings"], **settings}},
        record["revision"],
    )
    return service.presets.get(record["module_id"], record["preset_id"], private=True)


def payload(service, record):
    return {
        "preset_id": record["preset_id"],
        "preset_revision": record["revision"],
        "expected_revision": service.manager.parameter_state("module")["parameter_revision"],
        "configuration_revision": service.workspaces.load(service.active_profile)["revision"],
    }


def test_live_switch_persists_reference_hot_settings_and_restore_without_changing_main_revision(
    tmp_path,
):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        wait(service, service.save_apply_graph({"graph": graph()}, 0, 0)["job"])
        record = table(service, "Quiet", target_lufs=-24)
        before = service.workspaces.load(None)
        active = service.manager.active
        main_revision, epoch = service.manager.revision, service.manager.epoch
        response = c.post("/api/v1/nodes/module/preset", json=payload(service, record))
        assert response.status_code == 200, response.text
        saved = response.json()["configuration"]
        assert saved["graph"]["nodes"][1]["preset_id"] == record["preset_id"]
        assert saved["graph"]["edges"] == before["graph"]["edges"]
        assert service.manager.active is active
        assert service.manager.parameter_state("module")["settings"]["target_lufs"] == -18
        service.manager.process(packet())
        service.manager.control.submit(lambda: None).result(timeout=3)
        assert service.manager.parameter_state("module")["preset_id"] == record["preset_id"]
        assert service.manager.parameter_state("module")["settings"]["target_lufs"] == -24
        assert service.graph_status()["state"] == "applied"
        assert service.manager.revision == main_revision and service.manager.epoch == epoch
        assert service.manager.snapshot_definition()["nodes"][1]["preset_id"] == record["preset_id"]
    restored = WebService(tmp_path)
    try:
        state = restored.manager.parameter_state("module")
        assert state["preset_id"] == record["preset_id"]
        assert state["settings"]["target_lufs"] == -24
        assert restored.graph_status()["state"] == "applied"
    finally:
        restored.close()


def test_non_hot_table_switch_and_stale_context_are_rejected_without_touching_graph(tmp_path):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        wait(service, service.save_apply_graph({"graph": graph()}, 0, 0)["job"])
        incompatible = table(service, "Budget change", max_gain_db=3)
        path = service.workspaces.path_for(None)
        before = path.read_bytes()
        state = service.manager.parameter_state("module")
        response = c.post("/api/v1/nodes/module/preset", json=payload(service, incompatible))
        assert response.json()["error"] == "live_preset_requires_reprepare"
        assert path.read_bytes() == before
        assert service.manager.parameter_state("module") == state
        record = table(service, "Valid", target_lufs=-22)
        stale = payload(service, record)
        stale["preset_revision"] -= 1
        assert c.post("/api/v1/nodes/module/preset", json=stale).status_code == 409
        stale = payload(service, record)
        stale["configuration_revision"] -= 1
        assert c.post("/api/v1/nodes/module/preset", json=stale).status_code == 409
        assert (
            c.post(
                "/api/v1/nodes/module/preset",
                json=payload(service, record),
                headers={"X-Workspace-Id": "other"},
            ).status_code
            == 409
        )
        assert path.read_bytes() == before


def test_accepted_table_survives_restart_even_without_another_input_packet(tmp_path):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        wait(service, service.save_apply_graph({"graph": graph()}, 0, 0)["job"])
        record = table(service, "Next request", target_lufs=-25)
        assert (
            c.post("/api/v1/nodes/module/preset", json=payload(service, record)).status_code == 200
        )
        assert service.manager.parameter_state("module")["parameter_revision"] == 0
    restored = WebService(tmp_path)
    try:
        current = restored.manager.parameter_state("module")
        assert current["settings"]["target_lufs"] == -25
        assert current["preset_id"] == record["preset_id"]
        assert current["parameter_revision"] == 1
        assert restored.graph_status()["state"] == "applied"
    finally:
        restored.close()


def test_live_switch_preserves_other_saved_draft_edits_and_later_hot_updates_keep_table_id(
    tmp_path,
):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        wait(service, service.save_apply_graph({"graph": graph()}, 0, 0)["job"])
        record = table(service, "Selected", target_lufs=-24)
        configuration = service.workspaces.load(None)
        edited = copy.deepcopy(configuration["graph"])
        edited["nodes"][0]["position"] = {"x": 111, "y": 222}
        service.workspaces.save(
            None, {"graph": edited}, expected_revision=configuration["revision"]
        )
        assert (
            c.post("/api/v1/nodes/module/preset", json=payload(service, record)).status_code == 200
        )
        service.manager.process(packet())
        service.manager.update_parameters("module", {"target_lufs": -23}, expected_revision=1)
        service.manager.process(packet(1))
        service.manager.control.submit(lambda: None).result(timeout=3)
        assert service.manager.parameter_state("module")["preset_id"] == record["preset_id"]
        assert service.workspaces.load(None)["graph"]["nodes"][0]["position"] == {
            "x": 111,
            "y": 222,
        }
        stored = service.manager.store.load_stable()["parameters"]["module"]
        assert stored["preset_id"] == record["preset_id"]
        assert stored["settings"]["target_lufs"] == -23

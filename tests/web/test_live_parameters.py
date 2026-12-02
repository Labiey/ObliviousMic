import numpy as np

from obliviousmic.endpoint_devices import EndpointDeviceHost
from obliviousmic.plugins.declaration import parameter
from obliviousmic.sdk import Manifest, ModuleRegistration
from obliviousmic.web.service import WebService
from tests.graph.test_endpoints import graph as endpoint_graph
from tests.graph.test_transactions import graph, packet
from tests.helpers import SETTINGS, Identity, declaration
from tests.web.test_api import client, login, wait
from tests.web.test_endpoint_devices import Backend, until


def test_inactive_and_unapplied_nodes_have_actionable_errors_without_starting_devices(tmp_path):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        for method in ("get", "patch"):
            kwargs = {"json": {"change": {"target_lufs": -24}, "expected_revision": 0}}
            response = getattr(c, method)(
                "/api/v1/nodes/module/parameters", **(kwargs if method == "patch" else {})
            )
            assert response.status_code == 400
            assert response.json()["error"] == "live_parameters_inactive"
        assert service.devices is None and service.endpoint_devices is None
        wait(service, service.graph_transaction(graph(), 0, "warm"))
        for method in ("get", "patch"):
            response = getattr(c, method)(
                "/api/v1/nodes/new_draft_node/parameters",
                **(kwargs if method == "patch" else {}),
            )
            assert response.status_code == 400
            assert response.json()["error"] == "live_parameters_node_not_applied"
        assert service.manager.parameter_state("module")["parameter_revision"] == 0


def test_loudness_hot_update_and_max_gain_reapply_are_distinct(tmp_path):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        wait(service, service.graph_transaction(graph(), 0, "warm"))
        url = "/api/v1/nodes/module/parameters"
        before = c.get(url).json()
        assert before["settings"]["max_gain_db"] == 12
        rejected = c.patch(url, json={"change": {"max_gain_db": 6}, "expected_revision": 0})
        assert rejected.status_code == 400
        assert c.get(url).json() == before
        assert (
            c.patch(url, json={"change": {"target_lufs": -24}, "expected_revision": 0}).status_code
            == 200
        )
        service.manager.process(packet())
        current = c.get(url).json()
        assert current["parameter_revision"] == 1
        assert current["settings"]["target_lufs"] == -24
        assert current["settings"]["max_gain_db"] == 12
        result = wait(
            service, service.graph_transaction(graph(2, config={"max_gain_db": 6}), 1, "warm")
        )
        assert result["result"]["state"] == "COMMITTED"
        assert c.get(url).json()["settings"]["max_gain_db"] == 6


def test_parameter_reads_and_writes_are_blocked_during_graph_switch(tmp_path):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        wait(service, service.graph_transaction(graph(), 0, "warm"))
        tx = service.manager.stage(graph(2), expected_revision=1)
        service.manager.request_commit(tx.id)
        url = "/api/v1/nodes/module/parameters"
        assert c.get(url).json()["error"] == "live_parameters_graph_switching"
        assert (
            c.patch(url, json={"change": {"target_lufs": -24}, "expected_revision": 0}).json()[
                "error"
            ]
            == "live_parameters_graph_switching"
        )


def start_workbench(c, service, nodes, edges, *, presets=None):
    document = endpoint_graph(
        [("mic", "core.capture"), *nodes, ("speaker", "core.device_sink")], edges
    )
    for node in document["nodes"]:
        if presets and node["id"] in presets:
            node["preset_id"] = presets[node["id"]]
    result = wait(service, service.save_apply_graph({"graph": document}, 0, 0)["job"])
    assert result["state"] == "completed" and result["result"]["state"] == "COMMITTED", result
    host = service.endpoint_devices = EndpointDeviceHost(service.manager, Backend())
    bindings = {"inputs": {"mic": 1}, "outputs": {"speaker": 2}}
    assert c.get("/api/v1/endpoint-devices/parameters").status_code == 409
    assert host.start(bindings)["state"] == "running"
    return host


def test_workbench_temporary_updates_never_enter_stable_or_later_persistent_patches(tmp_path):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        host = start_workbench(
            c,
            service,
            [("loudness", "org.obliviousmic.loudness")],
            [("mic.audio", "loudness.audio"), ("loudness.audio", "speaker.audio")],
        )
        url = "/api/v1/endpoint-devices/parameters"
        graph = c.get(url).json()
        assert [n["id"] for n in graph["nodes"]] == ["loudness"]
        node = graph["nodes"][0]
        assert node["settings_schema"]["properties"]["target_lufs"]["workbench_control"] == "knob"
        assert "max_gain_db" not in node["settings_schema"]["properties"]
        assert node["save_target"]["kind"] == "preset"

        parameters = "/api/v1/nodes/loudness/parameters"
        change = {"session_id": graph["session_id"], "expected_revision": 0}
        assert c.patch(parameters, json={**change, "change": {"max_gain_db": 6}}).status_code == 400
        assert (
            c.patch(parameters, json={**change, "change": {"target_lufs": -26}}).status_code == 200
        )
        pending = c.get(url).json()["nodes"][0]
        assert pending["pending"] and pending["parameter_revision"] == 0
        assert pending["settings"]["target_lufs"] == -26

        def process(revision):
            callback = host.inputs["mic"]["stream"].options["callback"]
            callback(np.full((1600, 1), 0.03, np.float32), 1600, None, False)
            until(
                lambda: (
                    service.manager.parameter_state("loudness")["parameter_revision"] == revision
                )
            )
            service.manager.control.submit(lambda: None).result(timeout=3)

        process(1)
        assert service.manager.parameter_state("loudness")["settings"]["target_lufs"] == -26
        assert not service.manager.store.load_stable()["parameters"]
        assert "target_lufs" in c.get(url).json()["nodes"][0]["temporary"]
        assert (
            c.patch(
                parameters,
                json={
                    "expected_revision": 1,
                    "change": {"dead_zone_lu": 2.0},
                },
            ).status_code
            == 200
        )
        process(2)
        persisted = service.manager.store.load_stable()["parameters"]["loudness"]["settings"]
        assert (persisted["target_lufs"], persisted["dead_zone_lu"]) == (-18, 2.0)
        assert host.stop()["state"] == "stopped"
        assert host.start()["session_id"] != graph["session_id"]
        assert (
            c.patch(parameters, json={**change, "change": {"target_lufs": -24}}).status_code == 409
        )
        assert service.manager.parameter_state("loudness")["settings"]["target_lufs"] == -18


def test_workbench_save_is_revision_checked_and_atomic_for_shared_presets(tmp_path):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        start_workbench(
            c,
            service,
            [("volume_1", "core.volume"), ("volume_2", "core.volume")],
            [
                ("mic.audio", "volume_1.audio"),
                ("volume_1.audio", "volume_2.audio"),
                ("volume_2.audio", "speaker.audio"),
            ],
        )
        url = "/api/v1/endpoint-devices/parameters"
        graph = c.get(url).json()
        first, second = graph["nodes"]
        table = first["save_target"]
        assert table["kind"] == "preset" and table == second["save_target"]
        payload = {
            "session_id": graph["session_id"],
            "configuration_revision": graph["configuration_revision"],
            "changes": [
                {
                    "node_id": node["id"],
                    "preset_revision": table["revision"],
                    "change": {"volume": gain},
                }
                for node, gain in zip(graph["nodes"], (0.5, 2.0), strict=True)
            ],
        }
        before = service.workspaces.load(None)
        conflict = c.put(url, json=payload)
        assert conflict.status_code == 409
        assert conflict.json()["error"] == "live_workbench_shared_preset_conflict"
        assert service.workspaces.load(None) == before

        payload["changes"][1]["change"]["volume"] = 0.5
        saved = c.put(url, json=payload)
        assert saved.status_code == 200, saved.json()
        (record,) = saved.json()["saved_presets"]
        assert record["revision"] == table["revision"] + 1
        assert record["settings"]["volume"] == 0.5
        assert saved.json()["configuration"]["graph"]["edges"] == before["graph"]["edges"]
        assert service.manager.parameter_state(first["id"])["settings"]["volume"] == 1.0
        assert c.put(url, json=payload).status_code == 409


def test_workbench_tts_switch_uses_selected_table_keys_and_keeps_current_session(tmp_path):
    service = WebService(tmp_path)
    module = "org.obliviousmic.tts"
    manifest = declaration(module)
    schema = {
        **SETTINGS,
        "properties": {
            **SETTINGS["properties"],
            "provider": parameter("string", "azure", "hot", enum=["azure", "qwen"]),
            "azure_api_key": parameter("string", "", "hot", secret=True),
            "qwen_api_key": parameter("string", "", "hot", secret=True),
        },
    }
    service.registry.register(
        ModuleRegistration(Manifest(manifest), schema, lambda: Identity(manifest))
    )
    azure = service.presets.create(module, "Azure", {"azure_api_key": "fixture-azure"})
    qwen = service.presets.create(
        module, "Qwen", {"provider": "qwen", "qwen_api_key": "fixture-qwen"}
    )
    reprepare = service.presets.create(module, "Higher buffer budget", {"block": 320})

    with client(service) as c:
        login(c)
        host = start_workbench(
            c,
            service,
            [("tts", module)],
            [("mic.audio", "tts.audio"), ("tts.audio", "speaker.audio")],
            presets={"tts": azure["preset_id"]},
        )
        url = "/api/v1/endpoint-devices/parameters"
        parameters = "/api/v1/nodes/tts/parameters"
        initial = c.get(url).json()
        selection = initial["nodes"][0]["preset_selection"]
        assert selection["running_id"] == selection["saved_id"] == azure["preset_id"]
        options = {p["name"]: p for p in selection["options"]}
        assert options["Qwen"]["settings"]["provider"] == "qwen"
        assert not options["Higher buffer budget"]["switchable"]
        assert "fixture-" not in str(initial)

        apply = {"session_id": initial["session_id"], "expected_revision": 0, "change": {}}

        def reference(table):
            return {"preset_id": table["preset_id"], "preset_revision": table["revision"]}

        assert (
            c.patch(parameters, json={**apply, **reference(qwen), "preset_revision": 0}).status_code
            == 409
        )
        rejected = c.patch(parameters, json={**apply, **reference(reprepare)})
        assert rejected.json()["error"] == "live_preset_requires_reprepare"
        assert c.patch(parameters, json={**apply, **reference(qwen)}).status_code == 200
        pending = c.get(url).json()["nodes"][0]
        assert (
            pending["pending"]
            and pending["preset_selection"]["temporary"]["preset_id"] == qwen["preset_id"]
        )
        assert pending["settings"]["provider"] == "qwen" and not pending["temporary"]
        assert pending["saved_settings"]["provider"] == "azure"
        assert set(pending["unsaved_secrets"]) == {"azure_api_key", "qwen_api_key"}
        assert "fixture-" not in str(pending)

        callback = host.inputs["mic"]["stream"].options["callback"]
        callback(np.zeros((1600, 1), np.float32), 1600, None, False)
        until(lambda: service.manager.parameter_state("tts")["parameter_revision"] == 1)
        runtime = service.manager.parameter_state("tts")["settings"]
        assert runtime["provider"] == "qwen"
        assert runtime["qwen_api_key"] == "fixture-qwen" and runtime["azure_api_key"] == ""
        assert service.manager.store.load_stable()["parameters"] == {}
        assert service.workspaces.load(None)["revision"] == initial["configuration_revision"]

        assert host.stop()["state"] == "stopped"
        restarted = host.start()
        assert restarted["session_id"] != initial["session_id"]
        assert service.manager.parameter_state("tts")["settings"]["provider"] == "azure"

        saved = c.put(
            url,
            json={
                "session_id": restarted["session_id"],
                "configuration_revision": initial["configuration_revision"],
                "changes": [{"node_id": "tts", "change": {}, **reference(qwen)}],
            },
        )
        assert saved.status_code == 200, saved.json()
        assert (
            next(n for n in saved.json()["configuration"]["graph"]["nodes"] if n["id"] == "tts")[
                "preset_id"
            ]
            == qwen["preset_id"]
        )
        assert saved.json()["saved_presets"][0]["revision"] == qwen["revision"]
        assert service.manager.parameter_state("tts")["settings"]["provider"] == "azure"
        later = c.get(url).json()["nodes"][0]
        assert later["settings"]["provider"] == "azure"
        assert later["saved_settings"]["provider"] == "qwen"
        assert set(later["unsaved_secrets"]) == {"azure_api_key", "qwen_api_key"}
        assert set(saved.json()["unsaved_secrets"]["tts"]) == {"azure_api_key", "qwen_api_key"}

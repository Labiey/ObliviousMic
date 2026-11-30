import numpy as np
import pytest
from fastapi.testclient import TestClient

from obliviousmic.profiles import ProfileStore
from obliviousmic.sdk import Manifest, ModuleRegistration
from obliviousmic.sdk.declaration import audio, manifest, parameter, settings
from obliviousmic.storage import StateStore
from obliviousmic.web.api import create_app
from obliviousmic.web.service import WebService
from obliviousmic.workspaces import DEFAULT_GRAPH


def register(service):
    registration = ModuleRegistration(
        Manifest(manifest("example.voice", [audio("audio")], [audio("audio")])),
        settings({"profile_id": parameter("string", "", format="profile_id")}),
        lambda: None,
        setup={
            "profile_required": True,
            "settings_bindings": {"profile_id": {"source": "profile"}},
        },
    )
    service.registry.register(registration)


def voice_graph(pid):
    return {
        "graph_schema": 1,
        "graph_id": "voice",
        "revision": 1,
        "nodes": [
            {"id": "voice", "type": "example.voice", "settings": {"profile_id": pid}},
            {"id": "sink", "type": "core.sink"},
        ],
        "edges": [{"from": "voice.audio", "to": "sink.audio"}],
    }


def test_voices_and_workspaces_have_independent_lifetimes_and_api(tmp_path):
    service = WebService(tmp_path)
    with TestClient(
        create_app(service, token="fixture"),
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 50000),
    ) as client:
        assert client.get("/api/v1/voices").status_code == 401
        client.headers["Authorization"] = "Bearer fixture"
        workspace = client.post("/api/v1/workspaces", json={"name": "Laptop"}).json()
        assert client.get("/api/v1/voices").json() == {"voices": []}
        client.post("/api/v1/workspace/activate", json={"profile_id": workspace["profile_id"]})
        before = service.workspace()
        first = client.post("/api/v1/voices", json={"name": "Me"}).json()["profile_id"]
        second = client.post("/api/v1/voices", json={"name": "Guest"}).json()["profile_id"]
        assert service.workspace() == before
        assert len(client.get("/api/v1/workspaces").json()["workspaces"]) == 2
        assert len(client.get("/api/v1/voices").json()["voices"]) == 2
        assert client.patch(f"/api/v1/voices/{first}", json={"name": "Renamed"}).status_code == 200
        assert service.workspaces.get(workspace["profile_id"])["name"] == "Laptop"
        assert client.delete(f"/api/v1/voices/{second}").status_code == 200
    restored = WebService(tmp_path)
    try:
        assert restored.active_profile == workspace["profile_id"]
        assert restored.manager.profiles.get(first)["name"] == "Renamed"
        assert len(restored.manager.profiles.list()) == 1
        assert len(restored.workspaces.list()) == 2
    finally:
        restored.close()


def test_multiple_identities_bind_explicitly_without_workspace_fallback(tmp_path):
    service = WebService(tmp_path)
    try:
        register(service)
        workspace = service.create_workspace("Laptop")["profile_id"]
        service.activate_profile(workspace)
        first = service.create_voice("Me")["profile_id"]
        second = service.create_voice("Guest")["profile_id"]
        graph = voice_graph(first)
        graph["nodes"].append(
            {"id": "voice2", "type": "example.voice", "settings": {"profile_id": second}}
        )
        assert service.setup.graph(graph, None) == graph
        empty = voice_graph("")
        assert service.setup.graph(empty, None)["nodes"][0]["settings"]["profile_id"] == ""
        assert service.setup.status("example.voice")["state"] == "profile_required"
        service.save_configuration({"graph": graph}, 0)
        assert service.voice_references(first) and service.voice_references(second)
        with pytest.raises(ValueError, match="voice_in_use"):
            service.delete_voice(first)
        service.save_configuration({"graph": DEFAULT_GRAPH}, 1)
        for table in service.presets.records():
            if table["settings"].get("profile_id") == first:
                service.presets.update(
                    table["module_id"],
                    table["preset_id"],
                    {"settings": {"profile_id": ""}},
                    table["revision"],
                )
        service.delete_voice(first)
        assert service.manager.profiles.get(second)["name"] == "Guest"
        assert service.workspaces.get(workspace)["name"] == "Laptop"
    finally:
        service.close()


def test_current_graph_and_initialized_resources_survive_restart(tmp_path):
    profiles = ProfileStore(tmp_path)
    pid = profiles.create("Laptop")["profile_id"]
    source = tmp_path / "fixture.npy"
    np.save(source, np.array([1, 0], np.float32))
    artifact = profiles.add_artifact(pid, "example.voice", "embedding", source, {}, "fixture")
    model = profiles.artifact_path(artifact)
    before = model.read_bytes()
    service = WebService(tmp_path)
    register(service)
    saved = service.save_configuration({"graph": voice_graph(pid)}, 0)
    preset_id = saved["graph"]["nodes"][0]["preset_id"]
    service.close()
    restored = WebService(tmp_path)
    try:
        register(restored)
        node = restored.workspace()["configuration"]["graph"]["nodes"][0]
        assert node["preset_id"] == preset_id
        assert node["settings"]["profile_id"] == pid
        assert model.read_bytes() == before
        assert not (tmp_path / "workspaces").exists()
    finally:
        restored.close()


def test_parameter_resources_stable_graphs_and_pending_jobs_protect_deletion(tmp_path):
    service = WebService(tmp_path)
    try:
        register(service)
        pid = service.create_voice("Keep")["profile_id"]
        service.save_configuration({"graph": voice_graph(pid)}, 0)
        assert any(r["kind"] == "preset" for r in service.voice_references(pid))
        with pytest.raises(ValueError, match="voice_in_use"):
            service.delete_voice(pid)
        service.save_configuration({"graph": DEFAULT_GRAPH}, 1)
        for record in service.presets.records():
            if record["settings"].get("profile_id") == pid:
                service.presets.update(
                    record["module_id"],
                    record["preset_id"],
                    {"settings": {**record["settings"], "profile_id": ""}},
                    record["revision"],
                )
        with pytest.MonkeyPatch.context() as monkeypatch:
            monkeypatch.setattr(StateStore, "load_stable", lambda _: {"graph": voice_graph(pid)})
            with pytest.raises(ValueError, match="voice_in_use"):
                service.delete_voice(pid)
        with pytest.MonkeyPatch.context() as monkeypatch:
            monkeypatch.setattr(service.jobs, "list", lambda: [{"state": "running"}])
            with pytest.raises(ValueError, match="voice_in_use"):
                service.delete_voice(pid)
        service.delete_voice(pid)
        assert pid not in [p["profile_id"] for p in service.manager.profiles.list()]
    finally:
        service.close()

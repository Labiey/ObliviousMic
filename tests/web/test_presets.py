import copy
import json
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from obliviousmic.presets import PresetStore
from obliviousmic.sdk import Manifest, ModuleRegistration
from obliviousmic.sdk.declaration import audio, manifest, parameter, settings
from obliviousmic.web.api import create_app
from obliviousmic.web.service import WebService
from obliviousmic.workspaces import ConfigurationConflict


def register(service, version="1.0.0", maximum=1):
    document = manifest("example.voice", [audio()], [audio()])
    document["module_version"] = version
    schema = settings(
        {
            "threshold": parameter("number", 0.5, minimum=0, maximum=maximum),
            "profile_id": parameter("string", "", format="profile_id"),
            "api_key": parameter("string", "", secret=True),
            "options": parameter("object", {"nested": [1, 2]}),
        }
    )
    schema["required"] = ["threshold", "api_key"]
    service.registry.register(ModuleRegistration(Manifest(document), schema, lambda: None))


@pytest.fixture
def service(tmp_path):
    result = WebService(tmp_path)
    register(result)
    try:
        yield result
    finally:
        result.close()


def test_module_parameter_refresh_does_not_scan_other_modules(service, monkeypatch):
    service.presets.new_table("example.voice", "Voice one")
    service.presets.new_table("example.voice", "Voice two")
    service.presets.new_table("core.volume", "Unrelated volume")
    read = service.presets._read
    modules = []

    def tracked(module_id, preset_id):
        modules.append(module_id)
        return read(module_id, preset_id)

    monkeypatch.setattr(service.presets, "_read", tracked)
    assert len(service.presets.list("example.voice")) == 2
    service.presets.ensure_default("example.voice")
    assert modules and set(modules) == {"example.voice"}
    assert len(service.presets.records()) == 3  # Global management still sees all modules.


def test_named_tables_store_credentials_privately_and_do_not_change_workspace(service):
    before = copy.deepcopy(service.workspace())
    voice = service.create_voice("Alice")["profile_id"]
    supplied = {"threshold": 0.8, "profile_id": voice, "api_key": "fixture-credential"}
    first = service.presets.create("example.voice", "  Meeting  ", supplied)
    second = service.presets.create("example.voice", "Gaming", {"threshold": 0.2})
    assert first["name"] == "Meeting"
    assert first["secret_fields"] == ["api_key"]
    assert first["settings"]["profile_id"] == voice
    assert "api_key" not in first["settings"]
    assert first["settings"]["options"] == {"nested": [1, 2]}
    assert service.workspace() == before
    stored = service.presets._read("example.voice", first["preset_id"])
    assert stored["table_schema"] == 2 and "api_key" not in stored["settings"]
    assert stored["private_settings"] == {"api_key": "fixture-credential"}
    assert "fixture-credential" not in json.dumps(service.presets.list("example.voice"))
    first["settings"]["options"]["nested"].append(3)
    supplied["threshold"] = 0.9
    loaded = PresetStore(service.root, service.registry).get("example.voice", first["preset_id"])
    assert loaded["settings"]["threshold"] == 0.8
    assert loaded["settings"]["options"] == {"nested": [1, 2]}
    assert len(service.presets.list("example.voice")) == 2
    assert second["settings"]["profile_id"] == ""
    with pytest.raises(ValueError, match="preset_name_exists"):
        service.presets.create("example.voice", "MEETING", {})


def test_retired_preset_schema_is_rejected_without_writing(service):
    store = service.presets
    first = store.create("example.voice", "Original", {})
    pid = first["preset_id"]
    path = store._path("example.voice", pid)
    raw = json.loads(path.read_text("utf-8"))
    del raw["table_schema"], raw["private_settings"]
    path.write_text(json.dumps(raw), encoding="utf-8")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="invalid parameter preset"):
        store.get("example.voice", pid)
    assert path.read_bytes() == before


def test_atomic_updates_conflicts_validation_and_delete_leave_snapshot_intact(service):
    store = service.presets
    first = store.create("example.voice", "Original", {})
    pid = first["preset_id"]
    for invalid in [{"threshold": 2}, {"unknown": "value"}, {"profile_id": "missing"}]:
        with pytest.raises(ValueError):
            store.update("example.voice", pid, {"settings": invalid}, 1)
        assert store.get("example.voice", pid) == first
    with patch("obliviousmic.presets.atomic_json", side_effect=OSError("fixture disk failure")):
        with pytest.raises(OSError):
            store.update("example.voice", pid, {"name": "Lost"}, 1)
    assert store.get("example.voice", pid) == first
    renamed = store.update("example.voice", pid, {"name": "Renamed"}, 1)
    assert renamed["revision"] == 2
    with pytest.raises(ConfigurationConflict):
        store.update("example.voice", pid, {"name": "Stale"}, 1)
    with pytest.raises(ConfigurationConflict):
        store.delete("example.voice", pid, 1)
    updated = store.update("example.voice", pid, {"settings": {"threshold": 0.1}}, 2)
    assert updated["revision"] == 3
    assert store.get("example.voice", pid)["settings"]["threshold"] == 0.1
    with pytest.raises(ValueError, match="preset_last_table"):
        store.delete("example.voice", pid, 3)
    other = store.create("example.voice", "Another", {})
    store.delete("example.voice", pid, 3)
    assert [r["preset_id"] for r in store.list("example.voice")] == [other["preset_id"]]
    with pytest.raises(KeyError):
        store.get("example.voice", pid)


def test_presets_check_pinned_version_and_remain_manageable_after_uninstall(service):
    record = service.presets.create("example.voice", "Old", {"threshold": 0.8})
    register(service, "2.0.0", maximum=0.6)
    assert service.presets.list("example.voice")[0]["compatible"] is False
    with pytest.raises(ValueError, match="preset_settings_incompatible"):
        service.presets.get("example.voice", record["preset_id"])
    assert service.presets.get("example.voice", record["preset_id"], "1.0.0")["compatible"]
    service.registry.remove("example.voice", "2.0.0")
    service.registry.remove("example.voice", "1.0.0")
    assert len([r for r in service.presets.list() if r["module_id"] == "example.voice"]) == 1
    assert all("settings" not in r for r in service.presets.list())
    assert service.presets.list("example.voice")[0]["compatible"] is False
    service.presets.update("example.voice", record["preset_id"], {"name": "Archived"}, 1)
    register(service)
    service.presets.create("example.voice", "Retained", {})
    service.presets.delete("example.voice", record["preset_id"], 2)


def test_upgraded_table_saves_with_the_schema_used_to_display_its_values(service):
    original = service.presets.new_table("example.voice", "Default", "1.0.0")
    pid = original["preset_id"]
    previous = service.registry.get("example.voice", "1.0.0")
    document = previous.manifest.document
    document["module_version"] = "1.3.0"
    schema = previous.settings_schema
    schema["properties"]["open_hold_ms"] = parameter(
        "integer", 10, minimum=0, maximum=10000, multipleOf=10
    )
    service.registry.register(ModuleRegistration(Manifest(document), schema, lambda: None))
    path = service.presets._path("example.voice", pid)
    before = path.read_bytes()
    with TestClient(
        create_app(service, token="fixture"),
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 50000),
        headers={"Authorization": "Bearer fixture"},
    ) as client:
        url = f"/api/v1/modules/example.voice/presets/{pid}"
        upgraded = client.get(url + "?version=1.3.0&private=true").json()
        listed = client.get("/api/v1/modules/example.voice/presets?version=1.3.0").json()
        assert listed["presets"][0]["module_version"] == "1.3.0"
        assert upgraded["module_version"] == "1.3.0"
        assert upgraded["settings"]["open_hold_ms"] == 10
        assert path.read_bytes() == before  # No implicit migration on read.
        pinned = client.get(url + "?version=1.0.0").json()
        assert pinned["module_version"] == "1.0.0"
        assert "open_hold_ms" not in pinned["settings"]
        upgraded["settings"].update(threshold=0.35, open_hold_ms=0)
        payload = {
            "expected_revision": upgraded["revision"],
            "version": upgraded["module_version"],
            "change": {"settings": upgraded["settings"]},
        }
        # The old version rejects the new field: this is the original failure.
        assert client.patch(url, json={**payload, "version": "1.0.0"}).status_code == 400
        assert path.read_bytes() == before
        result = client.patch(url, json=payload)
        assert result.status_code == 200
        assert result.json()["revision"] == original["revision"] + 1
        saved = json.loads(path.read_text("utf-8"))
        assert saved["module_version"] == "1.3.0"
        assert saved["settings"]["open_hold_ms"] == 0
        assert saved["settings"]["profile_id"] == original["settings"]["profile_id"]
        invalid = {**payload, "expected_revision": result.json()["revision"]}
        invalid["change"] = {"settings": {**upgraded["settings"], "open_hold_ms": 1}}
        assert client.patch(url, json=invalid).status_code == 400
        assert json.loads(path.read_text("utf-8")) == saved


def test_identity_references_survive_restart_and_presets_do_not_own_models(service):
    voice = service.create_voice("Alice")["profile_id"]
    record = service.presets.create("example.voice", "Alice quiet", {"profile_id": voice})
    assert {
        "kind": "preset",
        "id": record["preset_id"],
        "module_id": "example.voice",
    } in service.voice_references(voice)
    with pytest.raises(ValueError, match="voice_in_use"):
        service.delete_voice(voice)
    service.manager.profiles.rename(voice, "Alice renamed")
    assert (
        service.presets.get("example.voice", record["preset_id"])["settings"]["profile_id"] == voice
    )
    restored = WebService(service.root)
    try:
        assert any(r["kind"] == "preset" for r in restored.voice_references(voice))
        register(restored)
        restored.presets.create("example.voice", "Retained", {})
        restored.presets.delete("example.voice", record["preset_id"], 1)
        assert restored.manager.profiles.get(voice)["name"] == "Alice renamed"
        restored.delete_voice(voice)
    finally:
        restored.close()


def test_preset_api_is_authenticated_revisioned_and_never_applies_configuration(service):
    with TestClient(
        create_app(service, token="fixture"),
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 50000),
    ) as client:
        path = "/api/v1/modules/example.voice/presets"
        assert client.get("/api/v1/presets").status_code == 401
        assert client.post(path, json={"name": "Test", "settings": {}}).status_code == 401
        client.headers["Authorization"] = "Bearer fixture"
        before = service.workspace()
        created = client.post(
            path, json={"name": "Test", "settings": {"api_key": "fixture-only"}, "version": "1.0.0"}
        )
        assert created.status_code == 200
        record = created.json()
        url = path + "/" + record["preset_id"]
        assert "fixture-only" not in json.dumps(client.get(path).json())
        assert client.get(url + "?version=9.0.0").status_code == 400
        assert (
            client.patch(url, json={"expected_revision": 1, "change": {"name": "New"}}).status_code
            == 200
        )
        assert (
            client.patch(url, json={"expected_revision": 1, "change": {"name": "Old"}}).status_code
            == 409
        )
        assert client.request("DELETE", url, json={"expected_revision": 1}).status_code == 409
        assert (
            client.request("DELETE", url, json={"expected_revision": 2}).json()["error"]
            == "preset_last_table"
        )
        client.post(path, json={"name": "Retained"})
        assert client.request("DELETE", url, json={"expected_revision": 2}).status_code == 200
        assert client.get(url).status_code == 404
        assert service.workspace() == before

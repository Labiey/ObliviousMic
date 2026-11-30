import copy
import hashlib
import json
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import onnx
from fastapi.testclient import TestClient
from onnx import TensorProto, helper, numpy_helper

from obliviousmic.sdk import Manifest, ModuleRegistration
from obliviousmic.sdk.actions import ModuleAction
from obliviousmic.sdk.declaration import audio, manifest, parameter, settings
from obliviousmic.web.api import create_app
from obliviousmic.web.service import WebService


def environment(tmp_path):
    service = WebService(tmp_path / "data")
    resources = []
    for role, owner in [("speaker", "example.speaker"), ("template", "example.separator")]:
        path = tmp_path / role
        data = ("synthetic " + role).encode()
        path.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        service.manager.assets.import_public(
            path,
            expected_sha256=digest,
            module_id=owner,
            source_model_id=role,
            license="MIT",
            source_url="https://example.com/model",
            asset_format="binary",
        )
        resources.append(
            {
                "id": role,
                "module_id": owner,
                "source_model_id": role,
                "sha256": digest,
                "bytes": len(data),
                "license": "MIT",
                "source_url": "https://example.com/model",
                "format": "binary",
                "auto_download": False,
                "redistribution": "allowed",
            }
        )
    schema = settings(
        {
            "profile_id": parameter("string", "", format="profile_id"),
            "model_asset": parameter("string", "", format="asset_id"),
        }
    )
    action = ModuleAction(
        "initialize",
        "Initialize",
        {
            "type": "object",
            "properties": {
                key: {"type": "string", "format": "asset_id"}
                for key in ["speaker_asset", "template_asset", "undeclared_asset"]
            },
        },
        (),
        lambda *_: None,
    )
    for mid, setup, assets, actions in [
        (
            "example.separator",
            {
                "artifacts": ["baked_core"],
                "runtime_resources": [],
                "action_bindings": {
                    "initialize": {
                        key + "_asset": {"source": "resource", "id": key}
                        for key in ["speaker", "template"]
                    }
                },
            },
            resources,
            [action],
        ),
        (
            "example.speaker",
            {
                "settings_bindings": {"model_asset": {"source": "resource", "id": "speaker"}},
            },
            resources[:1],
            [],
        ),
    ]:
        service.registry.register(
            ModuleRegistration(
                Manifest(manifest(mid, [audio("audio")], [audio("audio")])),
                schema,
                lambda: None,
                setup=setup,
                resources=assets,
                actions=actions,
            )
        )
    return service, resources


def add_core(service, tmp_path, pid, owner="example.separator", value=0):
    inputs = [
        helper.make_tensor_value_info(n, TensorProto.FLOAT, [257, None])
        for n in ["mix_real", "mix_imag"]
    ]
    outputs = [
        helper.make_tensor_value_info(n, TensorProto.FLOAT, [257, None])
        for n in ["est_real", "est_imag"]
    ]
    nodes = [
        helper.make_node("Identity", [a.name], [b.name])
        for a, b in zip(inputs, outputs, strict=True)
    ]
    for i in range(12):
        inputs.append(helper.make_tensor_value_info(f"s{i}", TensorProto.FLOAT, [1, 32, 256]))
        outputs.append(helper.make_tensor_value_info(f"o{i}", TensorProto.FLOAT, [1, 32, 256]))
        nodes.append(helper.make_node("Identity", [f"s{i}"], [f"o{i}"]))
    core = helper.make_model(
        helper.make_graph(
            nodes,
            "fixture",
            inputs,
            outputs,
            [
                numpy_helper.from_array(np.full((1, 257, 376), value, np.float32), "enroll_mag"),
            ],
        )
    )
    path = tmp_path / f"core-{value}.onnx"
    onnx.save(core, path)
    return service.manager.profiles.add_artifact(pid, owner, "baked_core", path, {}, "fixture")


def test_runtime_assets_are_initialized_profile_and_module_scoped(tmp_path):
    service, _ = environment(tmp_path)
    try:
        one = service.manager.profiles.create("One")["profile_id"]
        two = service.manager.profiles.create("Two")["profile_id"]
        empty = service.manager.profiles.create("Empty")["profile_id"]
        first = add_core(service, tmp_path, one)
        second = add_core(service, tmp_path, two, value=1)
        add_core(service, tmp_path, one, "example.other", value=2)
        choices = service.setup.asset_options("example.separator", one)["fields"]["model_asset"]
        assert [c["sha256"] for c in choices] == [first["sha256"]]
        assert choices[0]["artifact_kind"] == "baked_core"
        assert choices[0]["profile_name"] == "One" and "path" not in choices[0]
        assert (
            service.setup.asset_options("example.separator", two)["fields"]["model_asset"][0][
                "sha256"
            ]
            == second["sha256"]
        )
        for pid in [None, empty]:
            assert (
                service.setup.asset_options("example.separator", pid)["fields"]["model_asset"] == []
            )
        # Normal refreshes reuse verification; a changed/missing private file is excluded.
        with patch.object(
            service.manager.profiles, "artifact", wraps=service.manager.profiles.artifact
        ) as read:
            service.setup.asset_options("example.separator", one)
            assert read.call_count == 0
            path = service.manager.profiles.artifact_path(first)
            path.write_bytes(b"corrupt")
            assert (
                service.setup.asset_options("example.separator", one)["fields"]["model_asset"] == []
            )
            assert read.call_count == 1
    finally:
        service.close()


def test_initialization_roles_and_public_runtime_resource_are_distinct(tmp_path):
    service, resources = environment(tmp_path)
    try:
        fields = service.setup.asset_options("example.separator", action="initialize")["fields"]
        assert [c["sha256"] for c in fields["speaker_asset"]] == [resources[0]["sha256"]]
        assert [c["sha256"] for c in fields["template_asset"]] == [resources[1]["sha256"]]
        assert fields["undeclared_asset"] == []
        speaker = service.setup.asset_options("example.speaker")["fields"]["model_asset"]
        assert [c["sha256"] for c in speaker] == [resources[0]["sha256"]]
        metadata = service.manager.assets.metadata_path(resources[0]["sha256"])
        record = json.loads(metadata.read_text())
        record["module_id"] = "example.unrelated"
        metadata.write_text(json.dumps(record))
        assert service.setup.asset_options("example.speaker")["fields"]["model_asset"] == []
    finally:
        service.close()


def test_asset_options_api_is_authenticated_and_does_not_return_paths_or_change_settings(tmp_path):
    service, _ = environment(tmp_path)
    pid = service.manager.profiles.create("Voice")["profile_id"]
    add_core(service, tmp_path, pid)
    before = service.workspace()
    with TestClient(
        create_app(service, token="fixture"),
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 50000),
    ) as client:
        url = f"/api/v1/modules/example.separator/asset-options?profile_id={pid}"
        assert client.get(url).status_code == 401
        headers = {"Authorization": "Bearer fixture"}
        response = client.get(url, headers=headers)
        assert response.status_code == 200
        assert response.json()["fields"]["model_asset"][0]["profile_id"] == pid
        assert str(service.root) not in response.text and '"path"' not in response.text
        assert client.get(url + "&action=unknown", headers=headers).status_code == 400
        assert client.get(url + "&version=9.0.0", headers=headers).status_code == 400
        assert service.workspace() == before and service.jobs.list() == []


def test_shared_resource_choices_are_module_scoped_and_visible_to_both_code_versions(tmp_path):
    service, resources = environment(tmp_path)
    try:
        mid = "example.separator"
        one = service.manager.profiles.create("One")["profile_id"]
        two = service.manager.profiles.create("Two")["profile_id"]
        first = add_core(service, tmp_path, one)
        second = add_core(service, tmp_path, two, value=1)
        add_core(service, tmp_path, one, "example.other", value=2)
        old = service.registry.get(mid)
        document = copy.deepcopy(old.manifest.document)
        document["module_version"] = "2.0.0"
        service.registry.register(
            ModuleRegistration(
                Manifest(document),
                old.settings_schema,
                old.factory,
                setup=old.setup,
                actions=old.actions,
                resources=old.resources,
            )
        )
        for version in ["1.0.0", "2.0.0"]:
            choices = service.setup.asset_options(mid, version=version, shared=True)["fields"][
                "model_asset"
            ]
            assert {p["sha256"] for p in choices} == {first["sha256"], second["sha256"]}
            assert not {r["sha256"] for r in resources} & {p["sha256"] for p in choices}
            assert {r["owner_id"] for r in service.setup.initialized_resources(mid, version)} == {
                one,
                two,
            }
        assert service.manager.profiles.artifact_path(first).is_relative_to(
            service.root / "modules" / mid / "resources"
        )
    finally:
        service.close()


def test_archive_catalog_excludes_auxiliary_foreign_artifacts_but_keeps_legacy_references(tmp_path):
    service, _ = environment(tmp_path)
    try:
        separator = "example.separator"
        speaker = "example.speaker"
        old = service.registry.get(speaker)
        setup = old.setup
        setup["artifacts"] = ["embedding"]
        document = copy.deepcopy(old.manifest.document)
        document["module_version"] = "2.0.0"
        service.registry.register(
            ModuleRegistration(
                Manifest(document),
                old.settings_schema,
                old.factory,
                setup=setup,
                resources=old.resources,
            )
        )
        # A separator-owned archive also contains an auxiliary voice embedding.
        owner = service.manager.profiles.create("Prepared voice", module_id=separator)["profile_id"]
        add_core(service, tmp_path, owner)
        vector = tmp_path / "embedding.npy"
        np.save(vector, np.array([1, 0], np.float32))
        service.manager.profiles.add_artifact(
            owner, speaker, "embedding", vector, {}, "fixture", producer_module_id=separator
        )
        assert len(service.setup.initialized_resources(separator)) == 1
        assert service.setup.initialized_resources(speaker) == []
        assert service.setup.asset_options(speaker, shared=True)["fields"]["model_asset"]
        # Legacy archives have no primary-module metadata. Table references
        # identify their owner without deleting auxiliary files or saved links.
        legacy = service.manager.profiles.create("Legacy")["profile_id"]
        add_core(service, tmp_path, legacy)
        service.manager.profiles.add_artifact(legacy, speaker, "embedding", vector, {}, "fixture")
        service.presets.create(separator, "Separator", {"profile_id": legacy})
        assert service.setup.initialized_resources(speaker) == []
        service.presets.create(speaker, "Intentionally shared", {"profile_id": legacy})
        assert [r["owner_id"] for r in service.setup.initialized_resources(speaker)] == [legacy]
        service.manager.profiles.rename_archive(legacy, speaker, "Voice embedding")
        assert service.setup.initialized_resources(speaker)[0]["name"] == "Voice embedding"
        assert (
            next(
                r for r in service.setup.initialized_resources(separator) if r["owner_id"] == legacy
            )["name"]
            == "Legacy"
        )
        assert service.manager.profiles.artifact(owner, "embedding", speaker).shape == (2,)
    finally:
        service.close()


def test_module_archive_api_creates_empty_archives_and_prevents_cross_module_rename(tmp_path):
    service, _ = environment(tmp_path)
    with TestClient(
        create_app(service, token="fixture"),
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 50000),
    ) as client:
        path = "/api/v1/modules/example.separator/model-archives"
        assert client.get(path).status_code == 401
        client.headers["Authorization"] = "Bearer fixture"
        created = client.post(path, json={"name": "Independent"}).json()
        owner = created["owner_id"]
        archives = client.get(path).json()["archives"]
        assert archives == [
            {"owner_id": owner, "name": "Independent", "artifacts": {}, "ready": False}
        ]
        assert service.presets.list("example.separator") == []
        assert client.patch(path + "/" + owner, json={"name": "Renamed"}).status_code == 200
        wrong = "/api/v1/modules/example.speaker/model-archives/" + owner
        assert client.patch(wrong, json={"name": "Wrong"}).status_code == 400
        add_core(service, tmp_path, owner)
        ready = client.get(path).json()["archives"][0]
        assert ready["ready"] and ready["name"] == "Renamed"
        assert str(tmp_path) not in str(ready)


def test_archive_delete_guards_references_and_preserves_shared_and_other_module_files(tmp_path):
    service, resources = environment(tmp_path)
    mid = "example.separator"
    owner = service.manager.profiles.create("Remove", module_id=mid)["profile_id"]
    shared_owner = service.manager.profiles.create("Keep", module_id=mid)["profile_id"]
    artifact = add_core(service, tmp_path, owner)
    shared = add_core(service, tmp_path, shared_owner)
    path = service.manager.profiles.artifact_path(artifact)
    assert path == service.manager.profiles.artifact_path(shared)
    vector = tmp_path / "voice.npy"
    np.save(vector, np.array([1, 0], np.float32))
    other = service.manager.profiles.add_artifact(
        owner, "example.speaker", "embedding", vector, {}, "fixture", producer_module_id=mid
    )
    other_path = service.manager.profiles.artifact_path(other)
    table = service.presets.create(mid, "Used by table", {"profile_id": owner})
    with TestClient(
        create_app(service, token="fixture"),
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 50000),
    ) as client:
        url = f"/api/v1/modules/{mid}/model-archives/{owner}"
        assert client.delete(url).status_code == 401
        client.headers["Authorization"] = "Bearer fixture"
        blocked = client.delete(url)
        assert blocked.status_code == 400 and "model_archive_in_use" in blocked.text
        refs = client.get(url + "/references").json()["references"]
        assert any(r.get("name") == "Used by table" for r in refs)
        assert path.exists()
        service.presets.update(
            mid, table["preset_id"], {"settings": {"profile_id": ""}}, table["revision"]
        )
        # Frozen graphs and the current runtime still protect files after a
        # parameter table is changed. Direct paths are protected as well.
        graph = {"nodes": [{"type": mid, "settings": {"model_path": str(path)}}]}
        with patch("obliviousmic.web.service.StateStore") as store:
            store.return_value.load_stable.return_value = {"graph": graph}
            assert client.delete(url).status_code == 400
        with patch.object(service.manager, "compiled", SimpleNamespace(definition=graph)):
            assert client.delete(url).status_code == 400
        with patch.object(service.jobs, "list", return_value=[{"state": "running"}]):
            assert client.delete(url).status_code == 400
        assert client.delete(url).status_code == 200
        assert path.exists() and other_path.exists()
        assert owner not in {r["owner_id"] for r in service.setup.model_archives(mid)}
        second_url = f"/api/v1/modules/{mid}/model-archives/{shared_owner}"
        assert client.delete(second_url).status_code == 200
        assert not path.exists() and other_path.exists()
        assert all(service.manager.assets.resolve(r["sha256"]) for r in resources)
        assert client.delete(url).status_code == 400
        assert client.get(f"/api/v1/modules/{mid}/model-archives").json()["archives"] == []

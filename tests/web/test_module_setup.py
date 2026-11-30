import hashlib
import io
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from obliviousmic.__main__ import builtin_registry
from obliviousmic.module_setup import ModuleSetup
from obliviousmic.profiles import ProfileStore
from obliviousmic.sdk import ModuleRegistration


class Job:
    def commit(self, operation):
        return operation()

    def checkpoint(self):
        pass

    def progress(self, *_):
        pass


def environment(tmp_path, *, corrupt=False):
    registry = builtin_registry()
    original = registry.get("org.obliviousmic.loudness")
    data = b"public synthetic model fixture"
    digest = hashlib.sha256(data).hexdigest()
    model = tmp_path / "fixture.onnx"
    model.write_bytes(data)
    published = {}

    def resolve(value):
        if value not in published:
            raise FileNotFoundError(value)
        return model

    def import_public(path, **metadata):
        assert path.read_bytes() == data
        published[metadata["expected_sha256"]] = metadata
        return metadata

    assets = SimpleNamespace(resolve=resolve, import_public=import_public)
    resource = {
        "id": "model",
        "module_id": "org.obliviousmic.loudness",
        "source_model_id": "synthetic",
        "sha256": digest,
        "bytes": len(data),
        "license": "Apache-2.0",
        "source_url": "https://example.com/model",
        "download_url": "https://example.com/model.onnx",
        "auto_download": True,
        "redistribution": "allowed",
    }
    setup = {
        "setup_version": 1,
        "profile_required": True,
        "artifacts": [],
        "runtime_resources": ["model"],
        "settings_bindings": {
            "profile_id": {"source": "profile"},
            "model_asset": {"source": "resource", "id": "model"},
        },
    }
    registration = ModuleRegistration(
        original.manifest,
        original.settings_schema,
        original.factory,
        setup=setup,
        resources=[resource],
    )
    registry._modules["org.obliviousmic.loudness"] = registration
    response = io.BytesIO(data if not corrupt else b"x" * len(data))
    response.geturl = lambda: "https://example.com/model.onnx"
    manager = ModuleSetup(
        tmp_path, registry, assets, ProfileStore(tmp_path), opener=lambda *_a, **_k: response
    )
    return manager, published, digest


def test_download_bind_and_explicit_overrides_survive_restart(tmp_path):
    manager, published, digest = environment(tmp_path)
    pid = manager.profiles.create("A")["profile_id"]
    assert manager.status("org.obliviousmic.loudness", pid)["state"] == "resources_required"
    manager.prepare("org.obliviousmic.loudness", Job())
    assert published[digest]["license"] == "Apache-2.0"
    registration = manager.registry.get("org.obliviousmic.loudness")
    assert manager.fill(registration, {}, pid) == {"profile_id": pid, "model_asset": digest}
    assert manager.fill(registration, {"profile_id": "explicit", "model_asset": "custom"}, pid) == {
        "profile_id": "explicit",
        "model_asset": "custom",
    }
    assert manager.status("org.obliviousmic.loudness", pid)["state"] == "ready"
    recovered = ModuleSetup(tmp_path, manager.registry, manager.assets, manager.profiles)
    assert recovered.resource(registration, "model") == digest
    assert not list((tmp_path / "state/resource-downloads").iterdir())


def test_hash_mismatch_never_publishes_and_cleans_download(tmp_path):
    manager, published, _ = environment(tmp_path, corrupt=True)
    with pytest.raises(ValueError, match="hash"):
        manager.prepare("org.obliviousmic.loudness", Job())
    assert not published and not manager.bindings()
    assert not list((tmp_path / "state/resource-downloads").iterdir())


def test_unresolved_resource_is_not_automatically_downloaded(tmp_path):
    manager, published, _ = environment(tmp_path)
    original = manager.registry.get("org.obliviousmic.loudness")
    item = {**original.resources[0], "auto_download": False, "redistribution": "unresolved"}
    manager.registry._modules["org.obliviousmic.loudness"] = ModuleRegistration(
        original.manifest,
        original.settings_schema,
        original.factory,
        setup=original.setup,
        resources=[item],
    )
    with patch.object(manager, "opener", side_effect=AssertionError("network forbidden")):
        manager.prepare("org.obliviousmic.loudness", Job())
    assert not published
    with pytest.raises(ValueError, match="verified"):
        ModuleRegistration(
            original.manifest,
            original.settings_schema,
            original.factory,
            resources=[{**item, "auto_download": True}],
        )


def test_readiness_avoids_rehashing_unchanged_assets_and_invalidates_on_file_change(tmp_path):
    import os

    manager, _, digest = environment(tmp_path)
    manager.prepare("org.obliviousmic.loudness", Job())
    registration = manager.registry.get("org.obliviousmic.loudness")
    with patch.object(manager.assets, "resolve", wraps=manager.assets.resolve) as resolve:
        manager.verified_assets.clear()
        assert manager.resource(registration, "model") == digest
        assert manager.resource(registration, "model") == digest
        assert resolve.call_count == 1
        path = tmp_path / "fixture.onnx"
        stat = path.stat()
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1000000))
        assert manager.resource(registration, "model") == digest
        assert resolve.call_count == 2


def test_host_owned_text_and_audio_endpoints_do_not_require_plugin_resources(tmp_path):
    from obliviousmic.web.service import WebService

    service = WebService(tmp_path)
    try:
        definition = {
            "graph_schema": 1,
            "graph_id": "roles",
            "revision": 1,
            "execution": "dag",
            "nodes": [
                {"id": "mic", "type": "core.capture"},
                {"id": "speaker", "type": "core.device_sink"},
                {"id": "text", "type": "core.text_source"},
                {"id": "caption", "type": "core.text_sink"},
            ],
            "edges": [
                {"from": "mic.audio", "to": "speaker.audio"},
                {"from": "text.text", "to": "caption.text"},
            ],
        }
        assert service.setup.graph(definition, None) == definition
    finally:
        service.close()


def test_large_model_declaration_remains_bounded_and_requires_disk_space(tmp_path):
    manager, published, _ = environment(tmp_path)
    old = manager.registry.get("org.obliviousmic.loudness")
    item = {**old.resources[0], "bytes": 484_000_000}
    manager.registry._modules[old.manifest.module_id] = ModuleRegistration(
        old.manifest, old.settings_schema, old.factory, resources=[item]
    )
    with patch("obliviousmic.module_setup.shutil.disk_usage", return_value=SimpleNamespace(free=1)):
        with pytest.raises(ValueError, match="insufficient disk"):
            manager.prepare(old.manifest.module_id, Job())
    assert not published
    with pytest.raises(ValueError):
        ModuleRegistration(
            old.manifest,
            old.settings_schema,
            old.factory,
            resources=[{**item, "bytes": 2 * 1024**3 + 1}],
        )


def conditional_environment(tmp_path):
    manager, _, _ = environment(tmp_path)
    original = manager.registry.get("org.obliviousmic.loudness")
    schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "provider": {
                "type": "string",
                "enum": ["local", "cloud"],
                "default": "local",
                "apply_policy": "reprepare",
            },
            "api_key": {
                "type": "string",
                "default": "",
                "secret": True,
                "apply_policy": "reprepare",
            },
            "reference_path": {
                "type": "string",
                "default": "",
                "private": True,
                "apply_policy": "reprepare",
            },
        },
    }
    setup = {
        "setup_version": 1,
        "initialize_when": {"provider": ["local"]},
        "requirements": [
            {
                "when": {"provider": ["local"], "reference_path": [""]},
                "profile_required": True,
                "artifacts": ["reference_audio"],
            },
            {"when": {"provider": ["cloud"]}, "settings_required": ["api_key"]},
        ],
    }
    registration = ModuleRegistration(original.manifest, schema, original.factory, setup=setup)
    manager.registry._modules[registration.manifest.module_id] = registration
    return manager, registration


def test_provider_specific_readiness_requires_local_reference_or_cloud_credentials(tmp_path):
    import numpy as np
    import soundfile as sf

    manager, registration = conditional_environment(tmp_path)
    mid = registration.manifest.module_id
    assert manager.status(mid)["state"] == "profile_required"
    status = manager.status(mid, settings={"provider": "cloud"})
    assert status["state"] == "configuration_required" and status["missing_settings"] == ["api_key"]
    assert not status["initialization_applicable"] and not status["profile_required"]
    assert (
        manager.status(mid, settings={"provider": "cloud", "api_key": "  "})["state"]
        == "configuration_required"
    )
    assert (
        manager.status(mid, settings={"provider": "cloud", "api_key": "fixture"})["state"]
        == "ready"
    )
    assert (
        manager.status(mid, settings={"reference_path": "explicit-local-path"})["state"] == "ready"
    )
    pid = manager.profiles.create("Local reference")["profile_id"]
    assert manager.status(mid, pid)["state"] == "initialization_required"
    path = tmp_path / "synthetic.wav"
    sf.write(path, np.zeros(160, dtype=np.float32), 16000)
    manager.profiles.add_artifact(pid, "example.other", "reference_audio", path, {}, "synthetic")
    assert manager.status(mid, pid)["state"] == "initialization_required"
    manager.profiles.add_artifact(pid, mid, "reference_audio", path, {}, "synthetic")
    assert manager.status(mid, pid)["state"] == "ready"
    assert not manager.status(mid, pid)["missing_artifacts"]


def test_setup_check_does_not_persist_or_return_unsaved_credentials(tmp_path):
    import json

    from fastapi.testclient import TestClient

    from obliviousmic.web.api import create_app
    from obliviousmic.web.service import WebService

    service = WebService(tmp_path)
    manager, registration = conditional_environment(tmp_path)
    mid = registration.manifest.module_id
    service.registry._modules[mid] = registration
    secret = "ephemeral-fixture-key"
    with TestClient(
        create_app(service), base_url="http://127.0.0.1", client=("127.0.0.1", 50000)
    ) as client:
        before = service.workspaces.load(None)
        response = client.post(
            f"/api/v1/modules/{mid}/setup/check",
            json={"settings": {"provider": "cloud", "api_key": secret}},
        )
        assert response.status_code == 200 and response.json()["state"] == "ready"
        assert secret not in response.text
        assert service.workspaces.load(None) == before
        assert all(secret not in p.read_text(encoding="utf-8") for p in tmp_path.rglob("*.json"))
        assert service.jobs.list() == []
        bad = client.post(
            f"/api/v1/modules/{mid}/setup/check", json={"settings": {"unknown": secret}}
        )
        assert bad.status_code == 400 and secret not in json.dumps(bad.json())


def test_setup_conditions_keep_json_booleans_distinct_from_numbers():
    from obliviousmic.module_setup import matches_conditions

    assert matches_conditions(
        {"provider": ["local"], "enabled": [True]}, {"provider": "local", "enabled": True}
    )
    assert not matches_conditions({"enabled": [True]}, {"enabled": 1})
    assert matches_conditions({"number": [1.0]}, {"number": 1})

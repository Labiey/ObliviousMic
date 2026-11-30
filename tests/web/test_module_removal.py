import hashlib
import json
import zipfile
from types import SimpleNamespace

import numpy as np
import pytest

from obliviousmic.storage import StateStore, atomic_json
from obliviousmic.web.service import WebService
from tests.graph.test_endpoints import graph
from tests.web.test_api import bundle, client, login

MODULE = "example.gain"


@pytest.fixture
def service(tmp_path):
    host = WebService(tmp_path / "data")
    host.plugins.install(bundle(tmp_path / "gain.zip"), trusted=True)
    yield host
    host.close()


def save(host, pid=None, *, apply=False):
    definition = graph(
        [("mic", "core.capture"), ("gain", MODULE), ("gain2", MODULE), ("out", "core.device_sink")],
        [("mic.audio", "gain.audio"), ("gain.audio", "gain2.audio"), ("gain2.audio", "out.audio")],
    )
    for node in definition["nodes"]:
        if node["type"] == MODULE:
            node["module_version"] = host.registry.get(MODULE).manifest.document["module_version"]
    current = host.workspaces.load(pid)
    host.workspaces.save(pid, {"graph": definition}, expected_revision=current["revision"])
    if apply:
        tx = host.manager.stage(definition, expected_revision=host.manager.revision)
        assert tx.state == "READY"
        host.manager.request_commit(tx.id, idle=True)
    return host.workspaces.load(pid)


def remove(host):
    return host.remove_module(MODULE, host.module_removal_preview(MODULE)["confirmation"])


def public_asset(host, tmp_path, value=b"fake public weight", *, legacy=False, module_id=MODULE):
    source = tmp_path / (hashlib.sha256(value).hexdigest() + ".bin")
    source.write_bytes(value)
    digest = hashlib.sha256(value).hexdigest()
    host.manager.assets.import_public(
        source,
        expected_sha256=digest,
        module_id=module_id,
        source_model_id="test-model",
        license="MIT",
        source_url="https://example.com/model",
        asset_format="binary",
    )
    if legacy:
        original = host.manager.assets.metadata_path(digest).parent
        destination = host.manager.assets.directory / digest
        destination.parent.mkdir(parents=True, exist_ok=True)
        original.rename(destination)
    return digest


def test_preview_is_read_only_and_delete_requires_current_confirmation(service):
    saved = save(service)
    snapshot = service.workspaces.path_for(None).read_bytes()
    preview = service.module_removal_preview(MODULE)
    assert preview == service.module_removal_preview(MODULE)
    assert service.workspaces.path_for(None).read_bytes() == snapshot
    assert preview["graphs"][0]["nodes"] == 2
    assert "settings" not in json.dumps(preview)
    with client(service) as c:
        assert c.get(f"/api/v1/modules/{MODULE}/removal-preview").status_code == 401
        login(c)
        assert c.delete(f"/api/v1/modules/{MODULE}").status_code == 400
        service.workspaces.save(
            None,
            {"routes": {**saved["routes"], "channels": 2}},
            expected_revision=saved["revision"],
        )
        result = c.request(
            "DELETE", f"/api/v1/modules/{MODULE}", json={"confirmation": preview["confirmation"]}
        )
        assert result.status_code == 400 and result.json()["error"] == "module_removal_changed"
        assert service.plugins.discover()


def test_complete_delete_cleans_all_graphs_and_data_and_invalidates_only_affected_main(
    service, tmp_path
):
    first = save(service, apply=True)
    other = service.workspaces.create("Inactive draft and main")
    save(service, other["profile_id"])
    StateStore(
        service.root, state_directory=service.workspaces.state_for(other["profile_id"])
    ).save_stable(service.manager.compiled)
    unaffected = service.workspaces.create("Unrelated")
    StateStore(
        service.root, state_directory=service.workspaces.state_for(unaffected["profile_id"])
    ).save_stable(
        SimpleNamespace(
            definition={"nodes": [], "graph_id": "unrelated", "revision": 1},
            report=lambda: {"modules": []},
        )
    )
    unaffected_preview = service.workspaces.path_for(unaffected["profile_id"]).read_bytes()
    unrelated_main = service.workspaces.state_for(unaffected["profile_id"]) / "main.json"
    unrelated_bytes = unrelated_main.read_bytes()
    owned = service.manager.profiles.create("Owned", module_id=MODULE)
    orphan = service.root / "modules" / MODULE / "resources/private/owned.bin"
    orphan.parent.mkdir(parents=True, exist_ok=True)
    orphan.write_bytes(b"private fixture")
    digest = public_asset(service, tmp_path)
    legacy = public_asset(service, tmp_path, b"legacy", legacy=True)
    atomic_json(
        service.setup.path, {MODULE: {"main": digest}, "example.other": {"role": "unrelated"}}
    )

    class Host:
        worker = None
        stopped = False

        def stop(self):
            self.stopped = True

    devices = Host()
    service.endpoint_devices = devices
    result = remove(service)
    assert devices.stopped and service.endpoint_devices is None
    assert not service.plugins.discover()
    assert not (service.plugins.folder / MODULE).exists()
    assert not (service.root / "modules" / MODULE).exists()
    assert not service.manager.profiles.directory_for(owned["profile_id"]).exists()
    assert not service.manager.assets.metadata_path(digest).exists()
    assert not service.manager.assets.metadata_path(legacy).exists()
    assert service.setup.bindings() == {"example.other": {"role": "unrelated"}}
    for pid in [None, other["profile_id"]]:
        config = service.workspaces.load(pid)
        assert [n["id"] for n in config["graph"]["nodes"]] == ["mic", "out"]
        assert not config["graph"]["edges"]  # No automatic bypass connection.
        assert not (service.workspaces.state_for(pid) / "main.json").exists()
        assert config["revision"] > (first["revision"] if pid is None else 0)
    assert unrelated_main.read_bytes() == unrelated_bytes
    assert service.workspaces.path_for(unaffected["profile_id"]).read_bytes() == unaffected_preview
    assert service.manager.compiled is None and not service.manager.store.load_stable()
    assert service.graph_status()["state"] == "not_applied"
    assert {g["name"] for g in result["graphs"]} == {"main", "Inactive draft and main"}
    assert not list((service.root / "state").glob(".module-removal-*"))
    # Reinstallation starts with a fresh default table and no old module data.
    service.plugins.install(bundle(tmp_path / "again.zip"), trusted=True)
    service.presets.ensure_default(MODULE)
    assert len(service.presets.list(MODULE)) == 1


def test_shared_public_model_relocated_outside_deleted_module(service, tmp_path):
    digest = public_asset(service, tmp_path)
    atomic_json(
        service.setup.path, {MODULE: {"weight": digest}, "example.consumer": {"weight": digest}}
    )
    remove(service)
    assert not (service.root / "modules" / MODULE).exists()
    assert service.manager.assets.resolve(digest).read_bytes() == b"fake public weight"
    assert service.manager.assets.metadata_path(digest).is_relative_to(
        service.manager.assets.directory
    )
    assert service.setup.bindings() == {"example.consumer": {"weight": digest}}


@pytest.mark.parametrize("shared", [False, True])
def test_exclusively_downloaded_dependency_is_deleted_but_shared_dependency_remains(
    service, tmp_path, shared
):
    digest = public_asset(service, tmp_path, module_id="example.modelbase")
    bindings = {MODULE: {"model": digest}}
    if shared:
        bindings["example.consumer"] = {"model": digest}
    atomic_json(service.setup.path, bindings)
    remove(service)
    if shared:
        assert service.manager.assets.resolve(digest).exists()
    else:
        assert not service.manager.assets.metadata_path(digest).exists()
        assert not (service.root / "modules/example.modelbase").exists()


def test_declaration_dependency_preserves_model_even_without_bound_resource(service, tmp_path):
    digest = public_asset(service, tmp_path)
    source = bundle(tmp_path / "consumer-base.zip")
    destination = tmp_path / "consumer.zip"
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(destination, "w") as out:
        for name in original.namelist():
            value = original.read(name)
            if name == "obliviousmic.module.json":
                document = json.loads(value)
                document["module_id"] = "example.consumer"
                value = json.dumps(document).encode()
            out.writestr(name, value)
        out.writestr(
            "resources.json",
            json.dumps(
                {
                    "resources_version": 1,
                    "assets": [
                        {
                            "id": "shared",
                            "module_id": MODULE,
                            "source_model_id": "test-model",
                            "license": "MIT",
                            "source_url": "https://example.com/model",
                            "redistribution": "allowed",
                            "auto_download": False,
                        }
                    ],
                }
            ),
        )
    service.plugins.install(destination, trusted=True)
    assert service.module_removal_preview(MODULE)["retained_shared_assets"] == 1
    remove(service)
    assert service.manager.assets.resolve(digest).is_file()
    assert service.registry.get("example.consumer")


def test_version_uninstall_preserves_data_and_rejects_last_version(service, tmp_path):
    service.plugins.install(bundle(tmp_path / "v2.zip", "2.0.0"), trusted=True)
    preset = service.presets.ensure_default(MODULE)
    digest = public_asset(service, tmp_path)
    service.plugins.uninstall(MODULE, "1.0.0")
    assert service.presets.get(MODULE, preset["preset_id"])
    assert service.manager.assets.resolve(digest).exists()
    with client(service) as c:
        login(c)
        response = c.delete(f"/api/v1/modules/{MODULE}/versions/2.0.0")
        assert response.status_code == 400
        assert response.json()["error"] == "module_last_version"
    assert (service.plugins.folder / MODULE / "2.0.0").exists()


def test_metadata_write_failure_rolls_back_graph_code_models_and_registry(
    service, tmp_path, monkeypatch
):
    save(service, apply=True)
    digest = public_asset(service, tmp_path)
    before = service.workspaces.path_for(None).read_bytes()
    main = service.manager.store.main_path.read_bytes()
    import obliviousmic.module_removal as removal

    write = removal.atomic_json
    failed = False

    def fail_once(path, value):
        nonlocal failed
        if path == service.plugins.index and not failed:
            failed = True
            raise OSError("fixture disk error")
        return write(path, value)

    monkeypatch.setattr(removal, "atomic_json", fail_once)
    with pytest.raises(OSError, match="fixture disk error"):
        remove(service)
    assert service.workspaces.path_for(None).read_bytes() == before
    assert service.manager.store.main_path.read_bytes() == main
    assert service.manager.assets.resolve(digest).exists()
    assert service.registry.get(MODULE)
    assert service.plugins.discover()
    assert service.manager.compiled
    assert not list((service.root / "state").glob(".module-removal-*"))


def test_removal_does_not_delete_external_files_or_unrelated_module_data(service, tmp_path):
    external = tmp_path / "original-audio.wav"
    external.write_bytes(b"not managed")
    other = service.root / "modules/example.other/keep.json"
    atomic_json(other, {"path": str(external)})
    before = other.read_bytes()
    remove(service)
    assert other.read_bytes() == before and external.read_bytes() == b"not managed"


def test_private_archives_delete_owned_files_but_preserve_artifacts_produced_by_other_modules(
    service, tmp_path
):
    profiles = service.manager.profiles
    vector = tmp_path / "embedding.npy"
    np.save(vector, np.array([1.0, 0.0], dtype=np.float32))
    owned = profiles.create("Own archive", module_id=MODULE)
    own = profiles.add_artifact(owned["profile_id"], MODULE, "embedding", vector, {}, "fixture")
    # A BSRNN-like archive can own an auxiliary CAM++-like embedding.
    shared = profiles.create("Other module archive", module_id="example.consumer")
    artifact = profiles.add_artifact(
        shared["profile_id"],
        MODULE,
        "embedding",
        vector,
        {},
        "fixture",
        producer_module_id="example.consumer",
    )
    assert profiles.artifact_path(artifact) == profiles.artifact_path(own)
    remove(service)
    assert not profiles.directory_for(owned["profile_id"]).exists()
    kept = profiles.get(shared["profile_id"])["modules"][MODULE]["embedding"]
    assert profiles.artifact_path(kept).is_relative_to(service.root / "modules/example.consumer")
    assert np.array_equal(
        profiles.artifact(shared["profile_id"], "embedding", MODULE),
        np.array([1.0, 0.0], dtype=np.float32),
    )
    assert not (service.root / "modules" / MODULE).exists()


def test_uninstall_saved_preview_version_is_blocked_even_without_applied_main(service, tmp_path):
    save(service)
    service.plugins.install(bundle(tmp_path / "v2.zip", "2.0.0"), trusted=True)
    with pytest.raises(ValueError, match="used"):
        service.plugins.uninstall(MODULE, "1.0.0")
    assert len(service.plugins.discover()) == 2


@pytest.mark.parametrize("after_commit", [False, True])
def test_restart_recovers_interrupted_delete_without_leaving_module_half_installed(
    service, tmp_path, monkeypatch, after_commit
):
    import obliviousmic.module_removal as removal
    from obliviousmic.module_removal import ModuleRemoval

    save(service)
    public_asset(service, tmp_path)
    original = service.workspaces.path_for(None).read_bytes()
    plan = ModuleRemoval(service, MODULE)
    with monkeypatch.context() as patch:
        if after_commit:
            patch.setattr(
                removal, "recover_module_removal", lambda *_: (_ for _ in ()).throw(SystemExit())
            )
        else:
            rename = removal.os.rename

            def interrupt(source, destination):
                rename(source, destination)
                raise SystemExit()

            patch.setattr(removal.os, "rename", interrupt)
        with pytest.raises(SystemExit):
            plan.execute()
    assert (service.root / "state/module-removal.pending.json").exists()
    service.close()
    restarted = WebService(service.root)
    try:
        assert not (service.root / "state/module-removal.pending.json").exists()
        assert not list((service.root / "state").glob(".module-removal-*"))
        if after_commit:
            assert not restarted.plugins.discover()
            assert not (service.root / "modules" / MODULE).exists()
            assert all(
                n["type"] != MODULE for n in restarted.workspaces.load(None)["graph"]["nodes"]
            )
        else:
            assert restarted.plugins.discover()
            assert restarted.workspaces.path_for(None).read_bytes() == original
    finally:
        restarted.close()

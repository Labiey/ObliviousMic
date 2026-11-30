import hashlib
import json
import zipfile

import pytest

from obliviousmic.module_setup import ModuleSetup
from obliviousmic.plugin_manager import PluginManager
from obliviousmic.profiles import AssetStore, ProfileStore
from obliviousmic.sdk import ModuleRegistry
from tests.web.test_api import bundle
from tests.web.test_module_setup import Job


def package(path, change=None, *, license_file=True, extra_model=False):
    bundle(path)
    data = b"synthetic public binary weights"
    resource = {
        "id": "weights",
        "module_id": "example.gain",
        "source_model_id": "synthetic-v1",
        "license": "MIT",
        "source_url": "https://example.com/model",
        "format": "binary",
        "redistribution": "allowed",
        "auto_download": False,
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "bundled_path": "models/model.bin",
        "license_file": "licenses/model/LICENSE",
        **(change or {}),
    }
    with zipfile.ZipFile(path, "a") as archive:
        archive.writestr(
            "resources.json", json.dumps({"resources_version": 1, "assets": [resource]})
        )
        archive.writestr("models/model.bin", data)
        if license_file:
            archive.writestr("licenses/model/LICENSE", "MIT license for synthetic test fixture")
        if extra_model:
            archive.writestr("models/untracked.bin", data)
    return resource


def test_bundled_weights_enter_shared_cache_and_restore_without_network(tmp_path):
    archive = tmp_path / "package.zip"
    resource = package(archive)
    registry = ModuleRegistry()
    manager = PluginManager(tmp_path / "data", registry)
    record = manager.install(archive, trusted=True)
    assert record["bundled_assets"] == [resource["sha256"]]
    assets = AssetStore(manager.root)
    assert assets.resolve(resource["sha256"]).read_bytes() == b"synthetic public binary weights"
    assert not (manager.folder / "example.gain/1.0.0/models/model.bin").exists()
    setup = ModuleSetup(
        manager.root,
        registry,
        assets,
        ProfileStore(manager.root),
        opener=lambda *_a, **_k: pytest.fail("bundled model must not download"),
    )
    assert setup.prepare("example.gain", Job())["resources"][0]["state"] == "ready"
    restored = PluginManager(manager.root, ModuleRegistry())
    assert restored.restore() == []
    restored.uninstall("example.gain")
    assert assets.resolve(resource["sha256"]).is_file()
    assert not (manager.folder / "example.gain/1.0.0").exists()
    assert not (manager.root / "backups/modules").exists()
    assert not list(manager.folder.glob(".uninstall-*"))


@pytest.mark.parametrize(
    "change,license_file,extra",
    [
        ({"sha256": "0" * 64}, True, False),
        ({"bytes": 1}, True, False),
        ({"redistribution": "unresolved"}, True, False),
        ({"license": "LicenseRef-Unresolved"}, True, False),
        ({"bundled_path": "models/../../outside.bin"}, True, False),
        ({}, False, False),
        ({}, True, True),
    ],
)
def test_invalid_model_payload_rejected_before_loading_code(
    tmp_path, monkeypatch, change, license_file, extra
):
    archive = tmp_path / "package.zip"
    package(archive, change, license_file=license_file, extra_model=extra)
    manager = PluginManager(tmp_path / "data", ModuleRegistry())
    monkeypatch.setattr(manager, "_load", lambda *_: pytest.fail("must verify before code import"))
    with pytest.raises((ValueError, FileNotFoundError)):
        manager.install(archive, trusted=True)
    assert not manager.discover()

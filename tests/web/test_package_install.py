import copy
import hashlib
import io
import json
import zipfile
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from obliviousmic.discovery.install import PackageInstaller
from obliviousmic.jobs import JobFailed
from obliviousmic.plugin_manager import PluginManager
from obliviousmic.sdk import ModuleRegistry
from obliviousmic.web.service import WebService
from tests.web.test_api import bundle, client, login, wait
from tests.web.test_themes import package


def environment(tmp_path, *, version="1.0.0"):
    path = bundle(tmp_path / (version + ".zip"), version)
    with zipfile.ZipFile(path) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    document = json.loads(files["obliviousmic.module.json"])
    document["repository"] = "https://github.com/Alice/gain"
    files["obliviousmic.module.json"] = json.dumps(document).encode()
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    data = path.read_bytes()
    document["distribution"] = {
        "repository_id": 7,
        "release_id": 8,
        "asset_id": 9,
        "release": "v" + version,
        "url": "https://github.com/Alice/gain/releases/download/v" + version + "/gain.zip",
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
    }
    selected = {
        "package_type": "module",
        "package_id": "example.gain",
        "version": version,
        "official": False,
        "declaration": document,
        "source": {
            "repository_id": 7,
            "repository": "Alice/gain",
            "owner": "Alice",
            "owner_id": 17,
            "commit": "a" * 40,
            "declaration_path": "obliviousmic.module.json",
            "release_id": 8,
            "asset_id": 9,
        },
    }

    class Source:
        def repository(self, name):
            return {"id": 7, "full_name": "Alice/gain"}

        def candidate(self, *_a, **_k):
            return copy.deepcopy(selected)

    source = Source()
    search = SimpleNamespace(
        selection=lambda _: copy.deepcopy(selected), client_factory=lambda: source
    )
    manager = PluginManager(tmp_path / "data", ModuleRegistry(), in_use=lambda *_: True)

    def opener(request, **_):
        assert "Authorization" not in request.headers
        response = io.BytesIO(data)
        response.geturl = lambda: request.full_url
        return response

    installer = PackageInstaller(
        manager.root,
        search,
        manager,
        None,
        SimpleNamespace(installation=lambda *_: nullcontext(None)),
        opener=opener,
    )
    job = SimpleNamespace(checkpoint=lambda: None, commit=lambda fn: fn())
    return installer, manager, selected, source, job, path


def test_search_install_rechecks_source_and_restores_with_verified_provenance(tmp_path):
    installer, manager, selected, source, job, path = environment(tmp_path)
    with pytest.raises(ValueError, match="approval"):
        installer.install("selection", job)
    record = installer.install("selection", job, trusted=True)
    assert record["source"] == selected["source"]
    assert record["bundle_sha256"] == selected["declaration"]["distribution"]["sha256"]
    restored = PluginManager(manager.root, ModuleRegistry())
    assert restored.restore() == []
    assert restored.discover()[0]["source"]["owner"] == "Alice"
    assert not list((manager.root / "state/package-downloads").iterdir())


def test_verified_module_dependencies_are_checked_before_downloading(tmp_path):
    installer, _, selected, _, job, _ = environment(tmp_path)
    selected["declaration"]["dependencies"] = ["obmic-test-uninstalled>=1"]
    installer.opener = lambda *_a, **_k: pytest.fail("download attempted before preflight")
    with pytest.raises(JobFailed, match="module_dependencies_missing") as failed:
        installer.install("selection", job, trusted=True)
    assert failed.value.result["missing_dependencies"] == ["obmic-test-uninstalled>=1"]
    assert failed.value.result["repository_url"] == "https://github.com/Alice/gain"


def test_unavailable_module_remains_in_installed_inventory(tmp_path, monkeypatch):
    root = tmp_path / "data"
    manager = PluginManager(root, ModuleRegistry())
    manager.install(bundle(tmp_path / "gain.zip"), trusted=True)

    def unavailable(*_):
        raise ModuleNotFoundError("test module could not load")

    monkeypatch.setattr(PluginManager, "_load", unavailable)
    service = WebService(root)
    try:
        modules = service.catalog()
        assert all(row["manifest"]["module_id"] != "example.gain" for row in modules)
        (record,) = service.module_packages(modules)
        assert record["environment_readiness"]["reasons"] == ["unavailable"]
        assert record["unavailable_module"]["manifest"]["module_id"] == "example.gain"
        assert record["unavailable_module"]["unavailable"] is True
    finally:
        service.close()


@pytest.mark.parametrize("failure", ["hash", "runtime", "source", "stale", "dual"])
def test_bad_or_changed_packages_are_rejected_before_code_import(tmp_path, monkeypatch, failure):
    installer, manager, selected, source, job, path = environment(tmp_path)
    monkeypatch.setattr(manager, "_load", lambda *_: pytest.fail("invalid selection imported code"))
    if failure == "hash":
        selected["declaration"]["distribution"]["sha256"] = "0" * 64
    elif failure == "runtime":
        selected["declaration"]["runtime"]["entrypoint"] = "other:Module"
    elif failure == "source":
        source.repository = lambda _: {"id": 99, "full_name": "Alice/gain"}
    elif failure == "stale":
        changed = copy.deepcopy(selected)
        changed["declaration"]["module_version"] = "9.0.0"
        source.candidate = lambda *_a, **_k: changed
    else:
        with zipfile.ZipFile(path, "a") as archive:
            archive.writestr("obliviousmic.theme.json", "{}")
        data = path.read_bytes()
        selected["declaration"]["distribution"].update(
            bytes=len(data), sha256=hashlib.sha256(data).hexdigest()
        )

        def opener(request, **_):
            response = io.BytesIO(data)
            response.geturl = lambda: request.full_url
            return response

        installer.opener = opener
    with pytest.raises(ValueError):
        installer.install("selection", job, trusted=True)
    assert manager.discover() == []


@pytest.mark.parametrize("failed_phase", ["prepare", "index"])
def test_failed_upgrade_keeps_previous_version_available(tmp_path, monkeypatch, failed_phase):
    installer, manager, selected, _, job, _ = environment(tmp_path, version="2.0.0")
    mid = selected["package_id"]
    manager.install(bundle(tmp_path / "old.zip"), trusted=True, source=selected["source"])
    previous = manager.registry.get(mid)
    installed = manager.discover()
    saved = manager.index.read_bytes()

    def prepare(registration):
        assert registration.manifest.document["module_version"] == "2.0.0"
        assert manager.registry.get(mid) is previous
        with pytest.raises(ValueError, match="not registered"):
            manager.registry.get(mid, "2.0.0")
        if failed_phase == "prepare":
            raise OSError("fixture installation failure")

    def cannot_write(*_):
        raise OSError("fixture installation failure")

    installer.setup.installation = lambda *_: nullcontext(prepare)
    if failed_phase == "index":
        monkeypatch.setattr("obliviousmic.plugin_manager.atomic_json", cannot_write)
    with pytest.raises(OSError, match="fixture installation failure"):
        installer.install("selection", job, trusted=True)
    assert manager.discover() == installed and manager.index.read_bytes() == saved
    assert manager.registry.get(mid) is previous
    assert not (manager.folder / mid / "2.0.0").exists()
    with pytest.raises(ValueError, match="not registered"):
        manager.registry.get(mid, "2.0.0")


def test_unknown_installed_origin_is_not_taken_over_by_a_search_result(tmp_path):
    installer, manager, selected, source, job, path = environment(tmp_path)
    manager.install(path, trusted=True)  # Manual ZIP, publisher identity not verified.
    before = copy.deepcopy(manager.discover())
    with pytest.raises(ValueError, match="source_conflict"):
        installer.install("selection", job, trusted=True)
    assert manager.discover() == before


def test_generic_manual_zip_route_selects_theme_installer_and_rolls_back_bad_themes(tmp_path):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        uploaded = c.post(
            "/api/v1/uploads",
            data={"kind": "bundle"},
            files={"file": ("theme.zip", package().getvalue(), "application/zip")},
        ).json()
        response = c.post("/api/v1/packages/install", json={"file_id": uploaded["file_id"]})
        assert response.status_code == 200
        result = wait(service, response.json())
        assert result["state"] == "completed"
        assert any(t["id"] == "test-theme" for t in service.themes.records())
        assert all(p["module_id"] != "test-theme" for p in service.plugins.discover())
        before = service.themes.records()
        bad = package("@import url(https://example.org/evil.css);")
        uploaded = c.post(
            "/api/v1/uploads",
            data={"kind": "bundle"},
            files={"file": ("bad.zip", bad.getvalue(), "application/zip")},
        ).json()
        response = c.post("/api/v1/packages/install", json={"file_id": uploaded["file_id"]})
        assert wait(service, response.json())["state"] == "failed"
        assert service.themes.records() == before

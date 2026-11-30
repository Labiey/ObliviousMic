import copy
import hashlib
import io
import json
import zipfile
from types import SimpleNamespace

import pytest

from obliviousmic.discovery.install import PackageInstaller
from obliviousmic.storage import atomic_json
from obliviousmic.web.service import WebService
from obliviousmic.web.themes import ThemeManager
from tests.web.test_api import client, login, wait
from tests.web.test_theme_settings import configurable

SOURCE = {
    "repository_id": 7,
    "repository": "Alice/studio",
    "owner_id": 17,
    "owner": "Alice",
    "commit": "a" * 40,
    "declaration_path": "obliviousmic.theme.json",
    "release_id": 8,
    "asset_id": 9,
}


@pytest.mark.parametrize("active", [True, False])
def test_theme_update_replaces_old_version_preserves_settings_and_active_choice(tmp_path, active):
    manager = ThemeManager(tmp_path)
    manager.install(configurable(), source=SOURCE)
    manager.save_settings("studio", "1.0.0", {"logo_width": 73, "show_decoration": False}, 0)
    if active:
        manager.select("studio", "1.0.0")
    selected = manager.selected()
    installed = manager.install(configurable("1.1.0"), source=SOURCE)
    assert installed["publisher"] == "Alice"
    assert [r["version"] for r in manager.list()["themes"] if r["id"] == "studio"] == ["1.1.0"]
    assert not (manager.root / "studio/1.0.0").exists()
    assert manager.selected() == ({"id": "studio", "version": "1.1.0"} if active else selected)
    restored = ThemeManager(tmp_path)
    settings = restored.configuration("studio", "1.1.0")
    assert settings["revision"] == 1
    assert settings["values"]["logo_width"] == 73
    assert settings["values"]["show_decoration"] is False
    assert restored.selected() == manager.selected()
    assert not manager.replacement.exists()


def test_manual_theme_update_uses_same_replacement_flow(tmp_path):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        for version in ("1.0.0", "1.1.0"):
            assert (
                c.post(
                    "/api/v1/themes",
                    files={"file": ("studio.zip", configurable(version).getvalue())},
                ).status_code
                == 200
            )
            if version == "1.0.0":
                c.put("/api/v1/themes/selected", json={"id": "studio", "version": version})
        result = c.get("/api/v1/themes").json()
        assert result["selected"] == {"id": "studio", "version": "1.1.0"}
        assert [r["version"] for r in result["themes"] if r["id"] == "studio"] == ["1.1.0"]


@pytest.mark.parametrize("failure", ["invalid_package", "index", "pointer", "settings"])
def test_failed_update_keeps_previous_package_selection_and_settings(
    tmp_path, monkeypatch, failure
):
    manager = ThemeManager(tmp_path)
    manager.install(configurable(), source=SOURCE)
    manager.select("studio", "1.0.0")
    manager.save_settings("studio", "1.0.0", {"logo_width": 73}, 0)
    before, selected = manager.records(), manager.selected()
    stylesheet = manager.stylesheet("studio", "1.0.0")
    writer, failed = atomic_json, False

    def write(path, data):
        nonlocal failed
        if not failed and path == (manager.index if failure == "index" else manager.pointer):
            failed = True
            raise OSError("disk write failed")
        return writer(path, data)

    with monkeypatch.context() as patch:
        if failure in {"index", "pointer"}:
            patch.setattr("obliviousmic.web.themes.atomic_json", write)
        if failure == "settings":
            original = manager.stylesheet

            def bad_settings(theme_id, version):
                if version == "1.1.0":
                    raise ValueError("invalid resolved settings")
                return original(theme_id, version)

            patch.setattr(manager, "stylesheet", bad_settings)
        with pytest.raises((ValueError, OSError)):
            manager.install(
                configurable("1.1.0", bad={"default": 200})
                if failure == "invalid_package"
                else configurable("1.1.0"),
                source=SOURCE,
            )
    assert manager.records() == before
    assert manager.selected() == selected
    assert manager.stylesheet("studio", "1.0.0") == stylesheet
    assert not (manager.root / "studio/1.1.0").exists()
    assert not manager.replacement.exists()


def test_rollback_disk_failure_is_recovered_before_framework_restart(tmp_path, monkeypatch):
    manager = ThemeManager(tmp_path)
    manager.install(configurable(), source=SOURCE)
    manager.select("studio", "1.0.0")
    before = manager.records()

    def fail_pointer(path, data):
        if path == manager.pointer:
            raise OSError("pointer unavailable")
        return atomic_json(path, data)

    with monkeypatch.context() as patch:
        patch.setattr("obliviousmic.web.themes.atomic_json", fail_pointer)
        with pytest.raises(OSError):
            manager.install(configurable("1.1.0"), source=SOURCE)
    assert manager.replacement.exists()
    restored = ThemeManager(tmp_path)
    assert restored.records() == before
    assert restored.selected() == {"id": "studio", "version": "1.0.0"}
    assert not (restored.root / "studio/1.1.0").exists()
    assert not restored.replacement.exists()


def test_interruption_between_index_and_selection_recovers_old_theme_on_startup(
    tmp_path, monkeypatch
):
    manager = ThemeManager(tmp_path)
    manager.install(configurable(), source=SOURCE)
    manager.select("studio", "1.0.0")
    before = manager.records()

    def interrupted(path, data):
        if path == manager.pointer:
            raise KeyboardInterrupt("simulated process interruption")
        return atomic_json(path, data)

    with monkeypatch.context() as patch:
        patch.setattr("obliviousmic.web.themes.atomic_json", interrupted)
        with pytest.raises(KeyboardInterrupt):
            manager.install(configurable("1.1.0"), source=SOURCE)
    assert manager.replacement.exists()
    restored = ThemeManager(tmp_path)
    assert restored.records() == before
    assert restored.selected() == {"id": "studio", "version": "1.0.0"}
    assert not (restored.root / "studio/1.1.0").exists()


@pytest.mark.parametrize("source", [None, {**SOURCE, "repository_id": 99}])
def test_another_source_cannot_replace_a_verified_theme(tmp_path, source):
    manager = ThemeManager(tmp_path)
    manager.install(configurable(), source=SOURCE)
    before = manager.records()
    with pytest.raises(ValueError, match="package_source_conflict"):
        manager.install(configurable("1.1.0"), source=source)
    assert manager.records() == before


def test_repeat_update_is_idempotent_but_changed_bytes_and_downgrades_are_rejected(tmp_path):
    manager = ThemeManager(tmp_path)
    archive = configurable("1.1.0")
    manager.install(archive, source=SOURCE)
    before = manager.records()
    archive.seek(0)
    manager.install(archive, source=SOURCE)
    assert manager.records() == before
    with pytest.raises(ValueError, match="newer theme"):
        manager.install(configurable(), source=SOURCE)
    with pytest.raises(FileExistsError):
        manager.install(configurable("1.1.0", bad={"default": 60}), source=SOURCE)
    assert manager.records() == before


def test_discovery_update_job_replaces_active_theme_and_reports_new_version(tmp_path):
    service = WebService(tmp_path)
    service.themes.install(configurable(), source=SOURCE)
    service.themes.select("studio", "1.0.0")
    data = configurable("1.1.0").getvalue()
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        document = json.loads(archive.read("obliviousmic.theme.json"))
    document["distribution"] = {
        "repository_id": 7,
        "release_id": 8,
        "asset_id": 9,
        "release": "v1.1.0",
        "url": "https://github.com/Alice/studio/releases/download/v1.1.0/studio.zip",
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
    }
    selected = {
        "package_type": "theme",
        "package_id": "studio",
        "version": "1.1.0",
        "official": False,
        "declaration": document,
        "source": SOURCE,
    }
    remote = SimpleNamespace(
        repository=lambda _: {"id": 7}, candidate=lambda *a, **k: copy.deepcopy(selected)
    )
    service.package_search = SimpleNamespace(
        selection=lambda _: copy.deepcopy(selected), client_factory=lambda: remote
    )

    def download(*a, **k):
        response = io.BytesIO(data)
        response.geturl = lambda: document["distribution"]["url"]
        return response

    service.package_installer = PackageInstaller(
        service.root,
        service.package_search,
        service.plugins,
        service.themes,
        service.setup,
        opener=download,
    )
    with client(service) as c:
        login(c)
        result = wait(
            service, c.post("/api/v1/packages/install", json={"selection_id": "new"}).json()
        )
        assert result["state"] == "completed"
        assert result["result"]["version"] == "1.1.0"
        catalog = c.get("/api/v1/themes").json()
        assert catalog["selected"] == {"id": "studio", "version": "1.1.0"}
        assert [r["version"] for r in catalog["themes"] if r["id"] == "studio"] == ["1.1.0"]

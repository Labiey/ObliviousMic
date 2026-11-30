import hashlib

import numpy as np
import pytest

from obliviousmic.plugins.declaration import parameter, settings
from obliviousmic.sdk import Manifest, ModuleRegistration
from obliviousmic.web.service import WebService
from tests.helpers import declaration
from tests.web.test_api import client, login
from tests.web.test_module_installation_guidance import annotated_bundle


@pytest.fixture
def service(tmp_path):
    value = WebService(tmp_path / "data")
    yield value
    value.close()


def register(service, *, version="1.0.0", setup=None, properties=None, resources=()):
    doc = declaration("example.environment")
    doc.update(module_version=version, installation={"direct": False})
    registration = ModuleRegistration(
        Manifest(doc),
        settings(properties or {}),
        lambda: pytest.fail("Readiness must not instantiate a model or contact a provider"),
        setup=setup or {},
        resources=resources,
    )
    service.registry.register(registration)
    return doc["module_id"]


def test_api_credentials_are_not_environment_requirements_but_runtime_check_keeps_them(service):
    mid = register(
        service,
        setup={
            "setup_version": 1,
            "runtime_resources": [],
            "requirements": [{"when": {}, "settings_required": ["api_key"]}],
        },
        properties={"api_key": parameter("string", "", secret=True)},
    )
    assert service.setup.status(mid)["state"] == "configuration_required"
    assert service.module_environment(mid)["ready"]
    assert service.setup.status(mid)["state"] == "configuration_required"


def test_any_ready_named_preset_wins_over_unused_uninitialized_archives(service, tmp_path):
    mid = register(
        service,
        setup={
            "setup_version": 1,
            "profile_required": True,
            "artifacts": ["embedding"],
            "runtime_resources": [],
        },
        properties={"profile_id": parameter("string", "", format="profile_id")},
    )
    service.presets.new_table(mid, "Unused")
    usable = service.presets.new_table(mid, "Ready")
    assert not service.module_environment(mid)["ready"]
    source = tmp_path / "embedding.npy"
    np.save(source, np.array([0.6, 0.8], np.float32))
    artifact = service.setup.profiles.add_artifact(
        usable["settings"]["profile_id"], mid, "embedding", source, {}, "fixture"
    )
    assert service.module_environment(mid)["ready"]
    # The badge can be ready while the first/default table is uninitialized.
    with client(service) as c:
        login(c)
        item = next(
            m
            for m in c.get("/api/v1/modules").json()["modules"]
            if m["manifest"]["module_id"] == mid
        )
        assert item["readiness"]["state"] == "initialization_required"
        assert item["installation_hint"]["local"]["ready"]
    model = service.setup.profiles.artifact_path(artifact)
    model.unlink()
    assert not service.module_environment(mid)["ready"]
    assert service.module_environment(mid)["reasons"] == ["initialization"]


def test_public_model_presence_and_corruption_are_checked_without_inference(service, tmp_path):
    blob = b"small synthetic model-data fixture"
    digest = hashlib.sha256(blob).hexdigest()
    mid = "example.environment"
    resource = {
        "id": "weights",
        "module_id": mid,
        "source_model_id": "fixture",
        "sha256": digest,
        "bytes": len(blob),
        "format": "binary",
        "license": "MIT",
        "source_url": "https://example.com/model",
        "auto_download": False,
        "redistribution": "allowed",
    }
    register(
        service,
        setup={
            "setup_version": 1,
            "runtime_resources": ["weights"],
            "requirements": [{"when": {}, "settings_required": ["api_key"]}],
        },
        properties={"api_key": parameter("string", "", secret=True)},
        resources=[resource],
    )
    assert service.module_environment(mid)["reasons"] == ["resources"]
    source = tmp_path / "weights.bin"
    source.write_bytes(blob)
    service.manager.assets.import_public(
        source,
        expected_sha256=digest,
        module_id=mid,
        source_model_id="fixture",
        license="MIT",
        source_url="https://example.com/model",
        asset_format="binary",
    )
    assert service.module_environment(mid)["ready"]
    stored = service.manager.assets.resolve(digest)
    stored.write_bytes(b"corrupt")
    assert service.module_environment(mid)["reasons"] == ["resources"]


def test_dependency_state_is_for_the_exact_version_and_exported_for_catalog_cards(
    service, tmp_path, monkeypatch
):
    for version in ("1.0.0", "2.0.0"):
        service.plugins.install(
            annotated_bundle(tmp_path / (version + ".zip"), module_version=version), trusted=True
        )
    check = service.plugins.dependencies
    monkeypatch.setattr(
        service.plugins,
        "dependencies",
        lambda manifest: (
            ["fixture>=2"]
            if manifest.document["module_id"] == "example.gain"
            and manifest.document["module_version"] == "2.0.0"
            else check(manifest)
        ),
    )
    with client(service) as c:
        login(c)
        packages = c.get("/api/v1/modules").json()["installed_packages"]
        states = {p["version"]: p["environment_readiness"] for p in packages}
        assert states["1.0.0"]["ready"]
        assert not states["2.0.0"]["ready"]
        assert states["2.0.0"]["missing_dependencies"] == ["fixture>=2"]


def test_unloaded_version_is_reported_without_importing_it(service):
    assert service.module_environment("example.unavailable", "1.0.0")["reasons"] == ["unavailable"]

import json
import zipfile
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest

from obliviousmic import __version__
from obliviousmic.module_installation import (
    OFFICIAL_MODULE_REPOSITORY,
    installation_hint,
    official_installation,
)
from obliviousmic.package_declaration import compatibility, validate_declaration
from obliviousmic.sdk import AudioFormat, AudioPacket, PortBundle
from obliviousmic.web.service import WebService
from tests.helpers import declaration
from tests.web.test_api import bundle, client, login
from tests.web.test_catalog import environment
from tests.web.test_package_search import Live, entry
from tests.web.test_package_search import search as make_search


def annotated_bundle(path, **changes):
    original = bundle(path)
    with zipfile.ZipFile(original) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    document = json.loads(files["obliviousmic.module.json"])
    document.update(changes)
    files["obliviousmic.module.json"] = json.dumps(document).encode()
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return path


@pytest.mark.parametrize("direct", [True, False, None])
def test_author_declaration_is_optional_and_not_a_dependency_probe(direct):
    doc = declaration()
    if direct is not None:
        doc["installation"] = {"direct": direct}
    doc["dependencies"] = ["nonexistent-obmic-fixture>=99"]
    assert validate_declaration(doc, "module") == doc
    hint = installation_hint(doc)
    assert hint["direct"] is direct
    assert hint["framework_supported"]
    doc["framework"] = {"min": "99.0", "max_exclusive": "100.0"}
    assert not installation_hint(doc)["framework_supported"]
    assert not compatibility(doc)
    assert compatibility(doc, check_framework=False)


@pytest.mark.parametrize(
    "installation", [{"direct": "true"}, {}, {"direct": True, "command": "pip install x"}]
)
def test_installation_declaration_accepts_only_a_boolean_not_install_commands(installation):
    with pytest.raises(ValueError, match="installation"):
        validate_declaration({**declaration(), "installation": installation}, "module")


def test_future_framework_module_can_install_load_process_and_restore(tmp_path):
    root = tmp_path / "data"
    service = WebService(root)
    try:
        path = annotated_bundle(
            tmp_path / "module.zip",
            framework={"min": "99.0", "max_exclusive": "100.0"},
            installation={"direct": True},
            repository="https://github.com/Alice/gain",
        )
        service.plugins.install(path, trusted=True)
        registration = service.registry.get("example.gain")
        module = registration.factory()
        fmt = AudioFormat(16000, 1)
        packet = AudioPacket(np.full((160, 1), 0.1, dtype=np.float32), fmt, Fraction(0))
        # The plugin remains callable; this advisory does not alter its lifecycle.
        module.prepare(None, {"gain": 1})
        assert module.process(PortBundle({"audio": (packet,)})).ports["audio"][0] is packet
        with client(service) as c:
            login(c)
            card = next(
                m
                for m in c.get("/api/v1/modules").json()["modules"]
                if m["manifest"]["module_id"] == "example.gain"
            )
            hint = card["installation_hint"]
            assert hint["direct"] and not hint["framework_supported"]
            assert hint["repository_url"] == "https://github.com/Alice/gain"
    finally:
        service.close()
    restored = WebService(root)
    try:
        assert restored.registry.get("example.gain").manifest.document["framework"]["min"] == "99.0"
    finally:
        restored.close()


@pytest.mark.parametrize(
    "changes,error",
    [
        ({"dependencies": ["nonexistent-obmic-fixture>=99"]}, "module_dependencies_missing"),
        ({"api": {"min": "2.0", "max_exclusive": "3.0"}}, "module does not support API"),
        ({"architectures": ["arm64"]}, "incompatible"),
    ],
)
def test_original_dependency_api_and_architecture_gates_remain(tmp_path, changes, error):
    service = WebService(tmp_path / "data")
    try:
        path = annotated_bundle(tmp_path / "module.zip", installation={"direct": True}, **changes)
        with pytest.raises(ValueError, match=error):
            service.plugins.install(path, trusted=True)
        assert not service.plugins.discover()
    finally:
        service.close()


def test_search_cards_keep_framework_warning_separate_from_installability(tmp_path):
    candidate = entry(1)
    candidate["declaration"].update(
        framework={"min": "99.0", "max_exclusive": "100.0"}, installation={"direct": True}
    )
    live = Live([candidate])
    search = make_search(tmp_path, live=live)
    result = search.start("Gain", "module", 10)
    card = result["entries"][0]
    assert card["compatible"]
    assert card["installation_hint"]["direct"]
    assert not card["installation_hint"]["framework_supported"]
    assert card["installation_hint"]["repository_url"] == candidate["declaration"]["repository"]


def test_official_guidance_is_digest_bound_and_does_not_change_zip_declarations():
    catalog = json.loads(Path("src/obliviousmic/official-catalog.json").read_text("utf-8"))
    for item in catalog["modules"]:
        expected = {"direct": item["name"] in {"tts", "asr_api"}}
        assert official_installation(item) == expected
        old_remote = {k: v for k, v in item.items() if k != "installation"}
        assert official_installation(old_remote) == expected
        assert official_installation({**old_remote, "sha256": "0" * 64}) is None
        hint = installation_hint(
            item["declaration"], official=True, installation=official_installation(item)
        )
        assert hint["repository_url"] == OFFICIAL_MODULE_REPOSITORY
    assert (
        installation_hint({**declaration(), "repository": "javascript:alert(1)"})["repository_url"]
        is None
    )


def test_catalog_minimum_framework_version_is_also_advisory(tmp_path):
    host, job, item, calls = environment(tmp_path)
    item["minimum_framework_version"] = "99.0"
    assert host.read()["modules"][0]["compatible"]
    assert host.install(item["module_id"], job)["installed"]


def test_builtin_declarations_and_theme_version_gates_are_unchanged(tmp_path):
    service = WebService(tmp_path)
    try:
        hints = {m["manifest"]["module_id"]: m["installation_hint"] for m in service.catalog()}
        for key in ("core.delay", "core.gate", "core.merge"):
            assert hints[key]["direct"] and hints[key]["framework_supported"]
            assert hints[key]["repository_url"] == OFFICIAL_MODULE_REPOSITORY
        assert hints["core.volume"]["direct"] is False
        assert hints["org.obliviousmic.loudness"]["direct"] is False
        theme = {
            "package_type": "theme",
            "framework": {"min": "99", "max_exclusive": "100"},
            "platforms": ["any"],
            "architectures": ["any"],
        }
        assert not compatibility(theme, version=__version__)
    finally:
        service.close()

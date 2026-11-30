import copy
import json

import pytest
from jsonschema import Draft202012Validator

from obliviousmic.package_declaration import (
    DECLARATIONS,
    compatibility,
    declaration_schema,
    package_kind,
    read_declaration,
    validate_declaration,
    verify_external_declaration,
)
from tests.helpers import declaration


def document(kind="module"):
    value = (
        declaration()
        if kind == "module"
        else {
            "theme_api": 1,
            "id": "example-theme",
            "version": "1.0.0",
            "style": "style.css",
            "mode": "light",
        }
    )
    value.pop("manifest_version", None)
    return {
        **value,
        "schema_version": 1,
        "package_type": kind,
        "name": None,
        "author": None,
        "repository": None,
        "license": "MIT",
        "framework": {"min": "0.3.0rc1", "max_exclusive": "1.0.0"},
        "platforms": ["any"],
        "architectures": ["any"],
    }


@pytest.mark.parametrize("kind", ["module", "theme"])
def test_package_schemas_are_self_contained_and_keep_optional_metadata_empty(kind, tmp_path):
    Draft202012Validator.check_schema(declaration_schema(kind))
    value = document(kind)
    assert validate_declaration(value, kind) == value
    (tmp_path / DECLARATIONS[kind]).write_text(json.dumps(value), "utf-8")
    assert read_declaration(tmp_path, kind) == value
    assert compatibility(value)
    assert validate_declaration({**value, "name": "声明", "display_names": {"en": "Name"}}, kind)
    with pytest.raises(ValueError, match="type does not match"):
        read_declaration(tmp_path, "theme" if kind == "module" else "module")


@pytest.mark.parametrize(
    "names",
    [
        [],
        ["manifest.json"],
        ["theme.json"],
        list(DECLARATIONS.values()),
        [DECLARATIONS["module"], DECLARATIONS["module"]],
        ["modules/obliviousmic.module.json"],
        ["ObliviousMic.module.json"],
        [DECLARATIONS["module"], "manifest.json"],
    ],
)
def test_missing_ambiguous_legacy_or_nonexact_entries_are_rejected(names):
    with pytest.raises(ValueError):
        package_kind(names)


def test_distribution_is_external_only_and_identity_compares_all_runtime_information():
    internal = document()
    external = {
        **internal,
        "distribution": {
            "repository_id": 123,
            "release_id": 456,
            "asset_id": 789,
            "release": "v1.0.0",
            "url": "https://github.com/example/repo/releases/download/v1.0.0/module.zip",
            "bytes": 100,
            "sha256": "a" * 64,
        },
    }
    verify_external_declaration(external, internal, "module")
    with pytest.raises(ValueError, match="in-package"):
        validate_declaration(external, "module")
    for key, value in [
        ("module_id", "test.other"),
        ("module_version", "2.0.0"),
        ("runtime", {"kind": "native", "entrypoint": "evil.dll"}),
    ]:
        changed = {**internal, key: value}
        with pytest.raises(ValueError, match="do not match"):
            verify_external_declaration(external, changed, "module")
    with pytest.raises(ValueError, match="required"):
        verify_external_declaration(internal, internal, "module")
    bad = copy.deepcopy(external)
    bad["distribution"]["url"] = "https://example.org/package.zip"
    with pytest.raises(ValueError):
        validate_declaration(bad, "module", external=True)


def test_framework_os_arch_constraints_are_explicit_and_never_metadata_trust():
    value = document()
    value.update(platforms=["windows"], architectures=["x86_64"])
    assert compatibility(value, system="Windows", machine="AMD64")
    assert not compatibility(value, system="Linux", machine="AMD64")
    assert not compatibility(value, system="Windows", machine="arm64")
    assert not compatibility(value, version="1.0.0", system="Windows", machine="AMD64")
    value["publisher"] = "ObliviousMic"
    with pytest.raises(ValueError):
        validate_declaration(value, "module")
    value.pop("publisher")
    value["framework"]["min"] = "not-a-version"
    with pytest.raises(ValueError, match="version range"):
        validate_declaration(value, "module")


def test_unsupported_module_api_and_oversized_downloads_are_not_offered_as_compatible():
    value = document()
    value["api"] = {"min": "2.0", "max_exclusive": "3.0"}
    assert not compatibility(value)
    value["api"] = {"min": "1.0", "max_exclusive": "2.0"}
    value["distribution"] = {"bytes": 1024 * 1024 * 1024 + 1}
    assert not compatibility(value)
    theme = document("theme")
    theme["distribution"] = {"bytes": 8 * 1024 * 1024 + 1}
    assert not compatibility(theme)

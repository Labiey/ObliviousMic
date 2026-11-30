"""Verify licensed model payloads before importing or executing package code."""

import json

from .profiles import AssetStore
from .sdk.manifest import schema, validate
from .storage import contained, digest_file

MAX_BUNDLE_BYTES = 1024 * 1024 * 1024


def verified_resources(folder, declaration_name="resources.json"):
    declaration = contained(folder, declaration_name)
    if not declaration.exists():
        return []
    document = json.loads(declaration.read_text("utf-8"))
    if document.get("resources_version") != 1:
        raise ValueError("unsupported package resources version")
    resources = document["assets"]
    validate(resources, schema("module-resources-v1.json"), "package resources")
    paths, roles, bundled = set(), set(), []
    for item in resources:
        if item["id"] in roles:
            raise ValueError("duplicate module resource role")
        roles.add(item["id"])
        if "bundled_path" not in item:
            continue
        if (
            item["redistribution"] != "allowed"
            or item["license"] not in {"Apache-2.0", "MIT"}
            or not {"sha256", "bytes", "license_file"} <= item.keys()
        ):
            raise ValueError("bundled resource requires verified redistribution and license")
        relative = item["bundled_path"]
        if relative in paths:
            raise ValueError("duplicate bundled resource path")
        paths.add(relative)
        source = contained(folder, relative)
        license_file = contained(folder, item["license_file"])
        if not license_file.is_file() or not license_file.read_text("utf-8").strip():
            raise ValueError("bundled resource license text is missing")
        if source.stat().st_size != item["bytes"] or digest_file(source) != item["sha256"]:
            raise ValueError("bundled resource size/hash mismatch")
        bundled.append(item)
    return bundled


def import_resources(root, folder, resources):
    assets = AssetStore(root)
    for item in resources:
        source = contained(folder, item["bundled_path"])
        assets.import_public(
            source,
            expected_sha256=item["sha256"],
            module_id=item["module_id"],
            source_model_id=item["source_model_id"],
            license=item["license"],
            source_url=item["source_url"],
            asset_format=item.get("format", "onnx"),
        )
        # The shared SHA-256 cache owns the model after import; module versions
        # retain license/provenance declarations without keeping another copy.
        source.unlink()

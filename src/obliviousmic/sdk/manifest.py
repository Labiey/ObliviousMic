"""Validated module declarations and a registry of explicitly trusted factories."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from importlib.resources import files
from threading import RLock
from typing import Any

from jsonschema import Draft202012Validator

from ..package_declaration import validate_declaration
from .contracts import AudioFormat, ModuleV1

API_VERSION = (1, 0)


def schema(name: str) -> dict:
    return json.loads(files("obliviousmic").joinpath("schemas", name).read_text("utf-8"))


def validate(document: Mapping, definition: Mapping, label: str) -> None:
    errors = sorted(
        Draft202012Validator(definition).iter_errors(document), key=lambda e: str(e.path)
    )
    if errors:
        error = errors[0]
        path = ".".join(map(str, error.absolute_path)) or "<root>"
        raise ValueError(f"{label}.{path}: {error.message}")


def accepts(constraint: list[int] | dict, value: int) -> bool:
    if isinstance(constraint, list):
        return value in constraint
    return constraint["min"] <= value <= constraint["max"]


def choose(constraint: list[int] | dict, preferred: int) -> int:
    if accepts(constraint, preferred):
        return preferred
    if isinstance(constraint, list):
        return min(constraint, key=lambda candidate: (abs(candidate - preferred), candidate))
    return min(max(preferred, constraint["min"]), constraint["max"])


class Manifest:
    def __init__(self, document: Mapping[str, Any]) -> None:
        data = copy.deepcopy(dict(document))
        validate_declaration(data, "module")
        minimum = tuple(map(int, data["api"]["min"].split(".")))
        maximum = tuple(map(int, data["api"]["max_exclusive"].split(".")))
        if not minimum <= API_VERSION < maximum:
            raise ValueError("manifest.api: module does not support API 1.0")
        for direction, ports in data["ports"].items():
            ids = [port["id"] for port in ports]
            if len(set(ids)) != len(ids):
                raise ValueError(f"manifest.ports.{direction}: duplicate port id")
            for port in ports:
                if port["kind"] == "audio":
                    for key in ("sample_rates", "channels"):
                        bound = port[key]
                        if isinstance(bound, dict) and bound["min"] > bound["max"]:
                            raise ValueError(f"manifest.{port['id']}.{key}: reversed range")
        proc = data["processing"]
        if (
            not proc["minimum_block_frames"]
            <= proc["preferred_block_frames"]
            <= proc["maximum_block_frames"]
        ):
            raise ValueError("manifest.processing: inconsistent block sizes")
        if proc.get("exact_block_frames") and not (
            proc["minimum_block_frames"]
            <= proc["exact_block_frames"]
            <= proc["maximum_block_frames"]
        ):
            raise ValueError("manifest.processing: exact block size outside bounds")
        self._data = data

    @property
    def document(self) -> dict:
        return copy.deepcopy(self._data)

    @property
    def module_id(self) -> str:
        return self._data["module_id"]

    @property
    def processing(self) -> dict:
        return copy.deepcopy(self._data["processing"])

    def ports(self, direction: str) -> dict[str, dict]:
        return {port["id"]: copy.deepcopy(port) for port in self._data["ports"][direction]}

    def check_format(self, direction: str, port_id: str, fmt: AudioFormat) -> None:
        port = self.ports(direction).get(port_id)
        if port is None or port["kind"] != "audio":
            raise ValueError(f"{direction}.{port_id}: unknown audio port")
        if (
            not accepts(port["sample_rates"], fmt.sample_rate)
            or not accepts(port["channels"], fmt.channels)
            or port["sample_format"] != fmt.sample_format
        ):
            raise ValueError(f"{direction}.{port_id}: unsupported format {fmt}")


@dataclass(frozen=True, init=False)
class ModuleRegistration:
    manifest: Manifest
    _settings_schema_json: str
    factory: Callable[[], ModuleV1]
    settings_validator: Callable | None
    actions: tuple
    _setup_json: str
    _resources_json: str

    def __init__(
        self,
        manifest,
        settings_schema,
        factory,
        settings_validator=None,
        *,
        actions=(),
        setup=None,
        resources=(),
    ):
        detached = copy.deepcopy(dict(settings_schema))
        validate(setup or {}, schema("module-setup-v1.json"), "module setup")
        validate(list(resources), schema("module-resources-v1.json"), "module resources")
        roles = [item["id"] for item in resources]
        if len(roles) != len(set(roles)):
            raise ValueError("duplicate module resource role")
        for item in resources:
            if item["auto_download"] and (
                item["redistribution"] != "allowed"
                or not {"sha256", "bytes", "download_url"} <= item.keys()
            ):
                raise ValueError("automatic resource requires verified distribution metadata")
        Draft202012Validator.check_schema(detached)
        validate(detached, schema("settings-v1.json"), "settings_schema")
        object.__setattr__(self, "manifest", manifest)
        object.__setattr__(self, "factory", factory)
        object.__setattr__(self, "settings_validator", settings_validator)
        for action in actions:
            Draft202012Validator.check_schema(action.settings_schema)
        if len({a.name for a in actions}) != len(actions):
            raise ValueError("duplicate module action")
        setup = setup or {}
        properties = detached.get("properties", {})
        conditions = (
            [setup.get("initialize_when", {})]
            + [rule["when"] for rule in setup.get("requirements", [])]
            + [p.get("visible_when", {}) for p in properties.values()]
        )
        referenced = {key for condition in conditions for key in condition} | {
            key
            for rule in setup.get("requirements", [])
            for key in rule.get("settings_required", [])
        }
        if not referenced <= properties.keys():
            raise ValueError("module setup or visibility references unknown settings")
        if setup.get("initialization_fields"):
            action = next((a for a in actions if a.name == setup.get("initialize_action")), None)
            if (
                action is None
                or not set(setup["initialization_fields"])
                <= action.settings_schema.get("properties", {}).keys()
            ):
                raise ValueError("module initialization references unknown action fields")
        object.__setattr__(self, "actions", tuple(actions))
        object.__setattr__(self, "_setup_json", json.dumps(setup or {}, allow_nan=False))
        object.__setattr__(self, "_resources_json", json.dumps(resources, allow_nan=False))
        object.__setattr__(self, "_settings_schema_json", json.dumps(detached, allow_nan=False))

    @property
    def settings_schema(self) -> dict:
        return json.loads(self._settings_schema_json)

    @property
    def graph_settings_schema(self) -> dict:
        definition = self.settings_schema
        for prop in definition["properties"].values():
            # Presentation controls do not affect the identity of a running plan.
            prop.pop("workbench_control", None)
        return definition

    @property
    def setup(self) -> dict:
        return json.loads(self._setup_json)

    @property
    def resources(self) -> list:
        return json.loads(self._resources_json)

    def settings(self, supplied: Mapping[str, Any]) -> dict:
        result = {
            key: copy.deepcopy(prop["default"])
            for key, prop in self.settings_schema.get("properties", {}).items()
            if "default" in prop
        }
        result.update(copy.deepcopy(dict(supplied)))
        validate(result, self.settings_schema, "settings")
        if self.settings_validator is not None:
            self.settings_validator(result)
        return result


class ModuleRegistry:
    def __init__(self) -> None:
        self._modules: dict[str, ModuleRegistration] = {}
        self._versions = {}
        self._lock = RLock()

    def register(
        self,
        module: ModuleRegistration,
        *,
        activate=True,
        persist: Callable[[], None] | None = None,
    ) -> None:
        """Publish a registration after its optional index write succeeds."""
        key = module.manifest.module_id
        version = module.manifest.document["module_version"]
        with self._lock:
            if (key, version) in self._versions:
                raise ValueError(f"duplicate module registration: {key}")
            if persist is not None:
                persist()
            self._versions[(key, version)] = module
            if activate:
                self._modules[key] = module

    def get(self, module_id: str, version=None) -> ModuleRegistration:
        with self._lock:
            try:
                return self._versions[(module_id, version)] if version else self._modules[module_id]
            except KeyError as exc:
                raise ValueError(
                    f"module/version is not registered: {module_id} {version or ''}"
                ) from exc

    def activate(self, module_id, version):
        with self._lock:
            self._modules[module_id] = self.get(module_id, version)

    def remove(self, module_id, version):
        with self._lock:
            self._versions.pop((module_id, version))
            active = self._modules.get(module_id)
            if active and active.manifest.document["module_version"] == version:
                remaining = [v for key, v in self._versions if key == module_id]
                if remaining:
                    self.activate(
                        module_id, max(remaining, key=lambda v: tuple(map(int, v.split("."))))
                    )
                else:
                    del self._modules[module_id]

    def describe(self) -> list[dict]:
        with self._lock:
            return [self._modules[key].manifest.document for key in sorted(self._modules)]

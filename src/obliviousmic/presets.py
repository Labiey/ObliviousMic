"""Module-local named parameter tables; private values stay out of public responses."""

import copy
import json
import uuid
from threading import RLock

from .profiles import ProfileStore, display_name, profile_id
from .sdk.errors import PublicModuleError
from .sdk.manifest import validate
from .storage import atomic_json, contained, identifier, utc_now
from .workspaces import ConfigurationConflict


class PresetStore:
    def __init__(self, root, registry):
        self.root, self.registry = root, registry
        self.directory = contained(root, "modules")
        self.profiles = ProfileStore(root)
        self.lock = RLock()

    def _path(self, module_id, preset_id):
        return contained(
            self.directory, identifier(module_id), "presets", profile_id(preset_id) + ".json"
        )

    def _read(self, module_id, preset_id):
        try:
            record = json.loads(self._path(module_id, preset_id).read_text("utf-8"))
        except FileNotFoundError:
            raise KeyError("preset") from None
        if (
            not isinstance(record, dict)
            or record.get("preset_schema") != 1
            or record.get("table_schema") != 2
            or record.get("module_id") != module_id
            or record.get("preset_id") != preset_id
            or type(record.get("revision")) is not int
            or record["revision"] < 1
            or not isinstance(record.get("settings"), dict)
            or not isinstance(record.get("private_settings"), dict)
        ):
            raise ValueError("invalid parameter preset")
        return record

    def records(self, module_id=None):
        if not self.directory.exists():
            return []
        pattern = (
            f"{identifier(module_id)}/presets/*.json"
            if module_id is not None
            else "*/presets/*.json"
        )
        return [
            self._read(p.parent.parent.name, p.stem) for p in sorted(self.directory.glob(pattern))
        ]

    @staticmethod
    def summary(record):
        return {
            k: record[k]
            for k in (
                "preset_id",
                "module_id",
                "module_version",
                "name",
                "revision",
                "created_at",
                "updated_at",
            )
        }

    def _safe_values(self, module_id, supplied, version=None):
        registration = self.registry.get(module_id, version)
        schema = registration.settings_schema
        properties = schema.get("properties", {})
        secrets = [k for k, p in properties.items() if p.get("secret")]
        public_schema = copy.deepcopy(schema)
        public_schema["properties"] = {k: p for k, p in properties.items() if k not in secrets}
        if "required" in public_schema:
            public_schema["required"] = [k for k in public_schema["required"] if k not in secrets]
        if not isinstance(supplied, dict):
            raise ValueError("invalid preset settings")
        values = {
            k: copy.deepcopy(p["default"])
            for k, p in properties.items()
            if "default" in p and k not in secrets
        }
        values.update({k: copy.deepcopy(v) for k, v in supplied.items() if k not in secrets})
        try:
            validate(values, public_schema, "preset")
            for key in secrets:
                if key in supplied:
                    validate(supplied[key], properties[key], "preset")
            if registration.settings_validator is not None:
                registration.settings_validator(
                    {
                        **{
                            key: copy.deepcopy(prop["default"])
                            for key, prop in properties.items()
                            if "default" in prop
                        },
                        **values,
                        **{k: supplied[k] for k in secrets if k in supplied},
                    }
                )
        except ValueError:
            raise ValueError("preset_settings_incompatible") from None
        if (
            values.get("profile_id")
            and properties.get("profile_id", {}).get("format") == "profile_id"
        ):
            try:
                self.profiles.get(values["profile_id"])
            except (OSError, KeyError, ValueError):
                raise ValueError("preset_voice_unavailable") from None
        return values, secrets, registration.manifest.document["module_version"]

    def get(self, module_id, preset_id, version=None, *, private=False):
        record = self._read(module_id, preset_id)
        values, secrets, target_version = self._safe_values(module_id, record["settings"], version)
        return {
            **self.summary(record),
            # Values include defaults from the requested module version. Editors
            # must save against that same schema, not the table's historical one.
            # Reading alone leaves the stored version and revision unchanged.
            "module_version": target_version,
            "table_schema": record["table_schema"],
            "settings": {**values, **(record["private_settings"] if private else {})},
            "secret_fields": secrets,
            "compatible": True,
        }

    def resolve_settings(self, module_id, preset_id, version=None, records=None):
        record = (records or {}).get(preset_id) or self._read(module_id, preset_id)
        if record["module_id"] != module_id:
            raise ValueError("preset_settings_incompatible")
        values, _, _ = self._safe_values(module_id, record["settings"], version)
        return {**values, **record["private_settings"]}

    def new_table(self, module_id, name, version=None):
        """New tables always start from the module declaration, never another table."""
        return self.create(module_id, name, {}, version, default_profile=True)

    def upgrade_table(self, module_id, preset_id, revision, version, supplied=None):
        """Explicitly fork for a node upgrade, without changing old graph bindings."""
        with self.lock:
            source = self._read(module_id, preset_id)
            self._expect(source, revision)
            if not isinstance(version, str) or not version:
                raise ValueError("invalid target module version")
            if supplied is not None and not isinstance(supplied, dict):
                raise ValueError("invalid preset settings")
            registration = self.registry.get(module_id, version)
            properties = registration.settings_schema.get("properties", {})
            candidates = {
                **source["settings"],
                **source["private_settings"],
                **(supplied or {}),
            }
            for key, value in source["private_settings"].items():
                if properties.get(key, {}).get("secret") and candidates.get(key) == "":
                    candidates[key] = value
            try:
                registration.settings(candidates)
                values, secrets, target = self._safe_values(module_id, candidates, version)
            except ValueError:
                raise ValueError("preset_upgrade_incompatible") from None
            suffix = f" · v{target}"
            name_base = source["name"][: max(1, 120 - len(suffix))] + suffix
            name = name_base
            names = {r["name"].casefold() for r in self.records() if r["module_id"] == module_id}
            index = 2
            while name.casefold() in names:
                name = f"{name_base} ({index})"
                index += 1
            now = utc_now()
            result = {
                "preset_schema": 1,
                "table_schema": 2,
                "preset_id": str(uuid.uuid4()),
                "module_id": module_id,
                "module_version": target,
                "name": display_name(name),
                "revision": 1,
                "settings": values,
                "private_settings": {k: candidates[k] for k in secrets if k in candidates},
                "created_at": now,
                "updated_at": now,
            }
            atomic_json(self._path(module_id, result["preset_id"]), result)
            return self.get(module_id, result["preset_id"], target, private=True)

    def ensure_default(self, module_id, version=None):
        with self.lock:
            choices = [p for p in self.list(module_id, version) if p.get("compatible")]
            if not choices:
                name = "默认参数"
                index = 2
                existing = {r["name"] for r in self.records() if r["module_id"] == module_id}
                while name in existing:
                    name = f"默认参数 {index}"
                    index += 1
                return self.new_table(module_id, name, version)
            selected = min(choices, key=lambda p: (p["created_at"], p["preset_id"]))
            return self.get(module_id, selected["preset_id"], version, private=True)

    def resolve_graph(self, graph, records=None, *, strict=True):
        result = copy.deepcopy(graph)
        for node in result["nodes"]:
            if node.get("preset_id"):
                try:
                    node["settings"] = self.resolve_settings(
                        node["type"],
                        node["preset_id"],
                        node.get("module_version"),
                        records,
                    )
                except KeyError:
                    if strict:
                        raise PublicModuleError("preset_link_unavailable") from None
                except ValueError:
                    if strict:
                        raise PublicModuleError("preset_link_incompatible") from None
        return result

    def list(self, module_id=None, version=None):
        result = []
        for record in self.records(module_id):
            public = self.summary(record)
            if module_id is not None:
                try:
                    public = self.get(module_id, record["preset_id"], version)
                except ValueError:
                    public["compatible"] = False
            result.append(public)
        return sorted(result, key=lambda p: (p["module_id"], p["name"].casefold(), p["preset_id"]))

    def _name_available(self, module_id, name, exclude=None):
        if any(
            r["module_id"] == module_id
            and r["name"].casefold() == name.casefold()
            and r["preset_id"] != exclude
            for r in self.records()
        ):
            raise ValueError("preset_name_exists")

    def create(self, module_id, name, settings, version=None, *, default_profile=False):
        with self.lock:
            name = display_name(name)
            self._name_available(module_id, name)
            values, secrets, version = self._safe_values(module_id, settings, version)
            if default_profile and not values.get("profile_id"):
                properties = self.registry.get(module_id, version).settings_schema["properties"]
                if properties.get("profile_id", {}).get("format") == "profile_id":
                    values["profile_id"] = self.profiles.create(name, module_id=module_id)[
                        "profile_id"
                    ]
            now = utc_now()
            record = {
                "preset_schema": 1,
                "table_schema": 2,
                "preset_id": str(uuid.uuid4()),
                "module_id": module_id,
                "module_version": version,
                "name": name,
                "revision": 1,
                "settings": values,
                "private_settings": {key: settings[key] for key in secrets if key in settings},
                "created_at": now,
                "updated_at": now,
            }
            atomic_json(self._path(module_id, record["preset_id"]), record)
            return self.get(module_id, record["preset_id"], version)

    @staticmethod
    def _expect(record, revision):
        if type(revision) is not int or revision != record["revision"]:
            raise ConfigurationConflict("preset_revision_conflict")

    def prepare_update(self, module_id, preset_id, change, revision, version=None):
        record = self._read(module_id, preset_id)
        self._expect(record, revision)
        if not change or set(change) - {"name", "settings"}:
            raise ValueError("invalid preset change")
        result = copy.deepcopy(record)
        if "name" in change:
            result["name"] = display_name(change["name"])
            self._name_available(module_id, result["name"], preset_id)
        if "settings" in change:
            supplied = change["settings"]
            values, secrets, source_version = self._safe_values(module_id, supplied, version)
            result.update(settings=values, module_version=source_version)
            result["private_settings"].update(
                {key: copy.deepcopy(supplied[key]) for key in secrets if key in supplied}
            )
        result.update(revision=record["revision"] + 1, updated_at=utc_now())
        return result

    def update(self, module_id, preset_id, change, revision, version=None):
        with self.lock:
            result = self.prepare_update(module_id, preset_id, change, revision, version)
            atomic_json(self._path(module_id, preset_id), result)
            return self.summary(result)

    def delete(self, module_id, preset_id, revision):
        with self.lock:
            record = self._read(module_id, preset_id)
            self._expect(record, revision)
            if len([r for r in self.records() if r["module_id"] == module_id]) <= 1:
                raise ValueError("preset_last_table")
            self._path(module_id, preset_id).unlink()
            return {"removed": preset_id}

"""Shared preset references in drafts; applied graphs remain immutable snapshots."""

import copy
import json

from .storage import atomic_json, contained


class ParameterLinks:
    def __init__(self, root, presets, workspaces):
        self.root, self.presets, self.workspaces = root, presets, workspaces
        self.journal = contained(root, "state", "parameter-save.pending.json")
        self.recover()

    def recover(self):
        if self.journal.exists():
            for item in json.loads(self.journal.read_text("utf-8")):
                atomic_json(contained(self.root, item["path"]), item["after"])
            self.journal.unlink()

    def _write(self, changes):
        entries = [
            {
                "path": str(path.relative_to(self.root)),
                "before": json.loads(path.read_text("utf-8")),
                "after": after,
            }
            for path, after in changes
        ]
        # A process crash finishes the already validated save on next startup.
        # An ordinary write failure rolls the whole operation back.
        atomic_json(self.journal, entries)
        try:
            for item in entries:
                atomic_json(contained(self.root, item["path"]), item["after"])
        except Exception:
            for item in entries:
                atomic_json(contained(self.root, item["path"]), item["before"])
            self.journal.unlink()
            raise
        self.journal.unlink()

    def resolve(self, configuration, records=None, *, strict=True):
        result = copy.deepcopy(configuration)
        result["graph"] = self.presets.resolve_graph(result["graph"], records, strict=strict)
        return result

    @staticmethod
    def bindings(configuration):
        for node in configuration["graph"]["nodes"]:
            if node.get("preset_id"):
                yield node["type"], node["preset_id"], node.get("module_version")

    def linked_records(self, configuration):
        records = {}
        for module_id, preset_id, version in self.bindings(configuration):
            try:
                records[preset_id] = self.presets.get(module_id, preset_id, version)
            except (KeyError, ValueError):
                records[preset_id] = {
                    "module_id": module_id,
                    "preset_id": preset_id,
                    "compatible": False,
                }
        return list(records.values())

    def configurations(self):
        ids = [w["profile_id"] for w in self.workspaces.list()]
        return [(pid, self.workspaces.load(pid)) for pid in dict.fromkeys(ids)]

    def save(self, pid, change, revision, updates=()):
        with self.presets.lock, self.workspaces.lock:
            self.recover()
            # Check the workspace and every preset revision before writing anything.
            configuration = self.workspaces.prepare(pid, change, expected_revision=revision)
            records = {}
            for update in updates:
                preset_id = update["preset_id"]
                if preset_id in records:
                    raise ValueError("duplicate preset update")
                records[preset_id] = self.presets.prepare_update(
                    update["module_id"],
                    preset_id,
                    {"settings": update["settings"]},
                    update["expected_revision"],
                    update.get("version"),
                )
            # Drafts may contain an older module version or an unfinished link.
            # Validate edited tables against their own schema here; the selected
            # graph is resolved strictly when it is validated/applied.
            configuration = self.resolve(configuration, records, strict=False)
            self.workspaces._validate(configuration, pid)
            if not records:
                return self.workspaces.save(
                    pid,
                    {key: configuration[key] for key in change if key in configuration},
                    expected_revision=revision,
                )
            self._write(
                [
                    *[
                        (self.presets._path(r["module_id"], r["preset_id"]), r)
                        for r in records.values()
                    ],
                    (
                        self.workspaces.path_for(pid),
                        self.workspaces.disk_record(configuration),
                    ),
                ]
            )
            return configuration

    def update(self, module_id, preset_id, change, revision, version=None):
        with self.presets.lock, self.workspaces.lock:
            self.recover()
            record = self.presets.prepare_update(module_id, preset_id, change, revision, version)
            atomic_json(self.presets._path(module_id, preset_id), record)
            return self.presets.summary(record)

    def delete(self, module_id, preset_id, revision):
        with self.presets.lock, self.workspaces.lock:
            self.recover()
            if any(
                mid == module_id and linked == preset_id
                for _, configuration in self.configurations()
                for mid, linked, _ in self.bindings(configuration)
            ):
                raise ValueError("preset_in_use")
            return self.presets.delete(module_id, preset_id, revision)

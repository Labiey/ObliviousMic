"""Named processing graphs: topology, parameter-table references and device routes."""

import copy
import json
import shutil
import uuid
from threading import RLock

from .device_identity import validate_bindings
from .graph.endpoints import ENDPOINT_TYPES
from .presets import PresetStore
from .profiles import ProfileStore, display_name
from .storage import atomic_json, contained, utc_now
from .workspaces import DEFAULT_GRAPH, DEFAULT_ROUTES, GraphConfiguration


class GraphStore(GraphConfiguration):
    """Persist graph-owned configuration separately from module parameter tables."""

    def __init__(self, root, registry):
        self.root, self.registry, self.profiles = root, registry, ProfileStore(root)
        self.lock = RLock()
        self.directory = contained(root, "graphs")
        self.index = contained(self.directory, "index.json")
        self.pointer = contained(root, "state", "active_graph.json")
        self.preferences_path = contained(root, "state", "preferences.json")
        if not self.index.exists():
            initial = {
                "revision": 0,
                "graph": copy.deepcopy(DEFAULT_GRAPH),
                "routes": dict(DEFAULT_ROUTES),
                "device_bindings": {"inputs": {}, "outputs": {}},
                "updated_at": utc_now(),
            }
            atomic_json(self.path_for(None), self.disk_record(initial))
            atomic_json(self.index, [{"profile_id": None, "name": "main"}])
            atomic_json(self.pointer, {"profile_id": None})

    def _folder(self, pid):
        return contained(self.directory, pid or "default")

    def path_for(self, pid):
        return contained(self._folder(pid), "preview.json")

    def state_for(self, pid):
        return contained(self._folder(pid), "state")

    def get(self, pid):
        record = next((r for r in self._records() if r["profile_id"] == pid), None)
        if record is None:
            raise KeyError("processing_graph")
        return record

    def load(self, pid):
        with self.lock:
            self.get(pid)
            raw = json.loads(self.path_for(pid).read_text("utf-8"))
            if (
                not isinstance(raw, dict)
                or set(raw)
                != {
                    "processing_graph_schema",
                    "revision",
                    "graph",
                    "routes",
                    "device_bindings",
                    "updated_at",
                }
                or raw["processing_graph_schema"] != 1
            ):
                raise ValueError("unsupported processing graph format")
            configuration = {
                "workspace_schema": 1,
                "profile_id": pid,
                "revision": raw["revision"],
                "graph": raw["graph"],
                "routes": raw["routes"],
                "device_bindings": raw["device_bindings"],
                "updated_at": raw["updated_at"],
            }
            self._validate(configuration, pid)
            return configuration

    @staticmethod
    def disk_record(configuration):
        graph = copy.deepcopy(configuration["graph"])
        for node in graph["nodes"]:
            if node["type"] not in ENDPOINT_TYPES and node.get("preset_id"):
                node.pop("settings", None)
        return {
            "processing_graph_schema": 1,
            "revision": configuration["revision"],
            "graph": graph,
            "routes": configuration["routes"],
            "device_bindings": copy.deepcopy(configuration["device_bindings"]),
            "updated_at": configuration["updated_at"],
        }

    def save(self, pid, change, *, expected_revision):
        with self.lock:
            result = self.prepare(pid, change, expected_revision=expected_revision)
            atomic_json(self.path_for(pid), self.disk_record(result))
            return result

    def create(self, name):
        with self.lock:
            entry = {"profile_id": str(uuid.uuid4()), "name": display_name(name)}
            current = self.load(self.active())
            # New graphs start empty of processing modules; capture/sink remain connectable.
            graph = copy.deepcopy(DEFAULT_GRAPH)
            configuration = {
                **current,
                "profile_id": entry["profile_id"],
                "revision": 0,
                "graph": graph,
                "device_bindings": {"inputs": {}, "outputs": {}},
                "updated_at": utc_now(),
            }
            atomic_json(self.path_for(entry["profile_id"]), self.disk_record(configuration))
            atomic_json(self.index, [*self._records(), entry])
            return entry

    def save_device_bindings(self, pid, bindings):
        """Save device choices independently of graph edits and audio startup."""
        with self.lock:
            validate_bindings(bindings)
            current = self.load(pid)
            if current["device_bindings"] == bindings:
                return current
            return self.save(
                pid, {"device_bindings": bindings}, expected_revision=current["revision"]
            )

    def rename(self, pid, name):
        with self.lock:
            records = self._records()
            entry = next(r for r in records if r["profile_id"] == pid)
            entry["name"] = display_name(name)
            atomic_json(self.index, records)
            return entry

    def duplicate(self, pid):
        """Copy saved graph-owned configuration, never its applied runtime state."""
        with self.lock:
            source = self.get(pid)
            records = self._records()
            names = {r["name"].casefold() for r in records}
            base = f"分支 · {source['name']}"
            name, number = base[:128], 2
            while name.casefold() in names:
                suffix = f" ({number})"
                name = base[: 128 - len(suffix)] + suffix
                number += 1
            entry = {"profile_id": str(uuid.uuid4()), "name": display_name(name)}
            configuration = copy.deepcopy(self.load(pid))
            configuration.update(profile_id=entry["profile_id"], revision=0, updated_at=utc_now())
            configuration["graph"]["revision"] = 1
            folder = self._folder(entry["profile_id"])
            folder.mkdir(parents=True, exist_ok=False)
            try:
                atomic_json(self.path_for(entry["profile_id"]), self.disk_record(configuration))
                # Device choices are graph-owned; main snapshots, instances,
                # task history and transient buffers are not part of the copy.
                for filename in ("device_routes.json",):
                    old = contained(self.state_for(pid), filename)
                    if old.is_file():
                        atomic_json(
                            contained(self.state_for(entry["profile_id"]), filename),
                            json.loads(old.read_text("utf-8")),
                        )
                atomic_json(self.index, [*records, entry])
            except Exception:
                # This UUID folder was created exclusively above and is within
                # the managed graph directory; no pre-existing graph is removed.
                if folder.is_relative_to(self.directory) and folder.name == entry["profile_id"]:
                    shutil.rmtree(folder)
                raise
            return entry

    def delete(self, pid):
        with self.lock:
            if pid == self.active():
                raise ValueError("processing_graph_active")
            records = self._records()
            self.get(pid)
            if len(records) <= 1:
                raise ValueError("processing_graph_last")
            atomic_json(self.index, [r for r in records if r["profile_id"] != pid])
            # Remove only this graph's verified managed directory, never module resources.
            folder = self._folder(pid)
            if folder.is_relative_to(self.directory):
                shutil.rmtree(folder)
            return {"removed": pid}

    def bind_parameters(self, config, presets):
        name = self.get(config["profile_id"])["name"]
        for node in config["graph"]["nodes"]:
            if node["type"] in ENDPOINT_TYPES or node.get("preset_id"):
                continue
            version = node.get("module_version")
            try:
                registration = self.registry.get(node["type"], version)
            except ValueError:
                continue
            supplied = node.get("settings", {})
            first = presets.ensure_default(node["type"], version)
            effective = registration.settings(supplied)
            selected = None
            for table in presets.list(node["type"], version):
                if table.get("compatible") and effective == registration.settings(
                    presets.get(node["type"], table["preset_id"], version, private=True)["settings"]
                ):
                    selected = table
                    break
            if selected is None and effective == registration.settings({}):
                selected = first
            if selected is None:
                label = f"{name} · {node['id']}"[:110]
                names = {r["name"] for r in presets.records() if r["module_id"] == node["type"]}
                while label in names:
                    label += " 2"
                selected = presets.create(
                    node["type"], label, supplied, version, default_profile=True
                )
            node["preset_id"] = selected["preset_id"]
        return config

    def prepare(self, pid, change, *, expected_revision):
        configuration = super().prepare(pid, change, expected_revision=expected_revision)
        return self.bind_parameters(configuration, PresetStore(self.root, self.registry))

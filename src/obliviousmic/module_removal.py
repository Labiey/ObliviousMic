"""Explicit whole-module deletion, separate from code-version uninstallation."""

import copy
import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

from .storage import StateStore, atomic_json, contained, identifier, utc_now


def without_module(graph, module_id):
    removed = {n["id"] for n in graph["nodes"] if n["type"] == module_id}
    return {
        **graph,
        "nodes": [n for n in graph["nodes"] if n["id"] not in removed],
        "edges": [
            e
            for e in graph["edges"]
            if e["from"].split(".")[0] not in removed and e["to"].split(".")[0] not in removed
        ],
    }, removed


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def recover_module_removal(root):
    """Roll back an interrupted delete, or finish cleanup after its commit."""
    root = Path(root).resolve()
    journal = contained(root, "state", "module-removal.pending.json")
    if not journal.exists():
        return
    transaction = json.loads(journal.read_text("utf-8"))
    stage = contained(root, transaction["stage"])
    if stage.parent != contained(root, "state") or not stage.name.startswith(".module-removal-"):
        raise ValueError("invalid module removal transaction")
    if not transaction["committed"]:
        for item in reversed(transaction["removals"]):
            source, saved = contained(root, item["source"]), contained(stage, item["saved"])
            if source == root:
                raise ValueError("invalid module removal source")
            if saved.exists():
                os.rename(saved, source)
        for item in reversed(transaction["moves"]):
            source, destination = (
                contained(root, item["source"]),
                contained(root, item["destination"]),
            )
            if item["new"] and destination.exists() and not source.exists():
                source.parent.mkdir(parents=True, exist_ok=True)
                os.rename(destination, source)
        for item in transaction["documents"]:
            atomic_json(contained(root, item["path"]), item["before"])
        for path in sorted(
            transaction["created_parents"], key=lambda p: len(Path(p).parts), reverse=True
        ):
            parent = contained(root, path)
            if parent.exists() and not any(parent.iterdir()):
                parent.rmdir()
    if stage.exists():
        shutil.rmtree(stage)
    if transaction["committed"]:
        roots = [contained(root, name) for name in ("modules", "profiles", "plugins-data")]
        for item in transaction["removals"]:
            parent = contained(root, item["source"]).parent
            while any(parent != base and parent.is_relative_to(base) for base in roots):
                if not parent.exists():
                    parent = parent.parent
                    continue
                try:
                    parent.rmdir()  # Only empty managed ancestors; never recursive.
                except OSError:
                    break
                parent = parent.parent
    journal.unlink()


class ModuleRemoval:
    def __init__(self, service, module_id):
        self.service, self.root = service, service.root
        self.module_id = identifier(module_id)
        self.committed = False
        self.before, self.changes, self.removals, self.moves = {}, {}, set(), []
        self.graphs, self.shared_assets = [], []
        self.installed = service.plugins.discover()
        self.versions = [r["version"] for r in self.installed if r["module_id"] == module_id]
        if not self.versions:
            raise ValueError("module_not_removable")
        module_folder = contained(self.root, "modules", module_id)
        self.removals.update((module_folder, contained(service.plugins.folder, module_id)))
        bindings = service.setup.bindings()
        if service.setup.path.exists():
            self.read(service.setup.path)
            if module_id in bindings:
                self.changes[service.setup.path] = {
                    k: v for k, v in bindings.items() if k != module_id
                }

        # Every saved preview is cleaned. An affected main is invalidated, never
        # silently rebuilt or connected around the removed nodes.
        protected = set(strings({k: v for k, v in bindings.items() if k != module_id}))
        for entry in service.workspaces.list():
            pid = entry["profile_id"]
            path = service.workspaces.path_for(pid)
            raw = self.read(path)
            clean, removed = without_module(raw["graph"], module_id)
            if removed:
                after = copy.deepcopy(raw)
                after["graph"] = {**clean, "revision": clean.get("revision", 1) + 1}
                after["revision"] += 1
                self.changes[path] = after
            protected.update(strings(clean))
            store = StateStore(self.root, state_directory=service.workspaces.state_for(pid))
            main = store.load_stable()
            affected_main = bool(main and self.uses(main["graph"]))
            if main:
                self.read(store.main_path)
                if affected_main:
                    self.removals.add(store.main_path)
                else:
                    protected.update(strings(main))
            if removed or affected_main:
                self.graphs.append(
                    {**entry, "nodes": len(removed), "main_invalidated": affected_main}
                )

        own_resources, other_resources = [], []
        other_modules = {p["module_id"] for p in self.installed if p["module_id"] != module_id}
        for package in self.installed:
            try:
                registration = service.registry.get(package["module_id"], package["version"])
            except ValueError:
                continue
            (own_resources if package["module_id"] == module_id else other_resources).extend(
                registration.resources
            )
        for record in service.presets.records():
            if record["module_id"] != module_id:
                protected.update(strings(record))
        protected.update(strings(other_resources))

        # Owner records can contain auxiliary artifacts produced by another
        # module. Relocate those artifacts rather than removing that module's data.
        obsolete_artifacts, remaining_artifacts = set(), set()
        for summary in service.manager.profiles.list():
            pid = summary["profile_id"]
            folder = service.manager.profiles.directory_for(pid)
            path = contained(folder, "profile.json")
            record = self.read(path)
            after = copy.deepcopy(record)
            modules = after["modules"]
            artifacts = modules.pop(module_id, {})
            for kind, artifact in list(artifacts.items()):
                producer = artifact.get("producer_module_id")
                if producer and producer != module_id:
                    modules.setdefault(module_id, {})[kind] = artifact
            # Remove auxiliary data produced solely for this module's own archive.
            if record.get("archive_module_id") == module_id:
                for mid, items in list(modules.items()):
                    if pid not in protected:
                        modules[mid] = {
                            k: a
                            for k, a in items.items()
                            if a.get("producer_module_id") != module_id
                        }
                        if not modules[mid]:
                            del modules[mid]
            for mid, items in modules.items():
                for artifact in items.values():
                    original = service.manager.profiles.artifact_path(artifact)
                    remaining_artifacts.add(original)
                    if original.is_relative_to(module_folder):
                        producer = artifact.get("producer_module_id") or mid
                        destination = contained(
                            self.root,
                            "modules",
                            identifier(producer),
                            "resources",
                            "private",
                            artifact["sha256"],
                            original.name,
                        )
                        if destination.is_relative_to(module_folder):
                            raise ValueError("module_data_shared")
                        self.moves.append((original, destination))
                        sidecar = original.with_suffix(original.suffix + ".manifest.json")
                        if sidecar.exists():
                            self.moves.append(
                                (
                                    sidecar,
                                    destination.with_suffix(destination.suffix + ".manifest.json"),
                                )
                            )
                        artifact["storage_path"] = str(destination.relative_to(self.root))
                    protected.update(strings(artifact))
            for items in record["modules"].values():
                for artifact in items.values():
                    original = service.manager.profiles.artifact_path(artifact)
                    if not any(
                        a.get("sha256") == artifact.get("sha256")
                        for values in modules.values()
                        for a in values.values()
                    ):
                        obsolete_artifacts.add(original)
            if not modules and (artifacts or record.get("archive_module_id") == module_id):
                self.removals.add(folder if set(folder.iterdir()) == {path} else path)
            elif after != record or record.get("archive_module_id") == module_id:
                after.get("archive_names", {}).pop(module_id, None)
                if after.get("archive_module_id") == module_id:
                    after.pop("archive_module_id")
                if module_id in after.get("deleted_archive_modules", []):
                    after["deleted_archive_modules"].remove(module_id)
                self.changes[path] = after

        for path in obsolete_artifacts - remaining_artifacts:
            if re.fullmatch(r"[a-f0-9]{64}", path.parent.name):
                # A private content-addressed directory contains this artifact and
                # its manifest; another owner using it protects the whole directory.
                if not any(p.is_relative_to(path.parent) for p in remaining_artifacts):
                    self.removals.add(path.parent)
                    continue
            self.removals.add(path)
            self.removals.add(path.with_suffix(path.suffix + ".manifest.json"))

        # Public weights still required by other modules are moved outside the
        # deleted module's folder. All other module-owned public weights go away.
        for path in service.manager.assets.metadata_paths():
            metadata = self.read(path)
            owner, digest = metadata.get("module_id"), metadata["sha256"]
            dependency = digest in bindings.get(module_id, {}).values() or any(
                r["module_id"] == owner and r["source_model_id"] == metadata.get("source_model_id")
                for r in own_resources
            )
            if owner != module_id and not dependency:
                continue
            shared = (
                digest in protected
                or owner in other_modules
                or any(
                    r["module_id"] == owner
                    and r["source_model_id"] == metadata.get("source_model_id")
                    for r in other_resources
                )
            )
            if shared:
                self.shared_assets.append(digest)
                if path.is_relative_to(module_folder):
                    self.moves.append(
                        (path.parent, contained(service.manager.assets.directory, digest))
                    )
            else:
                self.removals.add(path.parent)
        self.read(service.plugins.index)
        self.changes[service.plugins.index] = [
            r for r in self.installed if r["module_id"] != module_id
        ]
        # Remove descendants only once; never follow a path outside the data root.
        candidates = {contained(self.root, p) for p in self.removals if p.exists()}
        self.removals = sorted(p for p in candidates if not any(q in p.parents for q in candidates))

    def read(self, path):
        value = json.loads(path.read_text("utf-8"))
        self.before[path] = value
        return value

    def uses(self, graph):
        return any(n["type"] == self.module_id for n in graph["nodes"])

    def summary(self):
        fingerprint = {
            "documents": {str(p.relative_to(self.root)): v for p, v in self.before.items()},
            "versions": self.installed,
        }
        token = hashlib.sha256(json.dumps(fingerprint, sort_keys=True).encode()).hexdigest()
        return {
            "module_id": self.module_id,
            "confirmation": token,
            "versions": self.versions,
            "graphs": self.graphs,
            "retained_shared_assets": len(self.shared_assets),
        }

    def execute(self):
        if contained(self.root, "state", "module-removal.pending.json").exists():
            raise ValueError("module_removal_cleanup_pending")
        stage_root = contained(self.root, "state")
        stage_root.mkdir(parents=True, exist_ok=True)
        stage = contained(
            stage_root, Path(tempfile.mkdtemp(prefix=".module-removal-", dir=stage_root)).name
        )
        journal = contained(self.root, "state", "module-removal.pending.json")
        moves, parents = [], set()
        for source, destination in dict.fromkeys(self.moves):
            source, destination = contained(self.root, source), contained(self.root, destination)
            moves.append(
                {
                    "source": str(source.relative_to(self.root)),
                    "destination": str(destination.relative_to(self.root)),
                    "new": not destination.exists(),
                }
            )
            parent = destination.parent
            while not parent.exists():
                parents.add(str(parent.relative_to(self.root)))
                parent = parent.parent
        transaction = {
            "stage": str(stage.relative_to(self.root)),
            "committed": False,
            "moves": moves,
            "created_parents": sorted(parents),
            "removals": [
                {"source": str(p.relative_to(self.root)), "saved": str(i)}
                for i, p in enumerate(self.removals)
            ],
            "documents": [
                {"path": str(p.relative_to(self.root)), "before": self.before[p]}
                for p in self.changes
            ],
        }
        try:
            atomic_json(journal, transaction)
            for item in moves:
                source, destination = (
                    contained(self.root, item["source"]),
                    contained(self.root, item["destination"]),
                )
                if not item["new"]:
                    # The already shared, content-addressed copy is authoritative.
                    continue
                destination.parent.mkdir(parents=True, exist_ok=True)
                os.rename(source, destination)
            for number, source in enumerate(self.removals):
                destination = contained(stage, str(number))
                os.rename(source, destination)
            for path, after in self.changes.items():
                if any(path == p or p in path.parents for p in self.removals):
                    continue
                after = copy.deepcopy(after)
                if "updated_at" in after:
                    after["updated_at"] = utc_now()
                atomic_json(path, after)
            transaction["committed"] = True
            atomic_json(journal, transaction)
            self.committed = True
        except Exception:
            # If rollback itself fails, retain the transaction directory rather
            # than deleting the only remaining copy of a user's data.
            if journal.exists():
                recover_module_removal(self.root)
            else:
                shutil.rmtree(stage)
            raise
        # All staged paths were resolved inside the owned data directory.
        try:
            recover_module_removal(self.root)
        except OSError:
            raise ValueError("module_removal_cleanup_pending") from None
        return self.summary()

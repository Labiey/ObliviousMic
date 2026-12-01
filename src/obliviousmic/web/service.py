"""Local control jobs: enrollment, baking, offline files, modules and profiles."""

import copy
import json
import shutil
import uuid
from fractions import Fraction
from pathlib import Path
from threading import RLock
from time import sleep

import numpy as np
import soundfile as sf
import soxr
from packaging.version import Version

from obliviousmic.__main__ import builtin_registry
from obliviousmic.catalog import OfficialCatalog
from obliviousmic.diagnostics import record
from obliviousmic.discovery.install import PackageInstaller
from obliviousmic.discovery.search import PackageSearch
from obliviousmic.endpoint_offline import process_endpoint_files
from obliviousmic.graph.endpoints import AUDIO_SINKS, DATA_SINKS
from obliviousmic.graph_store import GraphStore
from obliviousmic.hotkey_recording import RecordingManager
from obliviousmic.jobs import JobFailed, JobManager, offline_job_files
from obliviousmic.live_controls import validate_live_control_change
from obliviousmic.module_installation import installation_hint, official_installation
from obliviousmic.module_removal import ModuleRemoval, recover_module_removal
from obliviousmic.module_setup import ModuleSetup
from obliviousmic.offline import process_file
from obliviousmic.parameter_links import ParameterLinks
from obliviousmic.plugin_manager import PluginManager
from obliviousmic.presets import PresetStore
from obliviousmic.sdk import AudioFormat, TextSegment
from obliviousmic.sdk.errors import PublicModuleError
from obliviousmic.soundboard import SoundboardLibrary
from obliviousmic.soundboard_picker import AudioFilePicker
from obliviousmic.storage import StateStore, contained, default_data_root
from obliviousmic.transactions import SafeGraph, TransactionManager, adapters
from obliviousmic.workspaces import ConfigurationConflict

from .themes import ThemeManager


class WebService:
    def __init__(self, root=None, **manager_options):
        self.registry = builtin_registry()
        self.root = (Path(root) if root else default_data_root()).resolve()
        recover_module_removal(self.root)
        self.control_lock = RLock()
        self._snapshot_scope = None
        self._runtime_snapshots = {}
        self.hotkey_recordings = RecordingManager()
        self.soundboard = SoundboardLibrary(self.root)
        self.soundboard_picker = AudioFilePicker()
        self.themes = ThemeManager(self.root)
        self.workspaces = GraphStore(self.root, self.registry)
        self.active_profile = self.workspaces.active()
        self.manager_options = dict(manager_options)
        route_file = contained(self.workspaces.state_for(self.active_profile), "device_routes.json")
        if route_file.exists():
            routes = json.loads(route_file.read_text("utf-8"))
            manager_options.setdefault("input_format", AudioFormat(**routes["input_format"]))
            manager_options.setdefault(
                "output_format",
                AudioFormat(routes["negotiated_output_rate"], routes["routes"]["output_channels"]),
            )
        self.manager = TransactionManager(
            self.registry,
            root=self.root,
            state_directory=self.workspaces.state_for(self.active_profile),
            **manager_options,
        )
        self.manager.graph_name = self.workspaces.get(self.active_profile)["name"]
        self.root = self.manager.store.root
        self.presets = PresetStore(self.root, self.registry)
        self.parameter_links = ParameterLinks(self.root, self.presets, self.workspaces)
        self.jobs = JobManager(root=self.root)
        self.lock = RLock()
        self.uploads = {}
        self.downloads = {}
        self.plugins = PluginManager(self.root, self.registry, self._in_use)
        self.startup_errors = self.plugins.restore()
        for failure in self.startup_errors:
            record(
                "module_restore_failed",
                module_id=failure["module_id"],
                exception_type=failure["error"],
            )
        self.setup = ModuleSetup(
            self.root, self.registry, self.manager.assets, self.manager.profiles
        )
        self.official = OfficialCatalog(self.root, self.plugins, self.setup)
        self.package_search = PackageSearch(
            self.root,
            self.official,
            installed=lambda: [
                *self.plugins.discover(),
                *[
                    {**t, "module_id": t["id"], "package_type": "theme"}
                    for t in self.themes.records()
                ],
            ],
        )
        self.package_installer = PackageInstaller(
            self.root, self.package_search, self.plugins, self.themes, self.setup
        )
        try:
            self.manager.restore()
        except Exception as exc:
            self.startup_errors.append({"kind": "lkg", "error": type(exc).__name__})
            record("graph_restore_failed", error=exc, **self.manager.diagnostic_context())
        self.devices = None
        self.endpoint_devices = None
        for job in self.jobs.list():
            for file_id, path in offline_job_files(self.root, job).items():
                if path.exists():
                    self.downloads[file_id] = path

    def expect_workspace(self, expected):
        if expected is not None and expected != (self.active_profile or ""):
            raise ConfigurationConflict("workspace_changed")

    def workspace(self):
        with self.control_lock:
            configuration = self.parameter_links.resolve(
                self.workspaces.load(self.active_profile), strict=False
            )
            return {
                "active_profile_id": self.active_profile,
                "configuration": configuration,
                "linked_presets": self.parameter_links.linked_records(configuration),
                "preferences": self.workspaces.preferences(),
            }

    def _runtime_snapshot(self, key, read, fallback):
        # Callers hold control_lock for workspace identity. DSP owns manager.lock.
        manager = self.manager
        acquired = manager.lock.acquire(blocking=False)
        try:
            scope = (manager, manager.epoch, manager.active)
            if scope != self._snapshot_scope:
                self._snapshot_scope = scope
                self._runtime_snapshots.clear()
            if acquired:
                self._runtime_snapshots[key] = read()
            if key in self._runtime_snapshots:
                return self._runtime_snapshots[key]
            return fallback()
        finally:
            if acquired:
                manager.lock.release()

    def runtime_metrics(self):
        def read():
            report = self.manager.report()
            report["runtime"].pop("modules", None)
            return report

        return self._runtime_snapshot(
            "metrics",
            read,
            lambda: {
                "active_revision": self.manager.revision,
                "last_known_good_revision": self.manager.stable_revision,
                "epoch": self.manager.epoch,
                "runtime": {"state": "busy"},
                "transactions": [],
                "events": [],
                "resources": {},
                "external_services": {},
            },
        )

    def identity_monitor(self):
        with self.control_lock:
            empty = {"nodes": [], "edges": []}

            def read():
                hook = getattr(self.manager.active, "monitor_report", None)
                return hook() if hook else empty

            report = self._runtime_snapshot("identity", read, lambda: empty)
            running = any(
                host and host.state == "running" for host in (self.devices, self.endpoint_devices)
            )
            return {
                **report,
                "state": "running" if running else "stopped",
                "revision": self.manager.compiled.revision if self.manager.compiled else 0,
                "epoch": self.manager.epoch,
                "workspace_profile_id": self.active_profile,
            }

    def _read_live_controls_locked(self):
        plan = self.manager.compiled
        active = self.manager.active
        if plan is None or isinstance(active, SafeGraph):
            return {
                "graph_id": plan.graph_id if plan else None,
                "graph_revision": self.manager.revision,
                "runtime_state": "idle"
                if isinstance(active, SafeGraph) and active.idle
                else "inactive",
                "panels": [],
            }
        targets = adapters(active)
        panels = []
        for node in plan.definition["nodes"]:
            target = targets.get(node["id"])
            if target is None:
                continue
            hook = getattr(target, "describe_live_controls", None)
            if not callable(hook):
                continue
            panel = hook()
            if panel is not None:
                panels.append(panel)
        return {
            "graph_id": plan.graph_id,
            "graph_revision": self.manager.revision,
            "runtime_state": getattr(active, "state", "running"),
            "panels": panels,
        }

    def live_controls(self):
        """Return validated declarative live control panels for active graph modules."""
        with self.control_lock:
            snapshot = self._runtime_snapshot(
                "live_controls",
                self._read_live_controls_locked,
                lambda: {
                    "graph_id": self.manager.compiled.graph_id if self.manager.compiled else None,
                    "graph_revision": self.manager.revision,
                    "runtime_state": "busy",
                    "panels": [],
                },
            )
            running = any(
                host and host.state == "running" for host in (self.devices, self.endpoint_devices)
            )
            return {
                **snapshot,
                "workspace_profile_id": self.active_profile,
                "session_running": running,
            }

    def apply_live_control(self, node_id, payload, expected_workspace=None):
        """Apply a hot parameter change declared by a module's live control panel."""
        with self.control_lock:
            self.expect_workspace(expected_workspace)
            if (
                not isinstance(payload, dict)
                or "change" not in payload
                or not set(payload) <= {"change", "expected_revision"}
            ):
                raise ValueError("live_controls_payload_invalid")
            with self.manager.lock:
                target = self.manager._parameter_target(node_id)
                revision = target.parameter_revision
                if "expected_revision" in payload:
                    if type(payload["expected_revision"]) is not int:
                        raise ValueError("live_controls_revision_invalid")
                    if payload["expected_revision"] != revision:
                        raise ConfigurationConflict("parameter_revision_conflict")
                if getattr(target, "_pending", None) is not None:
                    raise ConfigurationConflict("live_controls_busy")
                hook = getattr(target, "describe_live_controls", None)
                panel = hook() if callable(hook) else None
                if panel is None:
                    raise ValueError("live_controls_unavailable")
                cleaned = validate_live_control_change(
                    panel, target.registration, payload["change"]
                )
                self.manager.update_parameters(node_id, cleaned, expected_revision=revision)
                updated = target.describe_live_controls()
                scope = (self.manager, self.manager.epoch, self.manager.active)
                if scope != self._snapshot_scope:
                    self._snapshot_scope = scope
                    self._runtime_snapshots.clear()
                self._runtime_snapshots["live_controls"] = self._read_live_controls_locked()
            return {"panel": updated, "pending": True}

    def audio_levels(self):
        with self.control_lock:
            named = self.requires_named_device_controls
            host = self.endpoint_devices if named else self.devices
            return {
                "workspace_profile_id": self.active_profile,
                "named": named,
                "state": host.state if host else "stopped",
                "streams": host.levels() if host else [],
            }

    def create_workspace(self, name):
        with self.control_lock:
            return self.workspaces.create(name)

    def duplicate_graph(self, pid):
        with self.control_lock:
            return self.workspaces.duplicate(pid)

    @staticmethod
    def _graph_content(definition):
        graph = copy.deepcopy(definition)
        graph.pop("revision", None)  # Internal token, not a user-visible version.
        for node in graph["nodes"]:
            node.pop("position", None)  # Canvas layout does not change audio processing.
            node.setdefault("settings", {})
        return graph

    def graph_status(self):
        """Describe saved preview versus applied main without exposing parameter values."""
        with self.control_lock:
            return self._runtime_snapshot(
                "graph_status",
                self._graph_status,
                lambda: {
                    "workspace_profile_id": self.active_profile,
                    "configuration_revision": self.workspaces.load(self.active_profile)["revision"],
                    "state": "busy",
                },
            )

    def _graph_status(self):
        configuration = self.parameter_links.resolve(
            self.workspaces.load(self.active_profile), strict=False
        )
        state = "not_applied"
        if self.manager.pending or self.manager.verifying:
            state = "applying"
        elif self.manager.compiled and (
            not isinstance(self.manager.active, SafeGraph) or self.manager.active.idle
        ):
            state = "saved_not_applied"
            try:
                main = self.manager.store.load_stable()
                context = main.get("context", {}) if main else {}
                if "settings" in context:
                    applied = self._graph_content(main["graph"])
                    for node in applied["nodes"]:
                        node["settings"] = copy.deepcopy(context["settings"].get(node["id"], {}))
                        override = (
                            main.get("parameters", {}).get(node["id"], {}).get("settings", {})
                        )
                        if override:
                            schema = self.registry.get(
                                node["type"], node.get("module_version")
                            ).settings_schema
                            node["settings"].update(
                                {
                                    k: v
                                    for k, v in override.items()
                                    if schema.get("properties", {}).get(k, {}).get("apply_policy")
                                    == "hot"
                                }
                            )
                        preset_id = main.get("parameters", {}).get(node["id"], {}).get("preset_id")
                        if preset_id:
                            node["preset_id"] = preset_id
                    if (
                        applied == self._graph_content(configuration["graph"])
                        and context.get("routes") == configuration["routes"]
                    ):
                        state = "applied"
            except (OSError, ValueError, KeyError, TypeError):
                pass
        return {
            "workspace_profile_id": self.active_profile,
            "configuration_revision": configuration["revision"],
            "state": state,
        }

    def update_live_preset(self, node_id, payload, expected_workspace=None):
        """Save one node's table reference and queue its hot values, leaving topology alone."""
        with self.control_lock, self.manager.lock, self.presets.lock, self.workspaces.lock:
            self.expect_workspace(expected_workspace)
            if set(payload) != {
                "preset_id",
                "expected_revision",
                "preset_revision",
                "configuration_revision",
            }:
                raise ValueError("live preset switch requires table and graph context")
            target = self.manager._parameter_target(node_id)
            module_id = target.manifest.module_id
            version = target.manifest.document["module_version"]
            record = self.presets.get(module_id, payload["preset_id"], version, private=True)
            if not record.get("compatible"):
                raise ValueError("preset_link_incompatible")
            if record["revision"] != payload["preset_revision"]:
                raise ConfigurationConflict("preset_revision_conflict")
            configuration = self.workspaces.load(self.active_profile)
            if configuration["revision"] != payload["configuration_revision"]:
                raise ConfigurationConflict("configuration_revision_conflict")
            node = next((n for n in configuration["graph"]["nodes"] if n["id"] == node_id), None)
            if (
                node is None
                or node["type"] != module_id
                or node.get("module_version", version) != version
            ):
                raise ValueError("live_parameters_node_not_applied")
            values = target.registration.settings(record["settings"])
            properties = target.registration.settings_schema.get("properties", {})
            current_id = self.manager.parameter_state(node_id)["preset_id"]
            if current_id != record["preset_id"] and any(
                prop.get("apply_policy") != "hot" and values.get(key) != target.settings.get(key)
                for key, prop in properties.items()
            ):
                raise ValueError("live_preset_requires_reprepare")
            change = {
                key: values[key]
                for key, prop in properties.items()
                if prop.get("apply_policy") == "hot" and key in values
            }
            if not change:
                raise ValueError("live_preset_requires_reprepare")
            target.check_parameters(change, expected_revision=payload["expected_revision"])
            if node.get("preset_id") != record["preset_id"]:
                node["preset_id"] = record["preset_id"]
                node.pop("settings", None)
                self.workspaces.save(
                    self.active_profile,
                    {"graph": configuration["graph"]},
                    expected_revision=configuration["revision"],
                )
            self.manager.update_parameters(
                node_id,
                change,
                expected_revision=payload["expected_revision"],
                preset_id=record["preset_id"],
            )
            return {"pending": True, "configuration": self.workspace()["configuration"]}

    def save_apply_graph(
        self, change, revision, runtime_revision, policy="warm", updates=(), expected_workspace=None
    ):
        with self.control_lock:
            self.expect_workspace(expected_workspace)
            if any(
                host and host.state in {"running", "starting", "stopping"}
                for host in (self.devices, self.endpoint_devices)
            ):
                raise ValueError("stop_devices_before_apply")
            self.require_endpoint_devices_idle()
            if runtime_revision != self.manager.revision:
                raise ConfigurationConflict("runtime_revision_conflict")
            change = dict(change)
            graph = dict(change["graph"])
            graph["revision"] = self.manager.store.next_graph_revision(
                graph["graph_id"], after=self.manager.revision
            )
            change["graph"] = graph
            saved = self.save_configuration(change, revision, expected_workspace, updates)
            job = self.graph_transaction(
                saved["graph"],
                runtime_revision,
                policy,
                expected_workspace,
                expected_preview=saved,
            )
            return {"configuration": saved, "job": job}

    def create_voice(self, name):
        with self.control_lock:
            return self.manager.profiles.create(name)

    def _settings_use_voice(self, values, pid):
        if values.get("profile_id") == pid:
            return True
        folder = self.manager.profiles.directory_for(pid)
        for key in ("model_path", "reference_path"):
            value = values.get(key)
            if not isinstance(value, str) or not value:
                continue
            try:
                path = Path(value)
                if path.is_absolute() and path.resolve().is_relative_to(folder):
                    return True
            except (OSError, ValueError):
                continue
        return False

    def _graph_uses_voice(self, graph, pid):
        return any(
            self._settings_use_voice(n.get("settings", {}), pid) for n in graph.get("nodes", [])
        )

    def voice_references(self, pid):
        self.manager.profiles.get(pid)
        references = []
        for workspace, config in self.parameter_links.configurations():
            if self._graph_uses_voice(config["graph"], pid):
                references.append({"kind": "workspace", "id": workspace})
            stable = StateStore(
                self.root, state_directory=self.workspaces.state_for(workspace)
            ).load_stable()
            if stable and self._graph_uses_voice(stable["graph"], pid):
                references.append({"kind": "stable_graph", "id": workspace})
        plans = [self.manager.compiled] + [
            t.compiled
            for t in self.manager.transactions.values()
            if t.state in {"READY", "VERIFYING", "SWITCHING"}
        ]
        if any(p and self._graph_uses_voice(p.definition, pid) for p in plans):
            references.append({"kind": "runtime"})
        for preset in self.presets.records():
            if self._settings_use_voice(preset["settings"], pid):
                references.append(
                    {"kind": "preset", "id": preset["preset_id"], "module_id": preset["module_id"]}
                )
        if any(j["state"] in {"queued", "running"} for j in self.jobs.list()):
            references.append({"kind": "active_job"})
        return references

    def delete_voice(self, pid):
        with self.control_lock:
            if self.voice_references(pid):
                raise ValueError("voice_in_use")
            self.manager.profiles.delete(pid)
            return {"removed": pid}

    def model_archive_references(self, module_id, pid):
        record = self.manager.profiles.get(pid)
        artifacts = record["modules"].get(module_id, {})
        digests = {a["sha256"] for a in artifacts.values()}
        paths = {self.manager.profiles.artifact_path(a) for a in artifacts.values()}

        def uses(values, mid):
            if mid == module_id and values.get("profile_id") == pid:
                return True
            for value in values.values():
                if not isinstance(value, str) or not value:
                    continue
                if value in digests:
                    return True
                try:
                    if Path(value).is_absolute() and Path(value).resolve() in paths:
                        return True
                except (OSError, ValueError):
                    continue
            return False

        def graph_uses(graph):
            return any(uses(n.get("settings", {}), n["type"]) for n in graph.get("nodes", []))

        references = []
        for graph_id, config in self.parameter_links.configurations():
            if graph_uses(config["graph"]):
                references.append({"kind": "graph", "id": graph_id})
            stable = StateStore(
                self.root, state_directory=self.workspaces.state_for(graph_id)
            ).load_stable()
            if stable and graph_uses(stable["graph"]):
                references.append({"kind": "stable_graph", "id": graph_id})
        for table in self.presets.records():
            if uses(table["settings"], table["module_id"]):
                references.append(
                    {"kind": "preset", "id": table["preset_id"], "name": table["name"]}
                )
        plans = [self.manager.compiled] + [
            t.compiled
            for t in self.manager.transactions.values()
            if t.state in {"READY", "VERIFYING", "SWITCHING"}
        ]
        if any(plan and graph_uses(plan.definition) for plan in plans):
            references.append({"kind": "runtime"})
        if any(j["state"] in {"queued", "running"} for j in self.jobs.list()):
            references.append({"kind": "active_job"})
        return references

    def delete_model_archive(self, module_id, pid):
        with self.control_lock:
            if pid not in {r["owner_id"] for r in self.setup.model_archives(module_id)}:
                raise ValueError("model_archive_unavailable")
            if self.model_archive_references(module_id, pid):
                raise ValueError("model_archive_in_use")
            self.manager.profiles.delete_archive(pid, module_id)
            return {"removed": pid}

    def save_configuration(self, change, revision, expected_workspace=None, preset_updates=()):
        with self.control_lock:
            self.expect_workspace(expected_workspace)
            return self.parameter_links.save(self.active_profile, change, revision, preset_updates)

    def activate_profile(self, pid, expected_workspace=None):
        with self.control_lock:
            self.expect_workspace(expected_workspace)
            if self.devices and self.devices.state in {"running", "starting", "stopping"}:
                raise ValueError("stop devices before switching configurations")
            self.require_endpoint_devices_idle()
            if (
                any(j["state"] in {"queued", "running"} for j in self.jobs.list())
                or self.manager.pending
                or self.manager.verifying
            ):
                raise ValueError(
                    "configuration switch unavailable while a control job/transaction is active"
                )
            if pid == self.active_profile:
                return self.workspace()
            configuration = self.workspaces.load(pid)
            state = self.workspaces.state_for(pid)
            routes = configuration["routes"]
            options = {
                **self.manager_options,
                "input_format": AudioFormat(routes["sample_rate"], routes["channels"]),
                "output_format": AudioFormat(
                    routes["output_sample_rate"], routes["output_channels"]
                ),
            }
            route_file = contained(state, "device_routes.json")
            if route_file.exists():
                stored = json.loads(route_file.read_text("utf-8"))
                options.update(
                    input_format=AudioFormat(**stored["input_format"]),
                    output_format=AudioFormat(
                        stored["negotiated_output_rate"], stored["routes"]["output_channels"]
                    ),
                )
            candidate = TransactionManager(
                self.registry, root=self.root, state_directory=state, **options
            )
            candidate.graph_name = self.workspaces.get(pid)["name"]
            errors = []
            try:
                try:
                    candidate.restore()
                except Exception as exc:
                    errors.append({"kind": "lkg", "error": type(exc).__name__})
                    record("graph_restore_failed", error=exc, **candidate.diagnostic_context())
                self.workspaces.select(pid)
            except Exception:
                candidate.close()
                raise
            previous = self.manager
            self.manager = candidate
            self.active_profile = pid
            self.startup_errors = errors
            for host in (self.devices, self.endpoint_devices):
                if host and getattr(host, "device_control", None) is not None:
                    host.stop()
            self.devices = None
            self.endpoint_devices = None
            try:
                previous.close()
            except Exception as exc:
                self.startup_errors.append(
                    {"kind": "previous_runtime_disposal", "error": type(exc).__name__}
                )
            return self.workspace()

    def _in_use(self, module_id, version):
        plans = [self.manager.compiled] + [
            t.compiled
            for t in self.manager.transactions.values()
            if t.state in {"READY", "VERIFYING", "SWITCHING"}
        ]
        saved = self.manager.store.load_stable()
        reports = [p.report() for p in plans if p] + ([saved["compiled"]] if saved else [])
        for profile in self.workspaces.list():
            for node in self.workspaces.load(profile["profile_id"])["graph"]["nodes"]:
                if node["type"] == module_id:
                    pinned = node.get("module_version")
                    if pinned is None:
                        pinned = self.registry.get(module_id).manifest.document["module_version"]
                    if pinned == version:
                        return True
            snapshot = StateStore(
                self.root, state_directory=self.workspaces.state_for(profile["profile_id"])
            ).load_stable()
            if snapshot:
                reports.append(snapshot["compiled"])
        return any(
            item["manifest"]["module_id"] == module_id
            and item["manifest"]["module_version"] == version
            for report in reports
            for item in report["modules"]
        ) or any(job["state"] in {"queued", "running"} for job in self.jobs.list())

    def module_removal_preview(self, module_id):
        with (
            self.control_lock,
            self.presets.lock,
            self.workspaces.lock,
            self.plugins.lock,
            self.setup.lock,
        ):
            return ModuleRemoval(self, module_id).summary()

    def remove_module(self, module_id, confirmation, expected_workspace=None):
        with (
            self.control_lock,
            self.presets.lock,
            self.workspaces.lock,
            self.plugins.lock,
            self.setup.lock,
        ):
            self.expect_workspace(expected_workspace)
            if any(j["state"] in {"queued", "running"} for j in self.jobs.list()) or (
                self.manager.pending or self.manager.verifying
            ):
                raise ValueError("module_removal_busy")
            if any(
                t.state in {"VALIDATING", "RESOURCE_CHECK", "PREPARING"}
                for t in self.manager.transactions.values()
            ):
                raise ValueError("module_removal_busy")
            plan = ModuleRemoval(self, module_id)
            if confirmation != plan.summary()["confirmation"]:
                raise ValueError("module_removal_changed")
            invalidate = bool(
                self.manager.compiled and plan.uses(self.manager.compiled.definition)
            ) or any(
                g["profile_id"] == self.active_profile and g["main_invalidated"]
                for g in plan.graphs
            )
            for tx in list(self.manager.transactions.values()):
                if tx.state == "READY" and tx.compiled and plan.uses(tx.compiled.definition):
                    self.manager.cancel(tx.id)
            options = {
                **self.manager_options,
                "input_format": self.manager.input_format,
                "output_format": self.manager.output_format,
            }
            if invalidate:
                for host in (self.endpoint_devices, self.devices):
                    if host:
                        host.stop()
                        if host.worker and host.worker.is_alive():
                            raise ValueError("module_removal_busy")
                self.manager.close()
                self.devices = self.endpoint_devices = None
            else:
                self.manager.pool.clear_unused()
            try:
                result = plan.execute()
            finally:
                if invalidate:
                    self.manager = TransactionManager(
                        self.registry,
                        root=self.root,
                        state_directory=self.workspaces.state_for(self.active_profile),
                        **options,
                    )
                    self.manager.graph_name = self.workspaces.get(self.active_profile)["name"]
                    # On ordinary filesystem failure the plan restores main and
                    # code, so it remains prepared (devices stay stopped).
                    self.manager.restore()
                if plan.committed:
                    for version in plan.versions:
                        try:
                            self.registry.get(module_id, version)
                        except ValueError:
                            continue
                        self.registry.remove(module_id, version)
                    self.plugins.installed = plan.changes[self.plugins.index]
                    self.setup.verified_assets.clear()
                    self.setup.verified_artifacts.clear()
            return {**result, "removed": plan.versions}

    def cleanup_old_modules(self, protected_versions):
        """Delete only unused older code; module assets and parameter tables are separate."""
        if not isinstance(protected_versions, list) or len(protected_versions) > 4096:
            raise ValueError("invalid protected module versions")
        protected = set()
        for item in protected_versions:
            if (
                not isinstance(item, dict)
                or set(item) != {"module_id", "version"}
                or not all(isinstance(v, str) for v in item.values())
            ):
                raise ValueError("invalid protected module version")
            protected.add((item["module_id"], item["version"]))
        with self.control_lock:
            installed = self.plugins.discover()
            newest = {}
            for record in installed:
                key = record["module_id"]
                newest[key] = max(newest.get(key, Version("0.0.0")), Version(record["version"]))
            # Include saved previews of inactive graphs, not only applied main snapshots.
            for entry in self.workspaces.list():
                for node in self.workspaces.load(entry["profile_id"])["graph"]["nodes"]:
                    if node.get("module_version"):
                        protected.add((node["type"], node["module_version"]))
            result = {"removed": [], "skipped": [], "failed": []}
            for record in installed:
                key, version = record["module_id"], record["version"]
                if Version(version) == newest[key]:
                    continue
                row = {"module_id": key, "version": version}
                reason = (
                    "active"
                    if record["active"]
                    else "referenced"
                    if (key, version) in protected
                    else "busy"
                    if any(j["state"] in {"queued", "running"} for j in self.jobs.list())
                    else "referenced"
                    if self._in_use(key, version)
                    else None
                )
                if reason:
                    result["skipped"].append({**row, "reason": reason})
                    continue
                try:
                    self.plugins.uninstall(key, version)
                    result["removed"].append(row)
                except (OSError, ValueError) as error:
                    result["failed"].append({**row, "reason": type(error).__name__})
            return result

    def module_environment(self, module_id, version=None):
        """Reuse passive dependency/resource checks; never contact providers or prepare models."""
        try:
            registration = self.registry.get(module_id, version)
        except ValueError:
            return {"ready": False, "reasons": ["unavailable"], "missing_dependencies": []}
        missing = self.plugins.dependencies(registration.manifest)
        if missing:
            return {"ready": False, "reasons": ["dependencies"], "missing_dependencies": missing}
        if not registration.setup:
            return {"ready": True, "reasons": [], "missing_dependencies": []}
        version = registration.manifest.document["module_version"]
        candidates = [
            p["settings"] for p in self.presets.list(module_id, version) if p.get("compatible")
        ] or [{}]
        reasons = set()
        for values in candidates:
            try:
                status = self.setup.status(
                    module_id, settings=values, version=version, ignore_configuration=True
                )
            except (OSError, KeyError, ValueError):
                reasons.add("configuration")
                continue
            if status["state"] == "ready":
                return {"ready": True, "reasons": [], "missing_dependencies": []}
            if status["state"] == "resources_required":
                reasons.add("resources")
            elif status["state"] in {"profile_required", "initialization_required"}:
                reasons.add("initialization")
            else:
                reasons.add("configuration")
        return {"ready": False, "reasons": sorted(reasons), "missing_dependencies": []}

    def module_packages(self, modules):
        states = {
            (m["manifest"]["module_id"], m["manifest"]["module_version"]): m["installation_hint"][
                "local"
            ]
            for m in modules
        }
        packages = []
        for package in self.plugins.discover():
            module_id, version = package["module_id"], package["version"]
            key = (module_id, version)
            environment = states.get(key) or self.module_environment(*key)
            row = {**package, "environment_readiness": environment}
            failure = self.plugins.restore_failures.get(key)
            if failure and "unavailable" in environment["reasons"]:
                manifest = failure["manifest"]
                source = package.get("source") or {}
                missing = failure["missing_dependencies"]
                if missing:
                    environment = {
                        **environment,
                        "reasons": ["dependencies", "unavailable"],
                        "missing_dependencies": missing,
                    }
                    row["environment_readiness"] = environment
                row["unavailable_module"] = {
                    "manifest": manifest
                    or {
                        "module_id": module_id,
                        "module_version": version,
                        "ports": {"inputs": [], "outputs": []},
                        "processing": {},
                    },
                    "publisher": source.get("owner", "unknow"),
                    "installation_hint": (
                        installation_hint(manifest)
                        if manifest
                        else {
                            "direct": None,
                            "framework_supported": True,
                            "framework": {"min": "?", "max_exclusive": "?"},
                            "repository_url": "https://github.com/" + source["repository"]
                            if source.get("repository")
                            else None,
                        }
                    )
                    | {"local": environment},
                    "settings_schema": {},
                    "actions": [],
                    "missing_dependencies": missing,
                    "unavailable": True,
                }
            packages.append(row)
        return packages

    def catalog(self):
        result = []
        packages = {(p["module_id"], p["version"]): p for p in self.plugins.discover()}
        # This shipped catalog is trusted framework data; package authors and ID
        # prefixes cannot grant the official publisher label.
        official = self.official._decode(
            Path(__file__).parents[1].joinpath("official-catalog.json").read_bytes()
        )
        official_items = {
            (p["module_id"], p["version"], p["sha256"]): p
            for p in official["modules"]
            if p.get("declaration") and official.get("repository_id") == 1418766723
        }
        builtin = {
            "core.delay",
            "core.gate",
            "core.merge",
            "core.volume",
            "org.obliviousmic.loudness",
        }
        for manifest in self.registry.describe():
            package = packages.get((manifest["module_id"], manifest["module_version"]), {})
            source = package.get("source", {})
            official_item = official_items.get(
                (manifest["module_id"], manifest["module_version"], package.get("bundle_sha256"))
            )
            trusted = manifest["module_id"] in builtin or official_item is not None
            registration = self.registry.get(manifest["module_id"])
            default = self.presets.ensure_default(manifest["module_id"])
            schema = registration.settings_schema
            actions = [a.describe() for a in registration.actions]
            environment = self.module_environment(manifest["module_id"], manifest["module_version"])
            result.append(
                {
                    "manifest": manifest,
                    "publisher": "ObliviousMic" if trusted else source.get("owner", "unknow"),
                    "installation_hint": installation_hint(
                        manifest,
                        official=trusted,
                        installation=official_installation(official_item)
                        if official_item
                        else None,
                    )
                    | {"local": environment},
                    "default_preset_id": default["preset_id"],
                    "settings_schema": schema,
                    "actions": actions,
                    "state": "installed",
                    "missing_dependencies": environment["missing_dependencies"],
                    "setup": registration.setup,
                    "readiness": self.setup.status(
                        manifest["module_id"],
                        None,
                        default["settings"],
                    )
                    if registration.setup
                    else None,
                }
            )
        return result

    def upload_path(self, file_id):
        with self.lock:
            return self.uploads[file_id]

    def register_upload(self, path):
        file_id = uuid.uuid4().hex
        with self.lock:
            self.uploads[file_id] = Path(path)
        return file_id

    def release_upload(self, file_id):
        with self.lock:
            path = self.uploads.pop(file_id, None)
        if path:
            path.unlink(missing_ok=True)

    def claim_endpoint_files(self, bindings):
        """Transfer uploaded file ownership to a live session, with shared-ID refs."""
        if not isinstance(bindings, dict) or any(
            not isinstance(key, str) or not isinstance(value, str)
            for key, value in bindings.items()
        ):
            raise ValueError("file inputs require endpoint-to-upload-ID bindings")
        plan = self.manager.compiled
        expected = (
            {node["id"] for node in plan.definition["nodes"] if node["type"] == "core.file_source"}
            if plan and hasattr(plan, "sources")
            else set()
        )
        if set(bindings) != expected:
            raise ValueError("bind every file source exactly")
        with self.lock:
            owned = {file_id: self.uploads[file_id] for file_id in set(bindings.values())}
            for file_id in owned:
                del self.uploads[file_id]
        references = dict(bindings)

        def release(endpoint=None):
            with self.lock:
                if endpoint is None:
                    references.clear()
                else:
                    references.pop(endpoint, None)
                remaining = set(references.values())
                for file_id in tuple(owned):
                    if file_id not in remaining:
                        owned[file_id].unlink(missing_ok=True)
                        del owned[file_id]

        paths = {key: owned[file_id] for key, file_id in bindings.items()}
        return paths, release

    def graph_transaction(
        self,
        definition,
        expected_revision,
        policy,
        expected_workspace=None,
        *,
        expected_preview=None,
    ):
        with self.control_lock:
            self.expect_workspace(expected_workspace)
            self.require_endpoint_devices_idle()
            manager = self.manager
            return self._graph_transaction(
                manager, definition, expected_revision, policy, expected_preview=expected_preview
            )

    def _graph_transaction(
        self, manager, definition, expected_revision, policy, *, expected_preview=None
    ):
        def check_preview():
            if expected_preview is None:
                return
            current = self.parameter_links.resolve(self.workspaces.load(self.active_profile))
            if (
                current["revision"] != expected_preview["revision"]
                or current["routes"] != expected_preview["routes"]
                or self._graph_content(current["graph"])
                != self._graph_content(expected_preview["graph"])
            ):
                raise PublicModuleError("preview_changed_during_apply")

        def run(ctx):
            ctx.progress(0.1, "validating")
            with self.control_lock, self.presets.lock:
                check_preview()
                canonical = self.presets.resolve_graph(definition)
                snapshot_context = {
                    "settings": {
                        n["id"]: copy.deepcopy(n.get("settings", {})) for n in canonical["nodes"]
                    },
                    "routes": self.workspaces.load(self.active_profile)["routes"],
                }
                resolved = self.setup.graph(canonical, None)
            tx = manager.stage(
                resolved,
                expected_revision=expected_revision,
                policy=policy,
                snapshot_context=snapshot_context,
            )

            def idle():
                host = self.devices
                return host is None or (
                    host.state not in {"running", "starting", "stopping"}
                    and not (host.worker and host.worker.is_alive())
                )

            try:
                ctx.checkpoint()
                if tx.state == "READY":
                    ctx.progress(0.8, "prepared")
                    with self.control_lock, self.presets.lock:
                        check_preview()
                        ctx.commit(lambda: manager.request_commit(tx.id, idle=idle()))
                while tx.state in {"COMMIT_REQUESTED", "SWITCHING", "VERIFYING"}:
                    if idle():
                        manager.finish_idle_transaction(tx.id)
                    else:
                        ctx.progress(0.9, "verifying")
                        sleep(0.02)
                if tx.state != "COMMITTED":
                    raise JobFailed(tx.error_code or "graph_apply_failed", tx.report())
            except Exception:
                if tx.state == "READY":
                    manager.cancel(tx.id)
                raise
            return tx.report()

        return self.jobs.submit("graph_transaction", run)

    def require_endpoint_devices_idle(self):
        host = self.endpoint_devices
        if host and (
            host.state in {"running", "starting", "stopping"}
            or host.worker
            and host.worker.is_alive()
            or host.cleanup_pending
        ):
            raise ValueError("stop named endpoints before changing the graph or configuration")
        if any(
            job["state"] in {"queued", "running"}
            and job.get("kind") in {"endpoint_device_start", "endpoint_device_stop"}
            for job in self.jobs.list()
        ):
            raise ValueError("wait for the pending named device operation")

    @property
    def requires_named_device_controls(self):
        plan = self.manager.compiled
        return bool(
            plan
            and hasattr(plan, "sources")
            and (
                len(plan.sources) != 1
                or len(plan.sinks) != 1
                or any(
                    n["type"]
                    in {
                        "core.capture",
                        "core.app_capture",
                        "core.soundboard",
                        "core.device_sink",
                        "core.file_source",
                        "core.file_sink",
                        "core.text_source",
                        "core.text_sink",
                        "core.metadata_source",
                        "core.metadata_sink",
                    }
                    for n in plan.definition["nodes"]
                )
                or any(
                    node.registration.manifest.processing.get("maximum_output_frames", 0) > 65536
                    for node in plan.nodes
                )
            )
        )

    def require_legacy_device_graph(self):
        if self.requires_named_device_controls:
            raise ValueError("use named endpoint device controls for this graph")

    def offline(self, file_id, definition, format="wav", expected_workspace=None):
        with self.control_lock:
            self.expect_workspace(expected_workspace)
            return self._offline(self.manager, file_id, definition, format)

    def _offline(self, manager, file_id, definition, format):
        definition = self.setup.graph(definition, None)
        if format not in {"wav", "flac"}:
            raise ValueError("unsupported offline output format")
        source = self.upload_path(file_id)

        def run(ctx):
            output_id = uuid.uuid4().hex
            folder = contained(self.root, "state", "jobs", output_id)
            folder.mkdir(parents=True)
            output = folder / ("processed." + format)
            try:
                ctx.progress(0.1, "processing")
                ctx.checkpoint()
                report = process_file(
                    source,
                    output,
                    definition,
                    self.registry,
                    graph_runtime_v1=True,
                    on_progress=lambda value, phase: ctx.progress(0.1 + 0.8 * value, phase),
                    capabilities=manager.capabilities,
                )
                ctx.checkpoint()

                def publish():
                    with self.lock:
                        self.downloads[output_id] = output
                        self.downloads[output_id + "-report"] = Path(
                            str(output) + ".processing.json"
                        )
                    return {
                        "output_id": output_id,
                        "report_id": output_id + "-report",
                        "frames": report["output"]["frames"],
                        "format": report["output"]["format"],
                        "container": format,
                        "graph_hash": report["compiled_graph"]["hash"],
                    }

                return ctx.commit(publish)
            except Exception:
                shutil.rmtree(folder)
                raise
            finally:
                self.release_upload(file_id)

        return self.jobs.submit("offline", run)

    def offline_endpoints(self, definition, inputs, format="wav", expected_workspace=None):
        with self.control_lock:
            self.expect_workspace(expected_workspace)
            definition = self.setup.graph(definition, None)
            if format not in {"wav", "flac"} or not isinstance(inputs, dict):
                raise ValueError("invalid named offline inputs/container")
            if len(inputs) > 256:
                raise ValueError("too many source bindings")
            text, file_ids = {}, {}
            for key, binding in inputs.items():
                if not isinstance(binding, dict):
                    raise ValueError("invalid source binding")
                if set(binding) == {"file_id"} and isinstance(binding["file_id"], str):
                    file_ids[key] = binding["file_id"]
                elif set(binding) <= {"text", "language"} and "text" in binding:
                    text[key] = [
                        TextSegment(
                            uuid.uuid4().hex,
                            binding["text"],
                            Fraction(0),
                            Fraction(0),
                            language=binding.get("language", "auto"),
                        )
                    ]
                else:
                    raise ValueError("bind a source to an upload ID or text and language")
            output_types = {
                n["id"]: "audio" if n["type"] in AUDIO_SINKS else "data"
                for n in definition["nodes"]
                if n["type"] in AUDIO_SINKS | DATA_SINKS
            }
            if not output_types:
                raise ValueError("named offline graph needs an output endpoint")
            with self.lock:
                # Claim uploads for this job. A concurrent DELETE or another job
                # cannot remove a file while it is being processed.
                owned = {file_id: self.uploads[file_id] for file_id in set(file_ids.values())}
                for file_id in owned:
                    del self.uploads[file_id]
            manager = self.manager

            def release(_future=None):
                for path in owned.values():
                    path.unlink(missing_ok=True)

            def run(ctx):
                bundle_id = uuid.uuid4().hex
                folder = contained(self.root, "state", "jobs", bundle_id)
                folder.mkdir(parents=True)
                descriptors = [
                    {
                        "endpoint": key,
                        "output_id": uuid.uuid4().hex,
                        "container": format if kind == "audio" else "jsonl",
                    }
                    for key, kind in output_types.items()
                ]
                destinations = {
                    item["endpoint"]: contained(folder, item["output_id"] + "." + item["container"])
                    for item in descriptors
                }
                report_id = uuid.uuid4().hex
                report_path = contained(folder, report_id + ".json")
                try:
                    report = process_endpoint_files(
                        definition,
                        self.registry,
                        audio_inputs={key: owned[file_id] for key, file_id in file_ids.items()},
                        text_inputs=text,
                        outputs=destinations,
                        report_path=report_path,
                        capabilities=manager.capabilities,
                        on_progress=lambda value, phase: ctx.progress(0.1 + 0.8 * value, phase),
                    )
                    ctx.checkpoint()

                    def publish():
                        with self.lock:
                            for item in descriptors:
                                self.downloads[item["output_id"]] = destinations[item["endpoint"]]
                            self.downloads[report_id] = report_path
                        return {
                            "bundle_id": bundle_id,
                            "outputs": descriptors,
                            "report_id": report_id,
                            "graph_hash": report["compiled_graph"]["hash"],
                        }

                    return ctx.commit(publish)
                except Exception:
                    shutil.rmtree(folder)
                    raise
                finally:
                    release()

            try:
                job = self.jobs.submit("offline_endpoints", run)
            except Exception:
                with self.lock:
                    self.uploads.update(owned)
                raise

            # Also release uploads if the job was cancelled before its operation ran.
            self.jobs.futures[job["job_id"]].add_done_callback(release)
            return job

    def _audio(self, file_id):
        path = self.upload_path(file_id)
        info = sf.info(path)
        if info.format not in {"WAV", "WAVEX", "FLAC"} or info.duration > 120:
            raise ValueError("enrollment accepts WAV/FLAC up to 120 seconds")
        samples, rate = sf.read(path, dtype="float32", always_2d=True)
        mono = np.ascontiguousarray(samples[:, 0])
        if not np.isfinite(mono).all() or np.max(np.abs(mono), initial=0) > 1:
            raise ValueError("invalid enrollment PCM")
        return soxr.resample(mono, rate, 16000, quality="HQ") if rate != 16000 else mono

    def module_action(self, module_id, action, args, expected_workspace=None):
        with self.control_lock:
            self.expect_workspace(expected_workspace)
            return self._module_action(self.manager, module_id, action, args)

    def _module_action(self, manager, module_id, action, args):
        from obliviousmic.sdk.actions import ActionContext
        from obliviousmic.sdk.manifest import validate

        declaration = next(
            (a for a in self.registry.get(module_id).actions if a.name == action), None
        )
        if declaration is None:
            raise KeyError(action)
        properties = declaration.settings_schema.get("properties", {})
        values = {key: prop["default"] for key, prop in properties.items() if "default" in prop}
        values.update(self.setup.fill(self.registry.get(module_id), args, None, action=action))
        validate(values, declaration.settings_schema, "action")
        if values.get("profile_id"):
            manager.profiles.get(values["profile_id"])
        if values.get("file_id"):
            self.upload_path(values["file_id"])

        def run(job):
            folder = contained(self.root, "state", "jobs", uuid.uuid4().hex)
            folder.mkdir(parents=True)

            def write_artifact(*args, **kwargs):
                kwargs["producer_module_id"] = module_id
                kwargs["module_version"] = self.registry.get(module_id).manifest.document[
                    "module_version"
                ]
                return manager.profiles.add_artifact(*args, **kwargs)

            available = {
                "audio.read": self._audio,
                "asset.read": manager.assets.resolve,
                "profile.read": manager.profiles.artifact,
                "profile.write": write_artifact,
                "resource.acquire": manager.pool.acquire_session,
                "service.acquire": manager.services.acquire,
            }
            try:
                context = ActionContext(
                    module_id, job, folder, {key: available[key] for key in declaration.permissions}
                )
                return declaration.handler(context, values)
            finally:
                if values.get("file_id"):
                    self.release_upload(values["file_id"])
                shutil.rmtree(folder, ignore_errors=True)

        return self.jobs.submit(action, run)

    def save_draft(self, graph):
        with self.control_lock:
            config = self.workspaces.load(self.active_profile)
            return self.workspaces.save(
                self.active_profile, {"graph": graph}, expected_revision=config["revision"]
            )

    def close(self):
        self.soundboard_picker.close()
        self.hotkey_recordings.close()
        if self.endpoint_devices:
            self.endpoint_devices.stop()
            if self.endpoint_devices.worker and self.endpoint_devices.worker.is_alive():
                raise RuntimeError("cannot dispose graph while named audio worker is stopping")
        if self.devices:
            self.devices.stop()
            if self.devices.worker and self.devices.worker.is_alive():
                raise RuntimeError("cannot dispose graph while audio worker is still stopping")
        self.jobs.close()
        self.manager.close()

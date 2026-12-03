"""Discover/install/version trusted local Python bundles; never an OS sandbox."""

import copy
import importlib
import json
import os
import re
import shutil
import sys
import tempfile
import types
import uuid
import zipfile
from contextlib import nullcontext
from pathlib import Path
from threading import RLock

from .catalog import OFFICIAL_MODULE_IDS, OFFICIAL_REPOSITORY_ID
from .jobs import JobFailed
from .module_dependencies import WHEELHOUSE, prepare_dependencies
from .module_environment import (
    bundled_interpreter,
    check_bundled_environment,
    installed_versions,
    missing_dependencies,
    require_python,
    requirements,
    unmet,
    worker_entry,
)
from .package_declaration import bundled_python, compatibility, read_declaration
from .package_resources import MAX_BUNDLE_BYTES, import_resources, verified_resources
from .sdk import Manifest, ModuleRegistration
from .sdk.actions import ModuleAction
from .storage import atomic_json, contained, digest_file, identifier


def extract_bundle(archive, destination, *, max_bytes=MAX_BUNDLE_BYTES, max_members=2048):
    with zipfile.ZipFile(archive) as bundle:
        members = bundle.infolist()
        if len(members) > max_members or sum(m.file_size for m in members) > max_bytes:
            raise ValueError("bundle exceeds resource limit")
        names = set()
        for member in members:
            if member.filename in names:
                raise ValueError("duplicate bundle member")
            names.add(member.filename)
            if (
                member.filename.startswith(("/", "\\"))
                or "\\" in member.filename
                or ":" in member.filename
                or ".." in member.filename.split("/")
            ):
                raise ValueError("invalid bundle path")
            if (member.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError("bundle symlinks are forbidden")
            path = contained(destination, member.filename)
            if member.is_dir():
                path.mkdir(parents=True, exist_ok=True)
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(member) as source, path.open("xb") as target:
                shutil.copyfileobj(source, target)


class PluginManager:
    def __init__(self, root, registry, in_use=None):
        self.root = Path(root).resolve()
        self.folder = contained(self.root, "plugins-data")
        self.registry = registry
        self.lock = RLock()
        self.in_use = in_use or (lambda *_: False)
        self.index = contained(self.folder, "installed.json")
        self.installed = json.loads(self.index.read_text("utf-8")) if self.index.exists() else []
        self.restore_failures = {}

    def dependencies(self, manifest):
        document = manifest.document
        if bundled_python(document):
            # Registration already probed this interpreter. Keep readiness passive.
            return []
        folder = contained(self.folder, manifest.module_id, document["module_version"])
        required = requirements(document, folder if folder.is_dir() else None)
        return list(map(str, unmet(required, installed_versions(req.name for req in required))))

    def require_dependencies(self, declaration):
        """Check the host before download when an archive cannot supply its environment."""
        manifest = (
            declaration
            if isinstance(declaration, Manifest)
            else Manifest({k: v for k, v in declaration.items() if k != "distribution"})
        )
        document = manifest.document
        if bundled_python(document):
            return
        require_python(document)
        if "requirements" not in document and (missing := self.dependencies(manifest)):
            raise missing_dependencies(document, missing)

    def _check_environment(self, folder, description):
        document = description.document
        if bundled_python(document):
            if not compatibility(document, check_framework=False):
                raise ValueError("bundled Python is incompatible with this platform")
            check_bundled_environment(folder, document, requirements(document, folder))
        else:
            require_python(document)
            if missing := self.dependencies(description):
                raise missing_dependencies(document, missing)

    def _load(self, folder, description):
        if description.document["runtime"]["kind"] != "python":
            return self._load_foreign(folder, description)
        module, entry = description.document["runtime"]["entrypoint"].split(":")
        if not re.fullmatch(r"[A-Za-z_]\w*(\.[A-Za-z_]\w*)*", module) or not re.fullmatch(
            r"[A-Za-z_]\w*", entry
        ):
            raise ValueError("entrypoint must be a local Python module:class")
        # Every load owns a namespace: reinstalling the same manifest/version must
        # execute the newly verified code, not a cached module from another data root.
        namespace = "obmic_plugin_" + uuid.uuid4().hex
        package = types.ModuleType(namespace)
        package.__path__ = [str(folder)]
        sys.modules[namespace] = package
        runtime = importlib.import_module(namespace + "." + module)
        factory = getattr(runtime, entry)
        config = json.loads(
            contained(folder, description.document["settings_schema"]).read_text("utf-8")
        )
        action_file = contained(folder, description.document["actions_schema"])
        action_doc = json.loads(action_file.read_text("utf-8"))
        actions = []
        for name, declaration in action_doc.get("actions", {}).items():
            if not re.fullmatch(r"[A-Za-z_]\w*", name):
                raise ValueError("invalid action name")
            handler = getattr(runtime, declaration["handler"])
            if not callable(handler):
                raise ValueError("invalid action handler")
            permissions = tuple(declaration.get("permissions", ()))
            if set(permissions) - {
                "audio.read",
                "asset.read",
                "profile.read",
                "profile.write",
                "resource.acquire",
                "service.acquire",
            }:
                raise ValueError("unsupported action capability")
            actions.append(
                ModuleAction(
                    name, declaration["label"], declaration["settings_schema"], permissions, handler
                )
            )
        setup_file = contained(folder, description.document.get("setup", "setup.json"))
        resources_file = contained(
            folder, description.document.get("resource_declaration", "resources.json")
        )
        settings_validator = getattr(factory, "validate_settings", None)
        if settings_validator is not None and not callable(settings_validator):
            raise ValueError("invalid settings validator")
        registration = ModuleRegistration(
            description,
            config,
            factory,
            settings_validator=settings_validator,
            actions=actions,
            setup=json.loads(setup_file.read_text("utf-8")) if setup_file.exists() else {},
            resources=json.loads(resources_file.read_text("utf-8"))["assets"]
            if resources_file.exists()
            else [],
        )
        instance = factory()
        try:
            if Manifest(instance.describe()).document != description.document:
                raise ValueError("plugin describe does not match manifest")
            for name in (
                "prepare",
                "start",
                "process",
                "update_parameters",
                "report_latency",
                "flush",
                "reset",
                "stop",
                "dispose",
            ):
                if not callable(getattr(instance, name, None)):
                    raise ValueError("plugin missing lifecycle method")
        finally:
            if callable(getattr(instance, "dispose", None)):
                instance.dispose()
        return registration

    def _load_foreign(self, folder, description):
        from .adapters.native import NativeModule
        from .adapters.process import ProcessModule, python_worker_command

        document = description.document
        runtime = document["runtime"]
        settings = json.loads(contained(folder, document["settings_schema"]).read_text("utf-8"))
        actions = json.loads(contained(folder, document["actions_schema"]).read_text("utf-8"))
        if actions.get("actions"):
            raise ValueError("native/process v1 actions require a separate Python control module")
        capacity = runtime.get("max_samples", 1048576)
        if runtime["kind"] == "native":
            library = contained(folder, runtime["entrypoint"])
            if not library.is_file() or library.suffix not in {".dll", ".so", ".dylib"}:
                raise ValueError("native entrypoint must name a packaged shared library")

            def factory():
                return NativeModule(library, document, max_samples=capacity)
        else:
            if runtime.get("worker", "python") == "python":
                entrypoint = runtime["entrypoint"]
                worker_entry(folder, entrypoint)
                executable = (
                    bundled_interpreter(folder, document) if bundled_python(document) else None
                )
                command = python_worker_command(folder, entrypoint, executable)
            else:
                executable = contained(folder, runtime["entrypoint"])
                if not executable.is_file():
                    raise ValueError("external worker executable is missing")
                command = [str(executable), *runtime.get("args", [])]

            def factory():
                return ProcessModule(
                    command,
                    timeout=runtime.get("timeout_seconds", 2),
                    max_samples=capacity,
                    startup_timeout=10 if bundled_python(document) else None,
                )

        registration = ModuleRegistration(description, settings, factory)
        instance = factory()
        try:
            if Manifest(instance.describe()).document != document:
                raise ValueError("plugin describe does not match manifest")
        finally:
            instance.dispose()
        return registration

    def install(
        self, archive, *, trusted=False, official=False, source=None, prepare=None, job=None
    ):
        if not trusted:
            raise ValueError("explicit trusted module code approval is required")
        self.folder.mkdir(parents=True, exist_ok=True)
        stage = Path(tempfile.mkdtemp(prefix=".install-", dir=self.folder))
        try:
            extract_bundle(archive, stage, max_members=16_384)
            description = Manifest(read_declaration(stage, "module"))
            doc = description.document
            if not compatibility(doc, check_framework=False):
                raise ValueError(
                    "package is incompatible with this framework, system or architecture"
                )
            if description.module_id.startswith("core.") or (
                description.module_id.startswith("org.obliviousmic.")
                and not (
                    official
                    and (
                        description.module_id in OFFICIAL_MODULE_IDS
                        or source
                        and source.get("repository_id") == OFFICIAL_REPOSITORY_ID
                    )
                )
            ):
                raise ValueError("built-in module namespace is reserved")
            resources = verified_resources(stage, doc.get("resource_declaration", "resources.json"))
            model_files = {item["bundled_path"] for item in resources}
            runtime = doc["runtime"]
            bundled = bundled_python(doc)
            automatic = not bundled and "requirements" in doc
            executable = None
            environment = None
            if bundled:
                executable = bundled_interpreter(stage, doc)
                environment = contained(worker_entry(stage, runtime["entrypoint"]), ".venv")
            elif runtime["kind"] == "process" and runtime.get("worker") == "external":
                executable = contained(stage, runtime["entrypoint"])
            if executable is not None:
                if not executable.is_file():
                    raise ValueError("external worker executable is missing")
                if os.name != "nt":
                    executable.chmod(0o700)
            for file in stage.rglob("*"):
                relative = file.relative_to(stage).as_posix()
                if (
                    file == executable
                    or environment is not None
                    and environment in file.parents
                    or automatic
                    and relative.startswith(WHEELHOUSE + "/")
                ):
                    continue
                if file.is_file() and relative.startswith("models/"):
                    if relative not in model_files:
                        raise ValueError("undeclared model payload")
                    continue
                if (
                    file.is_file()
                    and not (
                        relative.startswith("assets/")
                        and file.suffix in {".png", ".jpg", ".jpeg", ".webp"}
                    )
                    and file.suffix
                    not in {".py", ".json", ".md", ".txt", ".dll", ".so", ".dylib", ".exe"}
                    and file.name not in {"LICENSE", "NOTICE"}
                ):
                    raise ValueError("bundle contains an undeclared code/config or model file")
            self.require_dependencies(description)
            bundle_digest = digest_file(archive)
            wheelhouse = stage / WHEELHOUSE
            with (
                prepare_dependencies(wheelhouse, requirements(doc, stage), job)
                if automatic
                else nullcontext(lambda: None)
            ) as publish_dependencies:
                if automatic and wheelhouse.exists():
                    shutil.rmtree(wheelhouse)

                def publish():
                    return self._install_staged(
                        stage,
                        description,
                        resources,
                        bundle_digest,
                        source,
                        prepare,
                        publish_dependencies,
                    )

                return job.commit(publish) if job is not None else publish()
        finally:
            if stage.exists():
                shutil.rmtree(stage)

    def _install_staged(
        self,
        stage,
        description,
        resources,
        bundle_digest,
        source,
        prepare,
        publish_dependencies,
    ):
        module_id = description.module_id
        version = description.document["module_version"]
        destination = contained(self.folder, identifier(module_id), version)
        with self.lock:
            if destination.exists():
                raise FileExistsError("plugin version already installed")
            destination.parent.mkdir(parents=True, exist_ok=True)
            os.rename(stage, destination)
            try:
                publish_dependencies()
                self._check_environment(destination, description)
                registration = self._load(destination, description)
                import_resources(self.root, destination, resources)
                if prepare is not None:
                    prepare(registration)
                record = {
                    "module_id": module_id,
                    "version": version,
                    "trusted": True,
                    "bundle_sha256": bundle_digest,
                    "active": True,
                    "bundled_assets": [item["sha256"] for item in resources],
                    "file_hashes": {
                        p.relative_to(destination).as_posix(): digest_file(p)
                        for p in destination.rglob("*")
                        if p.is_file() and "__pycache__" not in p.parts
                    },
                }
                if source is not None:
                    record["source"] = copy.deepcopy(source)
                updated = copy.deepcopy(self.installed)
                for old in updated:
                    if old["module_id"] == module_id:
                        old["active"] = False
                updated.append(record)
                # Publish the registry entry only after its resources and index are ready.
                self.registry.register(
                    registration, persist=lambda: atomic_json(self.index, updated)
                )
                self.installed = updated
                return record
            except Exception:
                shutil.rmtree(destination)
                raise

    def discover(self):
        with self.lock:
            return [dict(record) for record in self.installed]

    def restore(self):
        errors = []
        self.restore_failures.clear()
        for record in self.installed:
            description = None
            try:
                folder = contained(self.folder, record["module_id"], record["version"])
                for relative, expected in record.get("file_hashes", {}).items():
                    if digest_file(contained(folder, relative)) != expected:
                        raise ValueError("installed plugin content hash mismatch")
                description = Manifest(read_declaration(folder, "module"))
                self._check_environment(folder, description)
                self.registry.register(self._load(folder, description), activate=record["active"])
            except Exception as exc:
                module_id, version = record["module_id"], record["version"]
                self.restore_failures[(module_id, version)] = {
                    "manifest": description.document if description else None,
                    "missing_dependencies": exc.result["missing_dependencies"]
                    if isinstance(exc, JobFailed) and exc.code == "module_dependencies_missing"
                    else [],
                }
                errors.append({"module_id": module_id, "error": type(exc).__name__})
        return errors

    def activate(self, module_id, version):
        with self.lock:
            self.registry.get(module_id, version)
            if not any(
                r["module_id"] == module_id and r["version"] == version for r in self.installed
            ):
                raise ValueError("version is not installed as a bundle")
            updated = copy.deepcopy(self.installed)
            for record in updated:
                if record["module_id"] == module_id:
                    record["active"] = record["version"] == version
            atomic_json(self.index, updated)
            self.registry.activate(module_id, version)
            self.installed = updated

    def uninstall(self, module_id, version=None):
        with self.lock:
            records = [
                r
                for r in self.installed
                if r["module_id"] == module_id and (version is None or r["version"] == version)
            ]
            if not records:
                raise ValueError("module version is not installed as a bundle")
            if (
                version is not None
                and sum(r["module_id"] == module_id for r in self.installed) <= 1
            ):
                raise ValueError("module_last_version")
            if any(self.in_use(module_id, r["version"]) for r in records):
                raise ValueError("module version is used by active/prepared/LKG graph")
            updated = copy.deepcopy([r for r in self.installed if r not in records])
            remaining = [r for r in updated if r["module_id"] == module_id]
            if any(r["active"] for r in records) and remaining:
                chosen = max(remaining, key=lambda r: tuple(map(int, r["version"].split("."))))
                chosen["active"] = True
            # Stage only for the index transaction, then delete permanently.
            # Index failures can restore code without leaving an uninstall backup.
            stage = contained(
                self.folder, Path(tempfile.mkdtemp(prefix=".uninstall-", dir=self.folder)).name
            )
            moved = []
            try:
                for record in records:
                    folder = contained(
                        self.folder, identifier(module_id), identifier(record["version"])
                    )
                    removed = contained(stage, identifier(record["version"]))
                    os.rename(folder, removed)
                    moved.append((folder, removed))
                atomic_json(self.index, updated)
            except Exception:
                for folder, removed in reversed(moved):
                    os.rename(removed, folder)
                stage.rmdir()
                raise
            for record in records:
                try:
                    self.registry.get(module_id, record["version"])
                except ValueError:  # A corrupt installed bundle may have failed restore.
                    continue
                self.registry.remove(module_id, record["version"])
            self.installed = updated
            shutil.rmtree(contained(self.folder, stage.name))
            return [r["version"] for r in records]

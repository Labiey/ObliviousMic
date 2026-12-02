"""Declarative resource binding and first-use state; no model-specific algorithms."""

import copy
import hashlib
import json
import shutil
import tempfile
import urllib.request
import zipfile
from contextlib import ExitStack, contextmanager, nullcontext
from pathlib import Path
from threading import RLock
from urllib.parse import urlparse

from .downloads import open_download
from .graph.endpoints import ENDPOINT_TYPES
from .package_declaration import DECLARATIONS, validate_declaration
from .presets import PresetStore
from .sdk.errors import PublicModuleError
from .sdk.manifest import schema, validate
from .storage import atomic_json, contained

MAX_RESOURCE_BYTES = 2 * 1024 * 1024 * 1024


def matches_conditions(conditions, settings):
    # JSON booleans must not compare equal to numeric 0/1.
    return all(
        any(
            (type(settings.get(key)) is bool) == (type(value) is bool)
            and settings.get(key) == value
            for value in values
        )
        for key, values in conditions.items()
    )


class ModuleSetup:
    def __init__(self, root, registry, assets, profiles, opener=open_download):
        self.root, self.registry, self.assets, self.profiles = root, registry, assets, profiles
        self.opener = opener
        self.lock = RLock()
        self.verified_assets = {}
        self.verified_artifacts = {}
        self.path = contained(root, "state", "module-resources.json")

    def bindings(self):
        import json

        return json.loads(self.path.read_text("utf-8")) if self.path.exists() else {}

    def resource(self, registration, role):
        item = next((x for x in registration.resources if x["id"] == role), None)
        if not item:
            raise ValueError("unknown module resource role")
        return self._resource(registration.manifest.module_id, item)

    def _resource(self, module_id, item):
        digest = self.bindings().get(module_id, {}).get(item["id"]) or item.get("sha256")
        if not digest:
            return None
        try:
            with self.lock:
                cached = self.verified_assets.get(digest)
            if cached:
                path, signature = cached
                stat = path.stat()
                if (stat.st_size, stat.st_mtime_ns) == signature:
                    return digest
            # Hashing a large model must not hold up unrelated resource lookups.
            path = Path(self.assets.resolve(digest))
            stat = path.stat()
            with self.lock:
                self.verified_assets[digest] = (path, (stat.st_size, stat.st_mtime_ns))
            return digest
        except (OSError, ValueError):
            return None

    def bind(self, module_id, role, asset_id):
        return self._bind(self.registry.get(module_id), role, asset_id)

    def _bind(self, registration, role, asset_id):
        if not any(x["id"] == role for x in registration.resources):
            raise ValueError("unknown module resource role")
        self.assets.resolve(asset_id)
        with self.lock:
            data = self.bindings()
            data.setdefault(registration.manifest.module_id, {})[role] = asset_id
            atomic_json(self.path, data)
        return asset_id

    def _profile_artifact(self, profile_id, module_id, kind):
        record = self.profiles.get(profile_id)
        artifact = record["modules"][module_id][kind]
        if (
            artifact["module_id"] != module_id
            or artifact["artifact_kind"] != kind
            or artifact["profile_id"] != profile_id
        ):
            raise ValueError("private artifact owner/kind mismatch")
        path = self.profiles.artifact_path(artifact)
        stat = path.stat()
        signature = (
            record["updated_at"],
            artifact["sha256"],
            path,
            stat.st_size,
            stat.st_mtime_ns,
        )
        key = (profile_id, module_id, kind)
        with self.lock:
            if self.verified_artifacts.get(key) != signature:
                self.profiles.artifact(profile_id, kind, module_id)
                self.verified_artifacts[key] = signature
        return artifact, record.get("archive_names", {}).get(module_id, record["name"])

    def asset_options(self, module_id, profile_id=None, *, action=None, version=None, shared=False):
        """Offer verified assets for each declared role, never the global cache.

        Resource-bound fields use that resource only. Runtime fields without a
        resource binding use the selected profile's declared initialized artifacts.
        Initialization action fields cannot fall back to runtime artifacts.
        """
        registration = self.registry.get(module_id, version)
        if profile_id:
            self.profiles.get(profile_id)
        if action:
            declaration = next((a for a in registration.actions if a.name == action), None)
            if declaration is None:
                raise ValueError("unknown module action")
            schema = declaration.settings_schema
            rules = registration.setup.get("action_bindings", {}).get(action, {})
        else:
            schema = registration.settings_schema
            rules = registration.setup.get("settings_bindings", {})
        fields = {}
        for key, prop in schema.get("properties", {}).items():
            if prop.get("format") != "asset_id":
                continue
            choices = fields[key] = []
            rule = rules.get(key, {})
            if rule.get("source") == "resource":
                resource = next(
                    (r for r in registration.resources if r["id"] == rule.get("id")), None
                )
                if resource is None:
                    continue
                digest = self.resource(registration, rule["id"])
                if digest:
                    try:
                        path = self.assets.metadata_path(digest)
                        metadata = json.loads(path.read_text("utf-8"))
                    except (OSError, ValueError):
                        continue
                    if (
                        metadata.get("private") is not False
                        or metadata.get("module_id") != resource["module_id"]
                        or metadata.get("source_model_id") != resource["source_model_id"]
                        or metadata.get("asset_format", "onnx") != resource.get("format", "onnx")
                        or (resource.get("sha256") and digest != resource["sha256"])
                    ):
                        continue
                    choices.append(
                        {
                            "sha256": digest,
                            "module_id": resource["module_id"],
                            "source_model_id": resource["source_model_id"],
                            "resource_id": resource["id"],
                        }
                    )
            elif not action and (profile_id or shared):
                owners = (
                    [p["owner_id"] for p in self.initialized_resources(module_id, version)]
                    if shared
                    else [profile_id]
                )
                for owner in owners:
                    for kind in registration.setup.get("artifacts", []):
                        try:
                            artifact, name = self._profile_artifact(owner, module_id, kind)
                        except (OSError, KeyError, ValueError, StopIteration):
                            continue
                        choices.append(
                            {
                                "sha256": artifact["sha256"],
                                "module_id": module_id,
                                "source_model_id": artifact["source_model_id"],
                                "artifact_kind": kind,
                                "profile_id": owner,
                                "profile_name": name,
                            }
                        )
                fields[key] = choices = list({p["sha256"]: p for p in choices}.values())
            if "enum" in prop:
                fields[key] = [choice for choice in choices if choice["sha256"] in prop["enum"]]
        return {"fields": fields}

    def initialized_resources(self, module_id, version=None):
        return [r for r in self.model_archives(module_id, version) if r["ready"]]

    def model_archives(self, module_id, version=None):
        """Module-owned archives across versions, including new uninitialized ones.

        Auxiliary artifacts produced for another module stay associated with
        their owner. Explicit table references can share the same identity.
        """
        registration = self.registry.get(module_id, version)
        kinds = list(
            dict.fromkeys(
                registration.setup.get("artifacts", [])
                + [
                    kind
                    for rule in registration.setup.get("requirements", [])
                    for kind in rule.get("artifacts", [])
                ]
            )
        )
        if not kinds:
            return []
        owners = {}
        for table in PresetStore(self.root, self.registry).records():
            owner = table["settings"].get("profile_id")
            if owner:
                owners.setdefault(owner, set()).add(table["module_id"])
        result = []
        for record in self.profiles.list():
            if record.get("status") == "invalid":
                continue
            owner = record["profile_id"]
            full = self.profiles.get(owner)
            if module_id in full.get("deleted_archive_modules", []):
                continue
            linked = owners.get(owner, set())
            primary = full.get("archive_module_id")
            artifacts_for_module = full["modules"].get(module_id, {})
            producers = {
                a["producer_module_id"]
                for a in artifacts_for_module.values()
                if a.get("producer_module_id")
            }
            explicit = primary == module_id or module_id in linked
            if not explicit and (primary or linked or (producers and module_id not in producers)):
                continue
            artifacts = {}
            for kind in kinds:
                try:
                    artifact, _ = self._profile_artifact(owner, module_id, kind)
                    artifacts[kind] = artifact["sha256"]
                except (OSError, ValueError, KeyError):
                    continue
            ready = all(kind in artifacts for kind in kinds)
            if explicit or ready:
                result.append(
                    {
                        "owner_id": record["profile_id"],
                        "name": full.get("archive_names", {}).get(module_id, record["name"]),
                        "artifacts": artifacts,
                        "ready": ready,
                    }
                )
        return result

    def fill(self, registration, values, profile_id, *, action=None):
        result = copy.deepcopy(values)
        rules = (
            registration.setup.get("action_bindings", {}).get(action, {})
            if action
            else registration.setup.get("settings_bindings", {})
        )
        for key, rule in rules.items():
            if result.get(key):
                continue
            if rule["source"] == "profile" and profile_id:
                result[key] = profile_id
            elif rule["source"] == "resource":
                digest = self.resource(registration, rule["id"])
                if digest:
                    result[key] = digest
        return result

    def graph(self, definition, profile_id):
        result = PresetStore(self.root, self.registry).resolve_graph(definition)
        for node in result["nodes"]:
            if node["type"] in ENDPOINT_TYPES:
                continue
            registration = self.registry.get(node["type"], node.get("module_version"))
            if registration.setup:
                node["settings"] = self.fill(registration, node.get("settings", {}), profile_id)
                values = node["settings"]
                if values.get("model_asset") and registration.setup.get("artifacts"):
                    # A runtime override must be an initialized artifact belonging
                    # to this identity, never the public separation template.
                    options = self.asset_options(
                        node["type"], values.get("profile_id"), version=node.get("module_version")
                    )["fields"].get("model_asset", [])
                    if values["model_asset"] not in {option["sha256"] for option in options}:
                        raise PublicModuleError("private_model_asset_unavailable")
        return result

    def status(
        self, module_id, profile_id=None, settings=None, *, version=None, ignore_configuration=False
    ):
        return self._status(
            self.registry.get(module_id, version),
            profile_id,
            settings,
            ignore_configuration=ignore_configuration,
        )

    def _status(self, registration, profile_id=None, settings=None, *, ignore_configuration=False):
        values = registration.settings(settings or {})
        profile_id = values.get("profile_id") or profile_id
        setup = registration.setup
        artifacts = list(setup.get("artifacts", []))
        profile_required = setup.get("profile_required", False)
        required_settings = []
        for rule in setup.get("requirements", []):
            if matches_conditions(rule["when"], values):
                profile_required |= rule.get("profile_required", False)
                artifacts.extend(rule.get("artifacts", []))
                required_settings.extend(rule.get("settings_required", []))
        artifacts = list(dict.fromkeys(artifacts))
        missing_settings = [
            key
            for key in dict.fromkeys(required_settings)
            if not (values[key].strip() if isinstance(values.get(key), str) else values.get(key))
        ]
        resources = []
        for item in registration.resources:
            digest = self.resource(registration, item["id"])
            resources.append(
                {
                    **item,
                    "asset_id": digest,
                    "state": "ready"
                    if digest
                    else "download_required"
                    if item.get("auto_download")
                    else "local_import_required",
                }
            )
        missing = []
        if profile_id:
            self.profiles.get(profile_id)
            module_id = registration.manifest.module_id
            for kind in artifacts:
                try:
                    self._profile_artifact(profile_id, module_id, kind)
                except (OSError, KeyError, ValueError, StopIteration):
                    missing.append(kind)
        else:
            missing = artifacts
        runtime_roles = registration.setup.get("runtime_resources", [r["id"] for r in resources])
        if missing:
            runtime_roles = [r["id"] for r in resources]
        ready_resources = all(r["asset_id"] for r in resources if r["id"] in runtime_roles)
        state = (
            "ready"
            if ready_resources
            and not missing
            and (ignore_configuration or not missing_settings)
            and (profile_id or not profile_required)
            else "profile_required"
            if not profile_id and profile_required
            else "configuration_required"
            if missing_settings and not ignore_configuration
            else "resources_required"
            if not ready_resources
            else "initialization_required"
        )
        return {
            "state": state,
            "profile_id": profile_id,
            "resources": resources,
            "missing_artifacts": missing,
            "missing_settings": missing_settings,
            "profile_required": profile_required,
            "initialization_applicable": matches_conditions(
                setup.get("initialize_when", {}), values
            ),
            "setup": setup,
        }

    @contextmanager
    def _download_resource(self, item, job, i, count):
        if item.get("redistribution") != "allowed" or item.get("license", "").startswith(
            "LicenseRef-"
        ):
            raise ValueError("resource download requires a verified license")
        url = item["download_url"]
        if urlparse(url).scheme != "https" or urlparse(url).username or urlparse(url).password:
            raise ValueError("resource download requires HTTPS without credentials")
        size = item["bytes"]
        if type(size) is not int or not 0 < size <= MAX_RESOURCE_BYTES:
            raise ValueError("invalid resource download size")
        folder = contained(self.root, "state", "resource-downloads")
        folder.mkdir(parents=True, exist_ok=True)
        # Asset import may need a second copy before the download is removed.
        if shutil.disk_usage(folder).free < size * 2 + 64 * 1024 * 1024:
            raise ValueError("insufficient disk space for verified model resource")
        stage = Path(tempfile.mkdtemp(prefix="download-", dir=folder))
        path = stage / "model.onnx"
        try:
            job.progress(i / max(1, count), "downloading_" + item["id"])
            request = urllib.request.Request(
                url, headers={"User-Agent": "ObliviousMic-ModuleResources/1"}
            )
            total = 0
            digest = hashlib.sha256()
            with self.opener(request, timeout=45) as response, path.open("xb") as target:
                if urlparse(response.geturl()).scheme != "https":
                    raise ValueError("resource redirect must remain HTTPS")
                while chunk := response.read(1024 * 1024):
                    job.checkpoint()
                    total += len(chunk)
                    if total > size:
                        raise ValueError("resource download exceeds declared size")
                    digest.update(chunk)
                    target.write(chunk)
            if total != size or digest.hexdigest() != item["sha256"]:
                raise ValueError("resource size/hash mismatch")
            job.checkpoint()
            yield path
        finally:
            shutil.rmtree(stage)

    @contextmanager
    def installation(self, archive, job):
        """Fetch verified resources before entering the plugin publication lock.

        No package code is imported here. Files remain in private staging until
        the installer publishes them under its existing rollback transaction.
        """
        with zipfile.ZipFile(archive) as bundle:
            name = DECLARATIONS["module"]
            if bundle.getinfo(name).file_size > 1024 * 1024:
                raise ValueError("module declaration exceeds size limit")
            document = validate_declaration(json.loads(bundle.read(name)), "module")
            module_id = document["module_id"]
            name = document.get("resource_declaration", "resources.json")
            resources = []
            if name in bundle.namelist():
                if bundle.getinfo(name).file_size > 1024 * 1024:
                    raise ValueError("resource declaration exceeds size limit")
                declaration = json.loads(bundle.read(name))
                if declaration.get("resources_version") != 1:
                    raise ValueError("unsupported package resources version")
                resources = declaration["assets"]
                validate(resources, schema("module-resources-v1.json"), "package resources")
        with ExitStack() as stack:
            downloaded = {}
            for i, item in enumerate(resources):
                job.checkpoint()
                if (
                    "bundled_path" in item
                    or not item.get("auto_download")
                    or self._resource(module_id, item)
                ):
                    continue
                downloaded[item["id"]] = stack.enter_context(
                    self._download_resource(item, job, i, len(resources))
                )
            job.checkpoint()
            yield lambda registration: self._prepare_resources(registration, job, downloaded)

    def prepare(self, module_id, job):
        return self._prepare_resources(self.registry.get(module_id), job, {})

    def _prepare_resources(self, registration, job, downloaded):
        for i, item in enumerate(registration.resources):
            job.checkpoint()
            if self.resource(registration, item["id"]) or not item.get("auto_download"):
                continue
            staged = downloaded.get(item["id"])
            with (
                nullcontext(staged)
                if staged is not None
                else self._download_resource(item, job, i, len(registration.resources))
            ) as path:

                def publish(path=path, item=item):
                    self.assets.import_public(
                        path,
                        expected_sha256=item["sha256"],
                        module_id=item["module_id"],
                        source_model_id=item["source_model_id"],
                        license=item["license"],
                        source_url=item["source_url"],
                        asset_format=item.get("format", "onnx"),
                    )
                    self._bind(registration, item["id"], item["sha256"])

                job.commit(publish)
        return {"resources": self._status(registration)["resources"]}

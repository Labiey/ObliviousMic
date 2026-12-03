"""Verified official catalog access; repository labels never grant code trust."""

import hashlib
import json
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import urlparse

from packaging.version import Version

from .downloads import open_download
from .jobs import JobFailed
from .package_declaration import (
    DECLARATIONS,
    compatibility,
    package_kind,
    validate_declaration,
    verify_external_declaration,
)
from .package_resources import MAX_BUNDLE_BYTES
from .sdk.errors import PublicModuleError
from .storage import contained, digest_file

OFFICIAL_REPOSITORY = "Labiey/ObliviousMic-Modules"
OFFICIAL_REPOSITORY_ID = 1418766723
RETIRED_OFFICIAL_MODULE_IDS = frozenset({"org.obliviousmic.broadcast"})
OFFICIAL_MODULE_IDS = frozenset(
    "org.obliviousmic." + name
    for name in (
        "campplus",
        "bsrnn",
        "asr",
        "asr_api",
        "tts",
        "subtitles",
        "translate",
        "denoise",
    )
)
CATALOG_URL = (
    "https://raw.githubusercontent.com/" + OFFICIAL_REPOSITORY + "/main/catalog/v2/index.json"
)
SHIPPED_CATALOGS = (
    "official-catalog.json",
    "official-catalog-v0.3.2.json",
    "official-catalog-legacy.json",
)


class OfficialCatalog:
    def __init__(self, root, plugins, setup, opener=open_download):
        self.root, self.plugins, self.setup, self.opener = root, plugins, setup, opener

    def read(self, *, timeout=20):
        request = urllib.request.Request(
            CATALOG_URL, headers={"User-Agent": "ObliviousMic-Catalog/1"}
        )
        try:
            with self.opener(request, timeout=timeout) as response:
                data = response.read(1024 * 1024 + 1)
        except (OSError, PublicModuleError):
            return self.bundled()
        return self._decode(data)

    def bundled(self):
        return self._decode(Path(__file__).with_name(SHIPPED_CATALOGS[0]).read_bytes())

    @classmethod
    def shipped(cls):
        for filename in SHIPPED_CATALOGS:
            path = Path(__file__).with_name(filename)
            if path.is_file():
                yield cls._decode(path.read_bytes())

    @staticmethod
    def _decode(data):
        if len(data) > 1024 * 1024:
            raise ValueError("module catalog exceeds size limit")
        catalog = json.loads(data)
        if catalog.get("catalog_version") != 1 or catalog.get("repository") != OFFICIAL_REPOSITORY:
            raise ValueError("invalid official module catalog")
        # Older remote/catalog-data snapshots may outlive an official withdrawal.
        # Keep installed packages intact, but do not recommend or update them.
        catalog["modules"] = [
            item
            for item in catalog["modules"]
            if item.get("module_id") not in RETIRED_OFFICIAL_MODULE_IDS
        ]
        ids = []
        for item in catalog["modules"]:
            declared = item.get("declaration")
            if declared is not None:
                validate_declaration(declared, "module", external=True)
                distribution = declared.get("distribution", {})
                if (
                    catalog.get("repository_id") != OFFICIAL_REPOSITORY_ID
                    or distribution.get("repository_id") != OFFICIAL_REPOSITORY_ID
                    or declared.get("repository") != "https://github.com/" + OFFICIAL_REPOSITORY
                    or declared["module_id"] != item["module_id"]
                    or declared["module_version"] != item["version"]
                    or distribution.get("sha256") != item["sha256"]
                    or distribution.get("bytes") != item["bytes"]
                    or distribution.get("url") != item["download_url"]
                ):
                    raise ValueError("official declaration binding mismatch")
            if item["module_id"].startswith("core.") or (
                item["module_id"] not in OFFICIAL_MODULE_IDS and declared is None
            ):
                raise ValueError("unsupported official namespace")
            ids.append(item["module_id"])
            url = urlparse(item["download_url"])
            if (
                url.scheme != "https"
                or url.netloc != "github.com"
                or not url.path.startswith("/" + OFFICIAL_REPOSITORY + "/releases/download/")
            ):
                raise ValueError("official bundle URL does not match repository")
            if type(item["bytes"]) is not int or not 0 < item["bytes"] <= MAX_BUNDLE_BYTES:
                raise ValueError("invalid official bundle size")
            if len(item["sha256"]) != 64 or any(
                c not in "0123456789abcdef" for c in item["sha256"]
            ):
                raise ValueError("invalid official bundle digest")
            # Module framework bounds are author guidance, not an install gate.
            # API/OS/architecture restrictions continue to apply.
            item["compatible"] = (
                compatibility(declared, check_framework=False)
                if declared
                else (
                    Version(item.get("api", {"min": "1.0"})["min"])
                    <= Version("1.0")
                    < Version(item.get("api", {"max_exclusive": "2.0"})["max_exclusive"])
                )
            )
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate catalog module")
        return catalog

    @staticmethod
    def _identity(path):
        with zipfile.ZipFile(path) as archive:
            if package_kind(archive.namelist()) != "module":
                raise ValueError("expected a module package")
            name = DECLARATIONS["module"]
            if archive.getinfo(name).file_size > 1024 * 1024:
                raise ValueError("module manifest exceeds size limit")
            return validate_declaration(json.loads(archive.read(name)), "module")

    def install_local(self, path, job, *, trusted=False):
        if not trusted:
            raise ValueError("explicit trusted module code approval is required")
        document = self._identity(path)
        module_id = document["module_id"]
        if not module_id.startswith("org.obliviousmic."):
            self.plugins.require_dependencies(document)
            return self.plugins.install(path, trusted=True, job=job)
        digest, size = digest_file(path), Path(path).stat().st_size

        def matching(catalog):
            return next(
                (
                    item
                    for item in catalog["modules"]
                    if item["module_id"] == module_id
                    and item["version"] == document["module_version"]
                    and item["sha256"] == digest
                    and item["bytes"] == size
                    and item["compatible"]
                ),
                None,
            )

        for snapshot in self.shipped():
            item = matching(snapshot)
            if item:
                break
        else:
            item = matching(self.read())
        if not item:
            raise ValueError("local official bundle differs from verified catalog")
        if item.get("declaration"):
            verify_external_declaration(item["declaration"], document, "module")
        self.plugins.require_dependencies(document)
        existing = next(
            (
                item
                for item in self.plugins.discover()
                if item["module_id"] == module_id and item["version"] == document["module_version"]
            ),
            None,
        )
        if existing:
            if existing["bundle_sha256"] != digest:
                raise ValueError("installed bundle differs from official release")
            job.commit(lambda: self.plugins.activate(module_id, document["module_version"]))
            record = existing
        else:
            record = self._commit_install(path, item, job)
        if existing:
            self.setup.prepare(module_id, job)
        return record

    def _commit_install(self, path, item, job):
        options = {"trusted": True, "official": True}
        if item.get("declaration"):
            distribution = item["declaration"]["distribution"]
            options.update(
                source={
                    "repository_id": OFFICIAL_REPOSITORY_ID,
                    "repository": OFFICIAL_REPOSITORY,
                    "owner": "Labiey",
                    "owner_id": 72252426,
                    "release_id": distribution["release_id"],
                    "asset_id": distribution["asset_id"],
                    "declaration_path": item["declaration_path"],
                    "commit": item["source_commit"],
                },
            )
        if item.get("declaration"):
            with self.setup.installation(path, job) as prepare:
                return self.plugins.install(path, **options, prepare=prepare, job=job)
        record = self.plugins.install(path, **options, job=job)
        if not item.get("declaration"):
            self.setup.prepare(item["module_id"], job)
        return record

    def install(self, module_id, job, expected_sha256=None):
        item = next(x for x in self.read()["modules"] if x["module_id"] == module_id)
        if expected_sha256 is not None and expected_sha256 != item["sha256"]:
            raise ValueError("catalog version changed; refresh before installation")
        if not item["compatible"]:
            raise ValueError("module requires newer framework")
        return self._install_item(item, job)

    def update_installed(self, job):
        """Update installed official modules only, using one verified catalog snapshot."""
        installed = self.plugins.discover()
        result = {"updated": [], "unchanged": [], "skipped": [], "failed": []}
        entries = {item["module_id"]: item for item in self.read()["modules"]}
        identifiers = sorted({item["module_id"] for item in installed})
        for index, module_id in enumerate(identifiers):
            job.checkpoint()
            job.progress(index / max(1, len(identifiers)), "updating_modules")
            item = entries.get(module_id)
            if item is None:
                result["skipped"].append({"module_id": module_id, "reason": "no_source"})
                continue
            versions = [p for p in installed if p["module_id"] == module_id]
            if max(Version(p["version"]) for p in versions) > Version(item["version"]):
                result["skipped"].append({"module_id": module_id, "reason": "newer_installed"})
                continue
            if not item["compatible"]:
                result["skipped"].append({"module_id": module_id, "reason": "incompatible"})
                continue
            same = next((p for p in versions if p["version"] == item["version"]), None)
            if same and same["bundle_sha256"] != item["sha256"]:
                result["failed"].append({"module_id": module_id, "reason": "package_conflict"})
                continue
            if same and same["active"]:
                result["unchanged"].append({"module_id": module_id, "version": item["version"]})
                continue
            try:
                self._install_item(item, job)
                result["updated"].append({"module_id": module_id, "version": item["version"]})
            except (OSError, ValueError, PublicModuleError) as error:
                # Preserve partial success; never include provider text, paths or keys.
                result["failed"].append({"module_id": module_id, "reason": type(error).__name__})
        if result["failed"]:
            raise JobFailed("module_batch_update_failed", result)
        return result

    def _install_item(self, item, job):
        module_id = item["module_id"]
        if item.get("declaration"):
            self.plugins.require_dependencies(item["declaration"])
        existing = next(
            (
                x
                for x in self.plugins.discover()
                if x["module_id"] == module_id and x["version"] == item["version"]
            ),
            None,
        )
        if existing:
            if existing["bundle_sha256"] != item["sha256"]:
                raise ValueError("installed bundle differs from official release")
            job.commit(lambda: self.plugins.activate(module_id, item["version"]))
            self.setup.prepare(module_id, job)
            return existing
        folder = contained(self.root, "state", "module-downloads")
        folder.mkdir(parents=True, exist_ok=True)
        stage = Path(tempfile.mkdtemp(prefix="install-", dir=folder))
        path = stage / "module.zip"
        try:
            request = urllib.request.Request(
                item["download_url"], headers={"User-Agent": "ObliviousMic-Catalog/1"}
            )
            total = 0
            digest = hashlib.sha256()
            job.progress(0.1, "downloading_module")
            with self.opener(request, timeout=45) as response, path.open("xb") as target:
                if urlparse(response.geturl()).scheme != "https":
                    raise ValueError("module redirect must remain HTTPS")
                while chunk := response.read(1024 * 1024):
                    job.checkpoint()
                    total += len(chunk)
                    if total > item["bytes"]:
                        raise ValueError("module exceeds declared size")
                    digest.update(chunk)
                    target.write(chunk)
            if total != item["bytes"] or digest.hexdigest() != item["sha256"]:
                raise ValueError("module bundle size/hash mismatch")
            job.checkpoint()
            # A valid catalog hash is checked before any plugin code can be imported.
            doc = self._identity(path)
            if doc["module_id"] != module_id or doc["module_version"] != item["version"]:
                raise ValueError("module identity differs from catalog")
            if item.get("declaration"):
                verify_external_declaration(item["declaration"], doc, "module")
            else:
                self.plugins.require_dependencies(doc)
            record = self._commit_install(path, item, job)
            job.progress(0.5, "preparing_models")
            return record
        finally:
            shutil.rmtree(stage)

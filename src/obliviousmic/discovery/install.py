"""Recheck a frozen selection and validate ZIP identity before importing package code."""

import hashlib
import json
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import urlparse

from ..downloads import open_download
from ..package_declaration import DECLARATIONS, package_kind, verify_external_declaration
from ..package_resources import MAX_BUNDLE_BYTES
from ..sdk.errors import PublicModuleError
from ..storage import contained


class PackageInstaller:
    def __init__(self, root, search, plugins, themes, setup, *, opener=open_download):
        self.root, self.search, self.plugins, self.themes, self.setup = (
            root,
            search,
            plugins,
            themes,
            setup,
        )
        self.opener = opener

    def install(self, selection_id, job, *, trusted=False):
        selected = self.search.selection(selection_id)
        if selected["package_type"] == "module" and trusted is not True:
            raise ValueError("explicit trusted module code approval is required")
        client = self.search.client_factory()
        source = selected["source"]
        repository = client.repository(source["repository"])
        if repository["id"] != source["repository_id"]:
            raise PublicModuleError("package_source_conflict")
        fresh = client.candidate(
            repository, selected["package_type"], path=source["declaration_path"]
        )
        if (
            fresh["declaration"] != selected["declaration"]
            or fresh["package_id"] != selected["package_id"]
            or fresh["version"] != selected["version"]
        ):
            raise PublicModuleError("package_selection_changed")
        if selected["official"] and not any(
            e["package_id"] == selected["package_id"]
            and e["version"] == selected["version"]
            and e["declaration"]["distribution"] == selected["declaration"]["distribution"]
            for e in self.search.official_entries()
        ):
            raise PublicModuleError("package_selection_changed")
        if selected["package_type"] == "module":
            self.plugins.require_dependencies(fresh["declaration"])
        previous = (
            self.plugins.discover()
            if selected["package_type"] == "module"
            else self.themes.records()
        )
        matching = [
            p for p in previous if p.get("module_id", p.get("id")) == selected["package_id"]
        ]
        if (
            any(
                p.get("source", {}).get("repository_id") != source["repository_id"]
                for p in matching
            )
            and not selected["official"]
        ):
            raise PublicModuleError("package_source_conflict")
        distribution = selected["declaration"]["distribution"]
        maximum = MAX_BUNDLE_BYTES if selected["package_type"] == "module" else 8 * 1024 * 1024
        if distribution["bytes"] > maximum:
            raise ValueError("package exceeds installer size limit")
        stage_root = contained(self.root, "state", "package-downloads")
        stage_root.mkdir(parents=True, exist_ok=True)
        stage = Path(tempfile.mkdtemp(prefix=".package-", dir=stage_root))
        try:
            path = stage / "package.zip"
            total, digest = 0, hashlib.sha256()
            request = urllib.request.Request(
                distribution["url"], headers={"User-Agent": "ObliviousMic-Packages/1"}
            )
            with self.opener(request, timeout=30) as response, path.open("xb") as output:
                if urlparse(response.geturl()).scheme != "https":
                    raise ValueError("package redirect must remain HTTPS")
                while data := response.read(1024 * 1024):
                    job.checkpoint()
                    total += len(data)
                    if total > distribution["bytes"]:
                        raise PublicModuleError("package_integrity_failed")
                    digest.update(data)
                    output.write(data)
            if total != distribution["bytes"] or digest.hexdigest() != distribution["sha256"]:
                raise PublicModuleError("package_integrity_failed")
            with zipfile.ZipFile(path) as archive:
                kind = package_kind(archive.namelist())
                if kind != selected["package_type"]:
                    raise ValueError("package type differs from selection")
                if archive.getinfo(DECLARATIONS[kind]).file_size > 1024 * 1024:
                    raise ValueError("package declaration exceeds size limit")
                document = json.loads(archive.read(DECLARATIONS[kind]))
                try:
                    verify_external_declaration(selected["declaration"], document, kind)
                except ValueError as error:
                    raise PublicModuleError("package_declaration_mismatch") from error
            if kind == "theme":
                return job.commit(lambda: self.themes.install(path, source=fresh["source"]))
            existing = next((p for p in matching if p["version"] == selected["version"]), None)
            if existing:
                if existing["bundle_sha256"] != distribution["sha256"]:
                    raise PublicModuleError("package_source_conflict")
                job.commit(
                    lambda: self.plugins.activate(selected["package_id"], selected["version"])
                )
                return existing
            with self.setup.installation(path, job) as prepare:
                return job.commit(
                    lambda: self.plugins.install(
                        path,
                        trusted=True,
                        official=selected["official"],
                        source=fresh["source"],
                        prepare=prepare,
                    )
                )
        finally:
            shutil.rmtree(stage)

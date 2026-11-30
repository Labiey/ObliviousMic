"""Read one complete catalog-data commit and preserve the last valid offline cache."""

import copy
import hashlib
import json
import re
import time
from datetime import datetime
from threading import RLock

from ..package_declaration import validate_declaration
from ..storage import atomic_json, contained
from .github import REPOSITORY, CatalogUnavailable

DATA_FILES = {
    "community-modules.json",
    "community-themes.json",
    "popular-modules.json",
    "popular-themes.json",
    "stats/downloads.json",
    "status.json",
}


def validate_snapshot(documents):
    if set(documents) != DATA_FILES:
        raise ValueError("invalid catalog snapshot files")
    status = documents["status.json"]
    if status.get("complete") is not True or status.get("schema_version") != 1:
        raise ValueError("catalog snapshot is incomplete")
    datetime.fromisoformat(status["generated_at"].replace("Z", "+00:00"))
    for name in DATA_FILES - {"status.json"}:
        doc = documents[name]
        if (
            doc.get("snapshot_id") != status["snapshot_id"]
            or doc.get("generated_at") != status["generated_at"]
            or doc.get("schema_version") != 1
        ):
            raise ValueError("mixed catalog snapshot revisions")
        data = (
            json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
        ).encode()
        if len(data) > 20 * 1024 * 1024 or status["files"].get(name) != {
            "sha256": hashlib.sha256(data).hexdigest(),
            "bytes": len(data),
        }:
            raise ValueError("catalog snapshot checksum mismatch")
        if name.startswith(("community-", "popular-")):
            entries = doc.get("entries")
            if not isinstance(entries, list) or len(entries) > 10000:
                raise ValueError("invalid catalog entry count")
            seen = set()
            for entry in entries:
                kind = entry["package_type"]
                validate_declaration(entry["declaration"], kind, external=True)
                source, distribution = entry["source"], entry["declaration"]["distribution"]
                identity = (source["repository_id"], kind, entry["package_id"])
                if (
                    identity in seen
                    or type(source["repository_id"]) is not int
                    or not re.fullmatch(r"[0-9a-f]{40}", source.get("commit", ""))
                    or source["repository_id"] != distribution["repository_id"]
                    or source["release_id"] != distribution["release_id"]
                    or source["asset_id"] != distribution["asset_id"]
                    or entry["declaration"]["package_type"] != kind
                    or entry["declaration"]["module_id" if kind == "module" else "id"]
                    != entry["package_id"]
                    or entry["declaration"]["module_version" if kind == "module" else "version"]
                    != entry["version"]
                    or entry["declaration"].get("repository")
                    != "https://github.com/" + source["repository"]
                    or source["repository"].split("/")[0] != source["owner"]
                ):
                    raise ValueError("invalid catalog identity")
                seen.add(identity)
    return copy.deepcopy(documents)


class SnapshotCache:
    def __init__(self, root):
        self.path = contained(root, "state", "catalog-cache", "community.json")
        self.lock = RLock()
        self.checked = 0
        self.record = None
        self.error = None
        if self.path.exists():
            try:
                record = json.loads(self.path.read_text("utf-8"))
                validate_snapshot(record["documents"])
                if not re.fullmatch(r"[0-9a-f]{40}", record["commit"]):
                    raise ValueError("invalid snapshot commit")
                self.record = record
            except (ValueError, KeyError, OSError):
                self.error = "catalog_cache_invalid"

    def read(self, client, *, force=False):
        with self.lock:
            if force or not self.checked or time.monotonic() - self.checked > 900:
                try:
                    pointer = client.request(f"/repos/{REPOSITORY}/commits/catalog-data")
                    commit = pointer["sha"]
                    if not re.fullmatch(r"[0-9a-f]{40}", commit):
                        raise ValueError("invalid catalog commit")
                    if self.record is None or self.record["commit"] != commit:
                        documents = {
                            name: client.document(
                                {"full_name": REPOSITORY}, name, commit, max_size=20 * 1024 * 1024
                            )
                            for name in DATA_FILES
                        }
                        record = {"commit": commit, "documents": validate_snapshot(documents)}
                        atomic_json(self.path, record)
                        self.record = record
                    self.error = None
                except (CatalogUnavailable, ValueError, KeyError, OSError) as exc:
                    self.error = (
                        exc.code
                        if isinstance(exc, CatalogUnavailable)
                        else "catalog_snapshot_invalid"
                    )
                self.checked = time.monotonic()
            return self.cached()

    def cached(self):
        # A validated snapshot is published by replacing the record in one step.
        # Browsing it does not wait for another request's network refresh.
        record, error = self.record, self.error
        documents = record["documents"] if record else {}
        return copy.deepcopy(documents), {
            "state": ("cached" if error else "current") if record else "empty",
            "updated_at": documents.get("status.json", {}).get("generated_at"),
            "commit": record["commit"] if record else None,
            "error": error,
        }

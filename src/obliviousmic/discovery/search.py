"""Ordered search sessions with frozen catalog snapshots and retryable opaque cursors."""

import copy
import re
import time
import uuid
from dataclasses import dataclass, field
from threading import RLock

from jsonschema import ValidationError
from packaging.version import Version

from ..catalog import RETIRED_OFFICIAL_MODULE_IDS
from ..module_installation import installation_hint, official_installation
from ..package_declaration import compatibility, validate_declaration
from .github import REPOSITORY, REPOSITORY_ID, CatalogUnavailable, GitHub
from .snapshots import SnapshotCache


def identity(entry):
    return (entry["source"]["repository_id"], entry["package_type"], entry["package_id"])


def retired_official(entry):
    return (
        entry["source"]["repository_id"] == REPOSITORY_ID
        and entry["package_type"] == "module"
        and entry["package_id"] in RETIRED_OFFICIAL_MODULE_IDS
    )


def relevance(entry, query):
    document = entry["declaration"]
    names = [document.get("name"), *document.get("display_names", {}).values()]
    keywords = document.get("keywords", [])
    description = [document.get("description"), *document.get("descriptions", {}).values()]
    fields = names + [entry["package_id"], entry["source"]["owner"]] + keywords + description
    text = " ".join(str(v) for v in fields if v).casefold()
    terms = re.findall(r"[\w.-]+", query.casefold())
    if not terms or not all(term in text for term in terms):
        return 0
    return (
        1
        + sum(100 if query.casefold() in str(n).casefold() else 0 for n in names)
        + sum(20 for term in terms if term in entry["package_id"].casefold())
    )


@dataclass
class Session:
    query: str
    kind: str
    size: int
    local: list
    cache: dict
    authority: dict
    expires: float
    online_refresh: bool | None = None
    last_access: float = field(default_factory=time.monotonic)
    local_index: int = 0
    github_page: int = 1
    github_offset: int = 0
    github_candidates: list = field(default_factory=list)
    github_exhausted: bool = False
    seen: dict = field(default_factory=dict)
    origins: dict = field(default_factory=dict)
    responses: dict = field(default_factory=dict)
    lock: RLock = field(default_factory=RLock)


class PackageSearch:
    def __init__(self, root, official, *, client_factory=None, installed=None):
        self.root, self.official = root, official
        self.cache = SnapshotCache(root)
        self.client_factory = client_factory or (lambda: GitHub(timeout=2, limit=60, seconds=8))
        self.installed = installed or (lambda: [])
        self.lock = RLock()
        self.cursors, self.selections = {}, {}

    def official_entries(self, *, local_only=False):
        try:
            catalog = self.official.bundled() if local_only else self.official.read(timeout=2)
        except (OSError, ValueError, CatalogUnavailable):
            if local_only:
                raise
            catalog = self.official.bundled()
        result = []
        if catalog.get("repository_id") != REPOSITORY_ID:
            return result
        for item in catalog["modules"]:
            if item["module_id"] in RETIRED_OFFICIAL_MODULE_IDS:
                continue
            doc = item.get("declaration")
            if not isinstance(doc, dict) or not doc.get("distribution"):
                continue
            try:
                validate_declaration(doc, "module", external=True)
                distribution = doc["distribution"]
                if (
                    distribution["repository_id"] != REPOSITORY_ID
                    or distribution["sha256"] != item["sha256"]
                    or distribution["bytes"] != item["bytes"]
                    or distribution["url"] != item["download_url"]
                    or doc["module_id"] != item["module_id"]
                    or doc["module_version"] != item["version"]
                ):
                    continue
                result.append(
                    {
                        "package_type": "module",
                        "package_id": doc["module_id"],
                        "version": doc["module_version"],
                        "declaration": doc,
                        "installation": official_installation(item),
                        "source": {
                            "repository_id": REPOSITORY_ID,
                            "repository": REPOSITORY,
                            "owner": REPOSITORY.split("/")[0],
                            "owner_id": 72252426,
                            "commit": item.get("source_commit"),
                            "declaration_path": item["declaration_path"],
                            "release_id": distribution["release_id"],
                            "asset_id": distribution["asset_id"],
                        },
                        "check_state": "available",
                    }
                )
            except (ValueError, KeyError):
                continue
        return result

    def _prune(self):
        now = time.monotonic()
        self.cursors = {k: s for k, s in self.cursors.items() if s.expires > now}
        self.selections = {k: v for k, v in self.selections.items() if v[0] > now}

    def start(self, query, kind, size, *, refresh=False, local_first=False):
        if (
            not isinstance(kind, str)
            or kind not in {"module", "theme"}
            or not isinstance(query, str)
            or len(query) > 120
            or type(size) is not int
            or size not in {10, 20, 50}
        ):
            raise ValueError("invalid package search")
        query = query.strip()
        local, cache, authority = self._catalog(
            query, kind, local_only=local_first, refresh=refresh
        )
        session = Session(
            query,
            kind,
            size,
            local,
            cache,
            authority,
            time.monotonic() + 1800,
            online_refresh=refresh if local_first else None,
        )
        with self.lock:
            self._prune()
            active = {id(s): s for s in self.cursors.values()}
            if len(active) >= 32:
                oldest = min(active.values(), key=lambda s: s.last_access)
                self.cursors = {key: s for key, s in self.cursors.items() if s is not oldest}
            token = uuid.uuid4().hex
            self.cursors[token] = session
        return self.page(token, local_only=local_first)

    def _catalog(self, query, kind, *, local_only=False, refresh=False):
        documents, cache = (
            self.cache.cached()
            if local_only
            else self.cache.read(self.client_factory(), force=refresh)
        )
        official = self.official_entries(local_only=local_only) if kind == "module" else []
        authority = {
            (identity(e), e["version"], e["declaration"]["distribution"]["sha256"]): e
            for e in official
        }
        # Popularity snapshots are published independently from module releases.
        # Keep their ordering/statistics, but use the verified official declaration
        # for each matching repository identity, including when browsing without a
        # query. An older (or unverified newer) snapshot must not replace authority.
        current_official = {identity(e): e for e in official}

        def cached(name):
            rows = documents.get(f"{name}-{kind}s.json", {}).get("entries", [])
            return [
                {
                    **current_official[identity(entry)],
                    **({"popularity": entry["popularity"]} if "popularity" in entry else {}),
                }
                if identity(entry) in current_official
                else entry
                for entry in rows
                if not retired_official(entry)
            ]

        popular, community = cached("popular"), cached("community")
        if query:
            local = [
                entry
                for rows in (official, popular, community)
                for entry in sorted(rows, key=lambda e: (-relevance(e, query), identity(e)))
                if relevance(entry, query)
            ]
        else:
            local = popular + official + community
        latest = {}
        for entry in local:
            ident = identity(entry)
            if ident not in latest or Version(entry["version"]) > Version(latest[ident]["version"]):
                latest[ident] = entry
        return list(latest.values()), cache, authority

    def selection(self, token):
        if not isinstance(token, str):
            raise ValueError("package_selection_expired")
        with self.lock:
            self._prune()
            if token not in self.selections:
                raise ValueError("package_selection_expired")
            return copy.deepcopy(self.selections[token][1])

    def _card(self, entry, session):
        doc, source = entry["declaration"], entry["source"]
        distribution = doc["distribution"]
        trusted = (identity(entry), entry["version"], distribution["sha256"]) in session.authority
        installed = [
            p
            for p in self.installed()
            if p.get("module_id") == entry["package_id"]
            and p.get("package_type", "module") == entry["package_type"]
        ]
        conflict = (
            any(
                p.get("source", {}).get("repository_id") != source["repository_id"]
                for p in installed
            )
            and not trusted
        )
        conflict = conflict or (
            entry["package_type"] == "module"
            and entry["package_id"].startswith(("core.", "org.obliviousmic."))
            and not trusted
        )
        origins = session.origins.setdefault(entry["package_id"], set())
        origins.add(source["repository_id"])
        conflict = conflict or len(origins) > 1
        token = uuid.uuid4().hex
        with self.lock:
            if len(self.selections) >= 4096:
                self._prune()
                if len(self.selections) >= 4096:
                    self.selections.pop(next(iter(self.selections)))
            self.selections[token] = (
                session.expires,
                {**copy.deepcopy(entry), "official": trusted},
            )
        return {
            "selection_id": token,
            "package_type": entry["package_type"],
            "package_id": entry["package_id"],
            "version": entry["version"],
            "name": doc.get("name"),
            "display_names": doc.get("display_names", {}),
            "description": doc.get("description"),
            "descriptions": doc.get("descriptions", {}),
            "license": doc["license"],
            "publisher": "ObliviousMic" if trusted else source["owner"],
            "repository": source["repository"],
            "repository_id": source["repository_id"],
            "official": trusted,
            "sha256": distribution["sha256"],
            "bytes": distribution["bytes"],
            "compatible": compatibility(doc, check_framework=entry["package_type"] != "module"),
            "installation_hint": installation_hint(
                doc,
                official=trusted,
                installation=session.authority[
                    (identity(entry), entry["version"], distribution["sha256"])
                ].get("installation")
                if trusted
                else None,
            )
            if entry["package_type"] == "module"
            else None,
            "conflict": conflict,
            "check_state": entry.get("check_state", "available"),
            "popularity": entry.get("popularity"),
        }

    def _refresh_local(self, session):
        entries, session.cache, session.authority = self._catalog(
            session.query, session.kind, refresh=session.online_refresh
        )
        session.online_refresh = None
        session.local = []
        session.local_index = 0
        replacements = []
        for entry in entries:
            key = identity(entry)
            version = entry["version"]
            if key not in session.seen:
                session.local.append(entry)
            elif Version(version) > Version(session.seen[key]):
                session.seen[key] = version
                replacements.append(self._card(entry, session))
        return replacements

    def page(self, token, *, local_only=False):
        if not isinstance(token, str):
            raise ValueError("package_search_expired")
        with self.lock:
            self._prune()
            session = self.cursors.get(token)
            if session:
                session.last_access = time.monotonic()
        if session is None:
            raise ValueError("package_search_expired")
        with session.lock:
            if token in session.responses:
                return copy.deepcopy(session.responses[token])
            if len(session.responses) >= 100:
                raise ValueError("package_search_expired")
            rows, errors, scans = [], [], 0
            limit = session.size
            if not local_only and session.online_refresh is not None:
                # The online continuation fills the first page. Version upgrades
                # replace existing cards without consuming its remaining slots.
                limit -= len(session.seen)
                rows = self._refresh_local(session)
                limit += len(rows)
            local = session.local
            while len(rows) < limit and session.local_index < len(local):
                entry = local[session.local_index]
                session.local_index += 1
                if identity(entry) in session.seen:
                    continue
                session.seen[identity(entry)] = entry["version"]
                rows.append(self._card(entry, session))
            deadline = time.monotonic() + 6
            client = None if local_only else self.client_factory()
            while (
                client is not None
                and session.query
                and len(rows) < limit
                and not session.github_exhausted
                and scans < 12
                and time.monotonic() < deadline
            ):
                try:
                    if not session.github_candidates:
                        if session.github_page > 10:
                            errors.append("github_search_limit")
                            break
                        result = client.search(session.kind, session.query, session.github_page)
                        session.github_candidates = result["items"]
                        session.github_offset = 0
                        if not result["items"]:
                            session.github_exhausted = True
                            break
                    candidate = session.github_candidates[session.github_offset]
                    scans += 1
                    repo = client.repository(candidate["full_name"])
                    if repo["id"] != candidate["id"]:
                        raise ValueError("repository identity changed")
                    entry = client.candidate(repo, session.kind)
                    if (
                        not retired_official(entry)
                        and relevance(entry, session.query)
                        and identity(entry) not in session.seen
                    ):
                        session.seen[identity(entry)] = entry["version"]
                        rows.append(self._card(entry, session))
                except CatalogUnavailable as exc:
                    if exc.status not in {404, 410}:
                        errors.append(exc.code)
                        break  # Preserve this candidate/offset so retry can resume.
                except (ValueError, ValidationError, KeyError, TypeError):
                    pass
                session.github_offset += 1
                if session.github_offset >= len(session.github_candidates):
                    # A full 100-result page can still be followed by another.
                    count = len(session.github_candidates)
                    session.github_candidates = []
                    session.github_page += 1
                    if count < 100:
                        session.github_exhausted = True
            more = (
                session.online_refresh is not None
                or session.local_index < len(local)
                or bool(session.query and not session.github_exhausted)
            )
            next_cursor = uuid.uuid4().hex if more else None
            if next_cursor:
                with self.lock:
                    if token in self.cursors:
                        self.cursors[next_cursor] = session
                    else:
                        next_cursor = None
            # A duplicate ID discovered later marks every item in this response;
            # the UI also checks prior batches using repository ID, never display name.
            for row in rows:
                row["conflict"] |= len(session.origins.get(row["package_id"], ())) > 1
            response = {
                "entries": rows,
                "next_cursor": next_cursor,
                "has_more": more,
                "cache": session.cache,
                "errors": errors,
                "page_size": session.size,
                "query": session.query,
                "kind": session.kind,
            }
            if local_only and next_cursor:
                response["online_pending"] = True
            session.responses[token] = copy.deepcopy(response)
            return response

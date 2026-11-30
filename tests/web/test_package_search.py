import copy
import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest

from obliviousmic.discovery.github import REPOSITORY, REPOSITORY_ID, CatalogUnavailable
from obliviousmic.discovery.search import PackageSearch
from obliviousmic.discovery.snapshots import DATA_FILES, SnapshotCache, validate_snapshot
from obliviousmic.storage import atomic_json
from obliviousmic.web.service import WebService
from tests.helpers import declaration
from tests.web.test_api import client, login


def entry(index, *, repo_id=7, package_id=None):
    official = repo_id == REPOSITORY_ID
    owner, repository = ("Labiey", REPOSITORY) if official else ("Alice", f"Alice/gain{repo_id}")
    mid = package_id or ("org.obliviousmic.gain" if official else "example.gain") + str(index)
    document = {
        **declaration(mid),
        "name": f"Gain {index}",
        "display_names": {"en": f"Gain {index}", "zh-CN": f"音量 {index}"},
        "repository": "https://github.com/" + repository,
        "keywords": ["volume"],
    }
    document["distribution"] = {
        "repository_id": repo_id,
        "release_id": index + 1,
        "asset_id": index + 100,
        "release": f"gain-{index}-v1.0.0",
        "url": f"https://github.com/{repository}/releases/download/gain-{index}-v1.0.0/gain.zip",
        "bytes": 100,
        "sha256": "a" * 64,
    }
    return {
        "package_type": "module",
        "package_id": mid,
        "version": "1.0.0",
        "declaration": document,
        "source": {
            "repository_id": repo_id,
            "repository": repository,
            "owner": owner,
            "owner_id": 1,
            "commit": "b" * 40,
            "declaration_path": "obliviousmic.module.json",
            "release_id": index + 1,
            "asset_id": index + 100,
        },
        "check_state": "available",
    }


def snapshot(entries, *, snapshot_id="fixture", popular=None):
    docs = {}
    for name in DATA_FILES - {"status.json"}:
        docs[name] = {
            "schema_version": 1,
            "snapshot_id": snapshot_id,
            "generated_at": "2026-10-30T00:00:00+00:00",
        }
        if name.startswith(("popular-", "community-")):
            rows = popular if name.startswith("popular-") and popular is not None else entries
            docs[name]["entries"] = copy.deepcopy(rows if "modules" in name else [])
        else:
            docs[name]["packages"] = {}
    files = {}
    for name, document in docs.items():
        data = (
            json.dumps(document, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n"
        ).encode()
        files[name] = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}
    docs["status.json"] = {
        "schema_version": 1,
        "snapshot_id": snapshot_id,
        "generated_at": "2026-10-30T00:00:00+00:00",
        "complete": True,
        "files": files,
    }
    return docs


def authority(entries):
    return SimpleNamespace(
        read=lambda **_: {
            "repository_id": REPOSITORY_ID,
            "modules": [
                {
                    "module_id": e["package_id"],
                    "version": e["version"],
                    "declaration": e["declaration"],
                    "sha256": e["declaration"]["distribution"]["sha256"],
                    "bytes": 100,
                    "download_url": e["declaration"]["distribution"]["url"],
                    "declaration_path": "catalog/obliviousmic.module.json",
                    "source_commit": "b" * 40,
                }
                for e in entries
            ],
        }
    )


class Live:
    def __init__(self, entries=(), *, invalid=False):
        self.entries, self.invalid, self.reads, self.fail = list(entries), invalid, 0, False

    def search(self, *_):
        return {
            "items": [
                {"id": e["source"]["repository_id"], "full_name": e["source"]["repository"]}
                for e in self.entries
            ],
            "total_count": len(self.entries),
        }

    def repository(self, name):
        self.reads += 1
        if self.fail:
            raise CatalogUnavailable("github_rate_limited")
        return next(e["source"] for e in self.entries if e["source"]["repository"] == name) | {
            "id": next(
                e["source"]["repository_id"]
                for e in self.entries
                if e["source"]["repository"] == name
            ),
            "full_name": name,
        }

    def candidate(self, repo, kind):
        if self.invalid:
            raise ValueError("no valid declaration")
        return copy.deepcopy(
            next(e for e in self.entries if e["source"]["repository"] == repo["full_name"])
        )


def search(tmp_path, popular=(), official=(), live=None):
    live = live or Live()
    service = PackageSearch(tmp_path, authority(official), client_factory=lambda: live)
    service.cache.record = {"commit": "c" * 40, "documents": snapshot(list(popular))}
    service.cache.checked = time.monotonic()
    return service


@pytest.mark.parametrize("query", ["", "Broadcast"])
def test_retired_official_broadcast_is_hidden_but_third_party_can_be_discovered(tmp_path, query):
    retired = entry(1, repo_id=REPOSITORY_ID, package_id="org.obliviousmic.broadcast")
    third_party = entry(2, repo_id=8, package_id="io.github.labiey.broadcast")
    for item in (retired, third_party):
        item["declaration"]["name"] = "Broadcast"
    service = search(
        tmp_path, popular=[retired, third_party], official=[retired], live=Live([retired])
    )
    response = service.start(query, "module", 10)
    assert [row["package_id"] for row in response["entries"]] == [third_party["package_id"]]
    assert not response["entries"][0]["official"]
    assert not response["entries"][0]["conflict"]


def test_empty_query_prioritizes_popularity_freezes_pages_and_falls_back(tmp_path):
    popular = [entry(i) for i in range(26)]
    service = search(tmp_path, popular, [entry(90, repo_id=REPOSITORY_ID)])
    first = service.start("", "module", 20)
    assert [e["name"] for e in first["entries"]] == [f"Gain {i}" for i in range(20)]
    service.cache.record["documents"] = snapshot([], snapshot_id="changed")
    second = service.page(first["next_cursor"])
    assert [e["name"] for e in second["entries"]] == [f"Gain {i}" for i in range(20, 26)] + [
        "Gain 90"
    ]
    assert service.page(first["next_cursor"]) == second
    assert not second["has_more"]
    assert [e["name"] for e in service.start("", "module", 10)["entries"]] == ["Gain 90"]


def test_search_uses_community_entries_outside_the_popularity_snapshot(tmp_path):
    service = search(tmp_path)
    service.cache.record["documents"] = snapshot([entry(1)], popular=[])
    assert [row["name"] for row in service.start("volume", "module", 10)["entries"]] == ["Gain 1"]


def test_search_rotates_inactive_sessions_without_losing_recent_pages_or_selections(tmp_path):
    service = search(tmp_path, [entry(i) for i in range(21)])
    old = service.start("", "module", 10)
    active = service.start("", "module", 10)
    for _ in range(30):
        service.start("", "module", 10)
    second = service.page(active["next_cursor"])
    assert service.start("", "module", 10)["entries"]
    assert service.page(second["next_cursor"])["entries"][0]["name"] == "Gain 20"
    with pytest.raises(ValueError, match="package_search_expired"):
        service.page(old["next_cursor"])
    assert service.selection(old["entries"][0]["selection_id"])["package_id"] == "example.gain0"


def test_three_sources_fill_in_order_deduplicate_and_use_verified_publisher(tmp_path):
    official = [entry(i, repo_id=REPOSITORY_ID) for i in range(6)]
    popular = [official[0], *[entry(i) for i in range(6, 12)]]
    live = Live([entry(i, repo_id=i + 50) for i in range(12, 21)])
    service = search(tmp_path, popular, official, live)
    first = service.start("gain", "module", 20)
    assert len(first["entries"]) == 20
    assert [e["publisher"] for e in first["entries"][:6]] == ["ObliviousMic"] * 6
    assert all(e["publisher"] == "Alice" for e in first["entries"][6:])
    assert len({(e["repository_id"], e["package_id"]) for e in first["entries"]}) == 20
    second = service.page(first["next_cursor"])
    assert len(second["entries"]) == 1 and not second["has_more"]


@pytest.mark.parametrize("query", ["", "gain"])
@pytest.mark.parametrize("snapshot_version", ["1.0.0", "9.0.0"])
def test_popular_official_entries_use_current_release_without_source_conflict(
    tmp_path, query, snapshot_version
):
    old = entry(0, repo_id=REPOSITORY_ID)
    old["version"] = old["declaration"]["module_version"] = snapshot_version
    old["popularity"] = {"downloads": 123}
    latest = copy.deepcopy(old)
    latest["version"] = latest["declaration"]["module_version"] = "1.4.0"
    latest["declaration"]["distribution"].update(
        sha256="d" * 64,
        release_id=50,
        asset_id=51,
        release="gain-v1.4.0",
        url=f"https://github.com/{REPOSITORY}/releases/download/gain-v1.4.0/gain.zip",
    )
    service = search(tmp_path, [entry(1), old, entry(2)], [latest])
    service.installed = lambda: [
        {
            "module_id": old["package_id"],
            "version": "1.0.0",
            "bundle_sha256": "a" * 64,
        }
    ]
    result = service.start(query, "module", 10)
    card = next(e for e in result["entries"] if e["package_id"] == old["package_id"])
    assert card["version"] == "1.4.0"
    assert card["sha256"] == "d" * 64
    assert card["official"] and not card["conflict"]
    selected = service.selection(card["selection_id"])
    assert selected["official"]
    assert selected["declaration"] == latest["declaration"]
    assert selected["source"]["release_id"] == 50
    if not query:
        assert [e["package_id"] for e in result["entries"]] == [
            entry(1)["package_id"],
            old["package_id"],
            entry(2)["package_id"],
        ]
        assert card["popularity"] == old["popularity"]
    # Reading a newer declaration never rewrites the immutable cached snapshot.
    assert service.cache.record["documents"]["popular-modules.json"]["entries"][1] == old


def test_popular_official_refresh_does_not_authorize_a_different_repository(tmp_path):
    official = entry(0, repo_id=REPOSITORY_ID)
    impostor = entry(0, repo_id=99, package_id=official["package_id"])
    result = search(tmp_path, [impostor], [official]).start("", "module", 10)
    assert result["entries"][0]["repository_id"] == 99
    assert not result["entries"][0]["official"]
    assert result["entries"][0]["conflict"]


def test_official_catalog_can_span_batches_and_session_page_size_does_not_change(tmp_path):
    service = search(tmp_path, official=[entry(i, repo_id=REPOSITORY_ID) for i in range(25)])
    page = service.start("音量", "module", 10)
    assert len(page["entries"]) == 10
    assert len(service.page(page["next_cursor"])["entries"]) == 10
    assert len(service.start("音量", "module", 50)["entries"]) == 25


def test_invalid_candidate_budget_rate_limits_and_conflicting_sources_are_not_exhaustion(tmp_path):
    live = Live([entry(i, repo_id=i + 100) for i in range(100)], invalid=True)
    service = search(tmp_path, live=live)
    first = service.start("gain", "module", 20)
    assert first["entries"] == [] and first["has_more"] and live.reads == 12
    assert service.page(next(iter(service.cursors))) == first
    live.invalid, live.fail = False, True
    limited = service.page(first["next_cursor"])
    assert limited["errors"] == ["github_rate_limited"] and limited["has_more"]
    assert service.page(first["next_cursor"]) == limited
    live.fail = False
    recovered = service.page(limited["next_cursor"])
    assert recovered["entries"]
    collision = search(tmp_path / "other", [entry(0, repo_id=10), entry(0, repo_id=11)])
    result = collision.start("", "module", 10)
    assert all(e["conflict"] for e in result["entries"])


def test_snapshot_cache_keeps_good_bytes_when_offline_or_new_snapshot_is_invalid(tmp_path):
    cache = SnapshotCache(tmp_path)
    record = {"commit": "c" * 40, "documents": snapshot([entry(0)])}
    atomic_json(cache.path, record)
    cache = SnapshotCache(tmp_path)
    before = cache.path.read_bytes()

    class Broken:
        def request(self, *_):
            return {"sha": "d" * 40}

        def document(self, *_a, **_k):
            return {}

    documents, state = cache.read(Broken(), force=True)
    assert state["state"] == "cached" and state["error"]
    assert documents == record["documents"] and cache.path.read_bytes() == before
    changed = copy.deepcopy(record["documents"])
    changed["community-modules.json"]["snapshot_id"] = "bad"
    with pytest.raises(ValueError, match="mixed"):
        validate_snapshot(changed)


@pytest.mark.parametrize("cached_count", [4, 9])
def test_cached_page_precedes_network_and_online_results_keep_page_size(tmp_path, cached_count):
    original = entry(100, repo_id=REPOSITORY_ID)
    latest = copy.deepcopy(original)
    latest["version"] = latest["declaration"]["module_version"] = "1.1.0"
    latest["declaration"]["distribution"].update(
        release="gain-v1.1.0",
        url=f"https://github.com/{REPOSITORY}/releases/download/gain-v1.1.0/gain.zip",
        sha256="d" * 64,
    )
    local = [entry(i) for i in range(cached_count)]
    documents = snapshot([entry(i) for i in range(12)], snapshot_id="online")
    requests = []

    class Online(Live):
        def request(self, path):
            requests.append(path)
            return {"sha": "d" * 40}

        def document(self, _repo, name, _commit, *, max_size):
            return documents[name]

    service = search(tmp_path, local, [latest], Online())
    service.official.bundled = authority([original]).read
    # Another tab can be refreshing the shared cache when this search begins.
    with ThreadPoolExecutor(max_workers=1) as worker, service.cache.lock:
        first = worker.submit(
            service.start, "", "module", 10, refresh=True, local_first=True
        ).result(timeout=5)
    assert not requests and first["online_pending"] and first["cache"]["commit"] == "c" * 40
    assert [e["package_id"] for e in first["entries"]] == [
        e["package_id"] for e in [*local, original]
    ]
    assert first["entries"][-1]["official"]
    after = service.page(first["next_cursor"])
    assert not after.get("online_pending") and after["cache"]["commit"] == "d" * 40
    assert len(requests) == 1
    assert len({row["package_id"] for page in (first, after) for row in page["entries"]}) == 10
    replacement = after["entries"][0]
    assert replacement["version"] == "1.1.0" and replacement["official"]
    assert service.selection(replacement["selection_id"])["declaration"] == latest["declaration"]
    assert service.page(first["next_cursor"]) == after
    final = service.page(after["next_cursor"])
    assert final["page_size"] == 10 and len(final["entries"]) == 3
    assert not final["has_more"]


def test_search_api_serves_bundled_modules_before_an_offline_network_request(tmp_path):
    service = WebService(tmp_path)
    calls = []

    def offline(*args, **kwargs):
        calls.append(args)
        raise CatalogUnavailable("github_unavailable")

    service.official.opener = offline
    network = SimpleNamespace(request=offline, search=offline)
    service.package_search.client_factory = lambda: network
    with client(service) as c:
        login(c)
        response = c.post(
            "/api/v1/packages/search",
            json={"query": "DPDFNet", "kind": "module", "local_first": True},
        )
        assert response.status_code == 200 and not calls
        first = response.json()
        assert first["online_pending"] and first["cache"]["state"] == "empty"
        assert [e["package_id"] for e in first["entries"] if e["official"]] == [
            "org.obliviousmic.denoise"
        ]
        response = c.post("/api/v1/packages/search", json={"cursor": first["next_cursor"]})
        assert response.status_code == 200 and calls
        online = response.json()
        assert not online["entries"] and online["errors"] == ["github_unavailable"]
        assert online["next_cursor"]
        assert c.post("/api/v1/packages/search", json={"local_first": "yes"}).status_code == 400


def test_search_api_uses_persistent_preference_and_rejects_expired_cursors(tmp_path):
    service = WebService(tmp_path)
    service.package_search = search(tmp_path, [entry(i) for i in range(30)])
    with client(service) as c:
        assert c.post("/api/v1/packages/search", json={"query": ""}).status_code == 401
        login(c)
        first = c.post("/api/v1/packages/search", json={"query": ""}).json()
        assert first["page_size"] == 20
        assert c.put("/api/v1/preferences", json={"search_page_size": 10}).status_code == 200
        next_page = c.post("/api/v1/packages/search", json={"cursor": first["next_cursor"]}).json()
        assert next_page["page_size"] == 20 and len(next_page["entries"]) == 10
        assert c.post("/api/v1/packages/search", json={"query": ""}).json()["page_size"] == 10
        for size in [True, 0, 30, "20"]:
            assert c.put("/api/v1/preferences", json={"search_page_size": size}).status_code == 400
        assert (
            c.post("/api/v1/packages/search", json={"cursor": "unknown"}).json()["error"]
            == "package_search_expired"
        )
        assert (
            c.post(
                "/api/v1/packages/search", json={"cursor": first["next_cursor"], "query": "bad"}
            ).status_code
            == 400
        )

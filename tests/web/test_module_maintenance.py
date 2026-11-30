import copy
import json
from threading import Event

import pytest

from obliviousmic.jobs import Cancelled, JobFailed
from obliviousmic.storage import atomic_json
from obliviousmic.web.service import WebService
from tests.graph.test_endpoints import graph
from tests.web.test_api import bundle, client, login, wait
from tests.web.test_catalog import environment


def install_versions(service, folder):
    for number in range(1, 5):
        service.plugins.install(bundle(folder / f"{number}.zip", f"{number}.0.0"), trusted=True)


def test_cleanup_preserves_inactive_preview_applied_graph_newest_and_shared_data(tmp_path):
    service = WebService(tmp_path / "data")
    install_versions(service, tmp_path)
    entry = service.workspaces.create("Saved draft")
    config = service.workspaces.load(entry["profile_id"])
    definition = graph(
        [("mic", "core.capture"), ("gain", "example.gain"), ("out", "core.device_sink")],
        [("mic.audio", "gain.audio"), ("gain.audio", "out.audio")],
    )
    definition["nodes"][1]["module_version"] = "2.0.0"
    service.workspaces.save(
        entry["profile_id"], {"graph": definition}, expected_revision=config["revision"]
    )
    definition["nodes"][1]["module_version"] = "3.0.0"
    tx = service.manager.stage(definition, expected_revision=service.manager.revision)
    service.manager.request_commit(tx.id, idle=True)
    shared = service.root / "modules/example.gain/resources/shared.json"
    atomic_json(shared, {"fixture": True})
    before = shared.read_bytes()
    with client(service) as c:
        assert c.post("/api/v1/modules/cleanup-old", json={}).status_code == 401
        login(c)
        result = c.post("/api/v1/modules/cleanup-old", json={}).json()
        assert result["removed"] == [{"module_id": "example.gain", "version": "1.0.0"}]
        assert {r["version"] for r in result["skipped"]} == {"2.0.0", "3.0.0"}
        assert all(r["reason"] == "referenced" for r in result["skipped"])
        assert not (service.plugins.folder / "example.gain/1.0.0").exists()
        assert shared.read_bytes() == before
        assert service.registry.get("example.gain").manifest.document["module_version"] == "4.0.0"
        assert not list(service.plugins.folder.glob(".uninstall-*"))


def test_cleanup_protects_unsaved_editor_active_version_and_running_jobs(tmp_path):
    service = WebService(tmp_path / "data")
    install_versions(service, tmp_path)
    service.plugins.activate("example.gain", "2.0.0")
    with client(service) as c:
        login(c)
        protected = [{"module_id": "example.gain", "version": "1.0.0"}]
        release, entered = Event(), Event()

        def operation(job):
            entered.set()
            assert release.wait(5)

        record = service.jobs.submit("fixture", operation)
        try:
            assert entered.wait(2)
            result = c.post(
                "/api/v1/modules/cleanup-old", json={"protected_versions": protected}
            ).json()
            assert not result["removed"]
            assert {x["reason"] for x in result["skipped"]} == {"referenced", "active", "busy"}
        finally:
            release.set()
            wait(service, record)
        result = c.post(
            "/api/v1/modules/cleanup-old", json={"protected_versions": protected}
        ).json()
        assert [x["version"] for x in result["removed"]] == ["3.0.0"]
        assert (
            c.post("/api/v1/modules/cleanup-old", json={"protected_versions": "bad"}).status_code
            == 400
        )


def test_update_all_only_downloads_previously_installed_official_modules(tmp_path):
    host, job, item, calls = environment(tmp_path)
    host.plugins.discover = lambda: [
        {"module_id": item["module_id"], "version": "1.0.0", "active": True},
        {"module_id": "example.gain", "version": "1.0.0", "active": True},
    ]
    result = host.update_installed(job)
    assert result["updated"] == [{"module_id": item["module_id"], "version": "1.1.0"}]
    assert result["skipped"] == [{"module_id": "example.gain", "reason": "no_source"}]
    assert calls == [{"trusted": True, "official": True}, "prepared"]


@pytest.mark.parametrize("case", ["current", "newer", "conflict", "incompatible"])
def test_update_all_never_downgrades_or_reinstalls_or_overwrites_conflicting_packages(
    tmp_path, case
):
    host, job, item, calls = environment(tmp_path)
    row = {
        "module_id": item["module_id"],
        "version": "1.1.0",
        "active": True,
        "bundle_sha256": item["sha256"],
    }
    if case == "newer":
        row["version"] = "2.0.0"
    if case == "conflict":
        row["bundle_sha256"] = "0" * 64
    host.plugins.discover = lambda: [row]
    if case == "incompatible":
        catalog = copy.deepcopy(host.read())
        catalog["modules"][0]["compatible"] = False
        host.read = lambda: catalog
    if case == "conflict":
        with pytest.raises(JobFailed) as caught:
            host.update_installed(job)
        assert caught.value.result["failed"][0]["reason"] == "package_conflict"
    else:
        result = host.update_installed(job)
        assert not result["updated"]
        assert result["unchanged"] if case == "current" else result["skipped"]
    assert not calls


def test_update_partial_failures_are_sanitized_and_do_not_discard_other_successes(tmp_path):
    host, job, item, calls = environment(tmp_path)
    item["compatible"] = True
    second = {**item, "module_id": "org.obliviousmic.tts"}
    host.read = lambda: {"modules": [item, second]}
    host.plugins.discover = lambda: [
        {"module_id": x["module_id"], "version": "1.0.0", "active": True} for x in [item, second]
    ]

    def install(entry, job):
        if entry["module_id"] == item["module_id"]:
            raise OSError("private provider details and key")
        return {}

    host._install_item = install
    with pytest.raises(JobFailed) as caught:
        host.update_installed(job)
    assert caught.value.result["updated"][0]["module_id"] == second["module_id"]
    assert "private" not in json.dumps(caught.value.result)
    job.checkpoint = lambda: (_ for _ in ()).throw(Cancelled())
    with pytest.raises(Cancelled):
        host.update_installed(job)


def test_batch_update_api_requires_auth_trust_and_rejects_duplicate_running_batch(tmp_path):
    service = WebService(tmp_path)
    entered, release = Event(), Event()

    def operation(job):
        entered.set()
        assert release.wait(5)
        return {"updated": [], "unchanged": [], "skipped": [], "failed": []}

    service.official.update_installed = operation
    with client(service) as c:
        path = "/api/v1/modules/update-all"
        assert c.post(path, json={"trusted": True}).status_code == 401
        login(c)
        assert c.post(path, json={}).status_code == 400
        record = c.post(path, json={"trusted": True}).json()
        try:
            assert entered.wait(2)
            assert c.post(path, json={"trusted": True}).status_code == 400
        finally:
            release.set()
            assert wait(service, record)["state"] == "completed"

import copy
import hashlib
import io
import json
import zipfile
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace

import numpy as np
import pytest

from obliviousmic.endpoint_devices import EndpointDeviceHost
from obliviousmic.jobs import JobManager
from obliviousmic.web.service import WebService
from tests.graph.test_endpoints import graph
from tests.web.test_api import bundle, client, login, wait
from tests.web.test_endpoint_devices import Backend, until
from tests.web.test_themes import package


def test_publication_keeps_jobs_responsive_and_waiting_commit_cancellable(tmp_path):
    jobs = JobManager(root=tmp_path)
    entered, release, waiting = Event(), Event(), Event()

    def first(ctx):
        def publish():
            ctx.commit(lambda: None)  # Nested publication must keep the outer guard.
            entered.set()
            assert release.wait(10)

        return ctx.commit(publish)

    def second(ctx):
        waiting.set()
        return ctx.commit(lambda: pytest.fail("cancelled publication ran"))

    try:
        one = jobs.submit("package_install", first)
        assert entered.wait(3)
        with ThreadPoolExecutor(1) as requests:
            snapshot = requests.submit(jobs.get, one["job_id"]).result(timeout=3)
            assert snapshot["committing"]
            assert not jobs.cancel(one["job_id"])["phase"] == "cancelling"
            two = requests.submit(jobs.submit, "package_install", second).result(timeout=3)
            assert waiting.wait(3)
            assert jobs.cancel(two["job_id"])["phase"] == "cancelling"
            for kind in ("graph_transaction", "endpoint_device_start", "device_stop"):
                control = jobs.submit(kind, lambda ctx: ctx.commit(lambda: "responsive"))
                jobs.futures[control["job_id"]].result(timeout=3)
                assert jobs.get(control["job_id"])["state"] == "completed"
        release.set()
        jobs.futures[one["job_id"]].result(timeout=3)
        jobs.futures[two["job_id"]].result(timeout=3)
        assert jobs.get(one["job_id"])["state"] == "completed"
        assert jobs.get(two["job_id"])["state"] == "cancelled"
    finally:
        release.set()
        jobs.close()


def test_install_pool_is_bounded_and_same_package_reuses_active_job(tmp_path):
    jobs = JobManager(root=tmp_path, max_active=3, installation_workers=2)
    started = [Event(), Event()]
    release = Event()

    def blocking(ctx, index):
        started[index].set()
        assert release.wait(10)

    try:
        target = {"package_type": "module", "package_id": "example.one", "version": "1.0.0"}
        one = jobs.submit("package_install", lambda ctx: blocking(ctx, 0), target=target)
        assert started[0].wait(3)
        duplicate = jobs.submit(
            "package_install", lambda ctx: None, target={**target, "version": "2.0.0"}
        )
        assert duplicate["job_id"] == one["job_id"]
        two = jobs.submit("package_install", lambda ctx: blocking(ctx, 1))
        assert started[1].wait(3)
        queued = jobs.submit("package_install", lambda ctx: None)
        assert jobs.get(queued["job_id"])["state"] == "queued"
        with pytest.raises(ValueError, match="installation job queue is full"):
            jobs.submit("package_install", lambda ctx: None)
        for kind in ("graph_transaction", "endpoint_device_start", "device_stop"):
            control = jobs.submit(kind, lambda ctx: None)
            jobs.futures[control["job_id"]].result(timeout=3)
            assert jobs.get(control["job_id"])["state"] == "completed"
        jobs.cancel(queued["job_id"])
        release.set()
        for record in (one, two, queued):
            jobs.futures[record["job_id"]].result(timeout=3)
        assert jobs.get(queued["job_id"])["state"] == "cancelled"
    finally:
        release.set()
        jobs.close()


def remote_module(tmp_path, name):
    path = bundle(tmp_path / (name + ".zip"))
    with zipfile.ZipFile(path) as archive:
        files = {item: archive.read(item) for item in archive.namelist()}
    document = json.loads(files["obliviousmic.module.json"])
    mid = "example." + name
    document.update(module_id=mid, repository=f"https://github.com/Alice/{name}")
    model = ("synthetic " + name).encode()
    resource = {
        "id": "model",
        "module_id": mid,
        "source_model_id": name,
        "sha256": hashlib.sha256(model).hexdigest(),
        "bytes": len(model),
        "license": "MIT",
        "source_url": f"https://example.com/{name}",
        "download_url": f"https://example.com/{name}.bin",
        "auto_download": True,
        "redistribution": "allowed",
        "format": "binary",
    }
    files["obliviousmic.module.json"] = json.dumps(document).encode()
    files["resources.json"] = json.dumps({"resources_version": 1, "assets": [resource]}).encode()
    with zipfile.ZipFile(path, "w") as archive:
        for item, data in files.items():
            archive.writestr(item, data)
    data = path.read_bytes()
    distribution = {
        "repository_id": 7,
        "release_id": 8,
        "asset_id": 9,
        "release": "v1.0.0",
        "url": f"https://github.com/Alice/{name}/releases/download/v1.0.0/module.zip",
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
    }
    selected = {
        "package_type": "module",
        "package_id": mid,
        "version": "1.0.0",
        "official": False,
        "declaration": {**document, "distribution": distribution},
        "source": {
            "repository_id": 7,
            "repository": "Alice/" + name,
            "owner": "Alice",
            "owner_id": 17,
            "commit": "a" * 40,
            "declaration_path": "obliviousmic.module.json",
            "release_id": 8,
            "asset_id": 9,
        },
    }
    return selected, data, model, resource, path


@pytest.mark.parametrize("paused_phase", ["download", "prepare"])
def test_graph_can_be_created_applied_and_run_during_install(tmp_path, paused_phase):
    service = WebService(tmp_path / "data")
    selected, data, model, resource, _ = remote_module(tmp_path, "slow")
    service.package_search.selection = lambda _: copy.deepcopy(selected)
    service.package_search.client_factory = lambda: SimpleNamespace(
        repository=lambda name: {"id": 7, "full_name": name},
        candidate=lambda *_a, **_k: copy.deepcopy(selected),
    )
    entered, release = Event(), Event()

    def pause():
        entered.set()
        assert release.wait(10)

    def opener(request, **_):
        is_model = request.full_url == resource["download_url"]
        if paused_phase == "download" and not is_model:
            pause()
        response = io.BytesIO(model if is_model else data)
        response.geturl = lambda: request.full_url
        return response

    service.package_installer.opener = service.setup.opener = opener
    prepare = service.setup._prepare_resources

    def paused_prepare(*args):
        if paused_phase == "prepare":
            pause()
        return prepare(*args)

    service.setup._prepare_resources = paused_prepare
    document = graph(
        [("mic", "core.capture"), ("gain", "core.volume"), ("speaker", "core.device_sink")],
        [("mic.audio", "gain.audio"), ("gain.audio", "speaker.audio")],
    )
    with client(service) as c:
        login(c)
        try:
            install = c.post(
                "/api/v1/packages/install", json={"selection_id": "slow", "trusted": True}
            )
            assert install.status_code == 200, install.text
            assert entered.wait(3)
            created = c.post("/api/v1/processing-graphs", json={"name": "During install"})
            assert created.status_code == 200, created.text
            pid = created.json()["profile_id"]
            activated = c.post("/api/v1/workspace/activate", json={"profile_id": pid})
            assert activated.status_code == 200, activated.text
            assert activated.json()["active_profile_id"] == pid
            c.headers["X-Workspace-Id"] = pid
            applied = c.post(
                "/api/v1/processing-graphs/save-apply",
                json={"change": {"graph": document}, "expected_revision": 0, "runtime_revision": 0},
            )
            assert applied.status_code == 200, applied.text
            job = wait(service, applied.json()["job"])
            assert job["state"] == "completed" and job["result"]["state"] == "COMMITTED", job
            host = service.endpoint_devices = EndpointDeviceHost(service.manager, Backend())
            started = c.post(
                "/api/v1/endpoint-devices/start",
                json={"inputs": {"mic": 1}, "outputs": {"speaker": 2}},
            )
            assert started.status_code == 200, started.text
            assert wait(service, started.json())["result"]["state"] == "running"
            samples = np.full((1600, 1), 0.1, np.float32)
            host.inputs["mic"]["stream"].options["callback"](samples, len(samples), None, False)
            until(lambda: host.outputs["speaker"]["ring"].count > 0)
            assert service.jobs.get(install.json()["job_id"])["state"] == "running"
            with pytest.raises(ValueError, match="not registered"):
                service.registry.get(selected["package_id"])
            runtime = service.manager.active
            release.set()
            assert wait(service, install.json())["state"] == "completed"
            assert service.registry.get(selected["package_id"])
            assert host.state == "running" and service.manager.active is runtime
        finally:
            release.set()


@pytest.mark.parametrize("finish", ["success", "cancel", "corrupt"])
def test_slow_model_download_does_not_block_another_module_theme_or_api(tmp_path, finish):
    service = WebService(tmp_path / "data")
    selected, payloads, resources = {}, {}, {}
    for name in ("slow", "fast"):
        choice, data, model, resource, path = remote_module(tmp_path, name)
        selected[name] = choice
        payloads[choice["declaration"]["distribution"]["url"]] = data
        resources[resource["download_url"]] = model
    remote = SimpleNamespace(
        repository=lambda name: {"id": 7, "full_name": name},
        candidate=lambda repository, *_a, **_k: copy.deepcopy(
            selected[repository["full_name"].split("/")[-1]]
        ),
    )
    service.package_search.selection = lambda key: copy.deepcopy(selected[key])
    service.package_search.client_factory = lambda: remote
    entered, release = Event(), Event()

    class Response(io.BytesIO):
        def read(self, count=-1):
            if self.geturl().endswith("slow.bin") and self.tell() == 0:
                entered.set()
                assert release.wait(10)
            return super().read(count)

    def opener(request, **_):
        content = payloads.get(request.full_url, resources.get(request.full_url))
        if finish == "corrupt" and request.full_url.endswith("slow.bin"):
            content = b"x" * len(content)
        response = Response(content)
        response.geturl = lambda: request.full_url
        return response

    service.package_installer.opener = opener
    service.setup.opener = opener
    try:
        with client(service) as c:
            login(c)
            slow = c.post(
                "/api/v1/packages/install", json={"selection_id": "slow", "trusted": True}
            ).json()
            assert entered.wait(3)
            duplicate_upload = c.post(
                "/api/v1/uploads",
                data={"kind": "bundle"},
                files={
                    "file": (
                        "duplicate.zip",
                        (tmp_path / "slow.zip").read_bytes(),
                        "application/zip",
                    )
                },
            ).json()
            duplicate = c.post(
                "/api/v1/packages/install",
                json={"file_id": duplicate_upload["file_id"], "trusted": True},
            ).json()
            assert duplicate["job_id"] == slow["job_id"]
            assert duplicate_upload["file_id"] not in service.uploads
            fast = c.post(
                "/api/v1/packages/install", json={"selection_id": "fast", "trusted": True}
            ).json()
            theme_upload = c.post(
                "/api/v1/uploads",
                data={"kind": "bundle"},
                files={"file": ("theme.zip", package().getvalue(), "application/zip")},
            ).json()
            theme = c.post(
                "/api/v1/packages/install", json={"file_id": theme_upload["file_id"]}
            ).json()
            for record in (fast, theme):
                service.jobs.futures[record["job_id"]].result(timeout=3)
                assert service.jobs.get(record["job_id"])["state"] == "completed"
            assert c.get("/api/v1/jobs").status_code == 200
            assert c.get("/api/v1/modules").status_code == 200
            assert not service.jobs.get(slow["job_id"])["committed"]
            if finish == "cancel":
                service.jobs.cancel(slow["job_id"])
            release.set()
            result = wait(service, slow)
            assert (
                result["state"]
                == {"success": "completed", "cancel": "cancelled", "corrupt": "failed"}[finish]
            )
            mids = {p["module_id"] for p in service.plugins.discover()}
            assert "example.fast" in mids
            assert ("example.slow" in mids) == (finish == "success")
            bindings = service.setup.bindings()
            assert "example.fast" in bindings
            assert ("example.slow" in bindings) == (finish == "success")
            assert any(t["id"] == "test-theme" for t in service.themes.records())
            for folder in ("package-downloads", "resource-downloads"):
                assert not list((service.root / "state" / folder).iterdir())
    finally:
        release.set()

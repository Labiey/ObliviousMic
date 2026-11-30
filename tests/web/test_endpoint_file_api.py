import json
from threading import Event

import numpy as np
import pytest

from obliviousmic.endpoint_devices import EndpointDeviceHost
from obliviousmic.web.service import WebService
from tests.graph.test_endpoints import graph
from tests.web.test_api import client, login, wait, wav
from tests.web.test_endpoint_devices import Backend, until


def prepare(tmp_path):
    service = WebService(tmp_path)
    doc = graph(
        [("file", "core.file_source"), ("out", "core.device_sink")], [("file.audio", "out.audio")]
    )
    tx = service.manager.stage(doc, expected_revision=0)
    service.manager.request_commit(tx.id, idle=True)
    service.endpoint_devices = EndpointDeviceHost(service.manager, Backend())
    service.endpoint_devices.list = lambda: []
    return service


def test_http_file_session_owns_upload_through_eof_and_reports_no_paths(tmp_path):
    service = prepare(tmp_path)
    with client(service) as c:
        login(c)
        inventory = c.get("/api/v1/endpoint-devices").json()
        assert inventory["endpoint_types"]["file"] == "core.file_source"
        assert not inventory["unsupported_endpoints"]
        file_id = c.post("/api/v1/uploads", files={"file": ("private.wav", wav())}).json()[
            "file_id"
        ]
        path = service.upload_path(file_id)
        record = c.post(
            "/api/v1/endpoint-devices/start",
            json={"inputs": {}, "outputs": {"out": 1}, "files": {"file": file_id}},
        ).json()
        assert wait(service, record)["state"] == "completed"
        host = service.endpoint_devices
        until(lambda: host.outputs["out"]["eos"])
        assert file_id not in service.uploads and not path.exists()
        out = np.empty((2048, 1), np.float32)
        host.outputs["out"]["stream"].options["callback"](out, len(out), None, False)
        assert host.outputs["out"]["played"] == 1601
        metrics = c.get("/api/v1/metrics").text
        saved = json.dumps(service.jobs.list())
        routes = service.workspaces.path_for(None).read_text("utf-8")
        assert all(
            str(path) not in value and file_id not in value for value in (metrics, saved, routes)
        )
        assert wait(service, c.post("/api/v1/endpoint-devices/stop").json())["state"] == "completed"


def test_http_paths_are_rejected_and_failed_start_cleans_claimed_file(tmp_path):
    service = prepare(tmp_path)
    with client(service) as c:
        login(c)
        file_id = c.post("/api/v1/uploads", files={"file": ("input.wav", wav())}).json()["file_id"]
        path = service.upload_path(file_id)
        missing = c.post("/api/v1/endpoint-devices/start", json={"files": {"file": file_id}})
        assert missing.status_code == 400 and path.exists() and file_id in service.uploads
        response = c.post(
            "/api/v1/endpoint-devices/start",
            json={"inputs": {}, "outputs": {"out": 1}, "files": {"file": {"path": str(path)}}},
        )
        assert response.status_code == 400 and path.exists() and not service.jobs.list()
        response = c.post(
            "/api/v1/endpoint-devices/start",
            json={"inputs": {}, "outputs": {"out": -1}, "files": {"file": file_id}},
        )
        assert wait(service, response.json())["state"] == "failed"
        assert file_id not in service.uploads and not path.exists()


def test_cancelled_queued_session_releases_the_upload_without_opening_streams(tmp_path):
    service = prepare(tmp_path)
    release = Event()
    with client(service) as c:
        login(c)
        service.jobs.device_pool.submit(release.wait, 3)
        try:
            file_id = c.post("/api/v1/uploads", files={"file": ("input.wav", wav())}).json()[
                "file_id"
            ]
            path = service.upload_path(file_id)
            response = c.post(
                "/api/v1/endpoint-devices/start",
                json={"inputs": {}, "outputs": {"out": 1}, "files": {"file": file_id}},
            )
            job = response.json()
            assert job["state"] == "queued" and file_id not in service.uploads and path.exists()
            assert c.post("/api/v1/jobs/" + job["job_id"] + "/cancel").status_code == 200
            release.set()
            assert wait(service, job)["state"] == "cancelled"
            until(lambda: not path.exists())
            assert not service.endpoint_devices.outputs
        finally:
            release.set()


def test_shared_upload_is_kept_until_every_endpoint_releases_it(tmp_path):
    service = prepare(tmp_path)
    try:
        doc = graph(
            [
                ("a", "core.file_source"),
                ("b", "core.file_source"),
                ("x", "core.sink"),
                ("y", "core.sink"),
            ],
            [("a.audio", "x.audio"), ("b.audio", "y.audio")],
        )
        doc["revision"] = 2
        tx = service.manager.stage(doc, expected_revision=1)
        service.manager.request_commit(tx.id, idle=True)
        path = tmp_path / "upload.wav"
        path.write_bytes(wav())
        file_id = service.register_upload(path)
        paths, release = service.claim_endpoint_files({"a": file_id, "b": file_id})
        assert paths["a"] == paths["b"] == path
        release("a")
        assert path.exists()
        release("b")
        assert not path.exists()
        release()
        with pytest.raises(ValueError):
            service.claim_endpoint_files({"a": file_id})
    finally:
        service.close()

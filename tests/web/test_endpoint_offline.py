import json

from obliviousmic.web.service import WebService
from tests.graph.test_endpoints import graph
from tests.web.test_api import client, login, wait, wav


def document():
    return graph(
        [
            ("source", "core.file_source"),
            ("text", "core.text_source"),
            ("a", "core.file_sink"),
            ("b", "core.file_sink"),
            ("captions", "core.text_sink"),
        ],
        [("source.audio", "a.audio"), ("source.audio", "b.audio"), ("text.text", "captions.text")],
    )


def test_named_job_downloads_restart_and_private_upload_ownership(tmp_path):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        file_id = c.post("/api/v1/uploads", files={"file": ("input.wav", wav())}).json()["file_id"]
        original = service.upload_path(file_id)
        text = "private transcript with 中文 and 日本語"
        response = c.post(
            "/api/v1/offline-endpoint-jobs",
            json={
                "graph": document(),
                "inputs": {"source": {"file_id": file_id}, "text": {"text": text}},
            },
        )
        assert response.status_code == 200, response.text
        result = wait(service, response.json())
        assert result["state"] == "completed", result
        assert file_id not in service.uploads and not original.exists()
        outputs = result["result"]["outputs"]
        assert len(outputs) == 3
        for output in outputs:
            response = c.get("/api/v1/downloads/" + output["output_id"])
            assert response.status_code == 200
            if output["endpoint"] == "captions":
                assert json.loads(response.content)["value"]["text"] == text
        report_id = result["result"]["report_id"]
        report = c.get("/api/v1/downloads/" + report_id)
        assert text not in report.text and str(tmp_path) not in report.text
        assert text not in json.dumps(service.jobs.list(), ensure_ascii=False)
        saved = list((tmp_path / "state" / "job-records").glob("*.json"))
        assert saved and all(text not in path.read_text("utf-8") for path in saved)
    restored = WebService(tmp_path)
    with client(restored) as c:
        login(c)
        assert c.get("/api/v1/downloads/" + report_id).status_code == 200
        assert all(
            c.get("/api/v1/downloads/" + item["output_id"]).status_code == 200 for item in outputs
        )


def test_rejects_http_paths_and_failed_job_cleans_claimed_upload(tmp_path):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        file_id = c.post("/api/v1/uploads", files={"file": ("input.wav", wav())}).json()["file_id"]
        path = service.upload_path(file_id)
        response = c.post(
            "/api/v1/offline-endpoint-jobs",
            json={
                "graph": document(),
                "inputs": {"source": {"path": str(path)}},
            },
        )
        assert response.status_code == 400 and path.exists() and not service.jobs.list()
        response = c.post(
            "/api/v1/offline-endpoint-jobs",
            json={
                "graph": document(),
                "inputs": {"wrong": {"file_id": file_id}, "text": {"text": ""}},
            },
        )
        record = wait(service, response.json())
        assert record["state"] == "failed"
        assert file_id not in service.uploads and not path.exists()
        assert not service.downloads
        assert not list((tmp_path / "state" / "jobs").glob("*"))

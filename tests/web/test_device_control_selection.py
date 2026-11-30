import pytest

from obliviousmic.endpoint_devices import EndpointDeviceHost
from obliviousmic.web.service import WebService
from tests.graph.test_endpoints import graph
from tests.web.test_api import client, login, wait
from tests.web.test_endpoint_devices import Backend


@pytest.mark.parametrize("kind", ["legacy", "capture", "multiple", "text"])
def test_metrics_select_controls_from_the_applied_graph_and_keep_legacy_guard(tmp_path, kind):
    service = WebService(tmp_path)
    if kind == "text":
        doc = graph(
            [("text", "core.text_source"), ("captions", "core.text_sink")],
            [("text.text", "captions.text")],
        )
    elif kind == "multiple":
        doc = graph(
            [("a", "core.source"), ("b", "core.source"), ("x", "core.sink"), ("y", "core.sink")],
            [("a.audio", "x.audio"), ("b.audio", "y.audio")],
        )
    else:
        doc = graph(
            [
                ("mic", "core.capture" if kind == "capture" else "core.source"),
                ("out", "core.device_sink" if kind == "capture" else "core.sink"),
            ],
            [("mic.audio", "out.audio")],
        )
    with client(service) as c:
        login(c)
        assert c.get("/api/v1/metrics").json()["requires_named_device_controls"] is False
        # A draft alone must not change the host for the currently applied graph.
        service.save_draft(doc)
        assert c.get("/api/v1/metrics").json()["requires_named_device_controls"] is False
        tx = service.manager.stage(doc, expected_revision=0)
        assert tx.state == "READY", tx.error
        service.manager.request_commit(tx.id, idle=True)
        assert c.get("/api/v1/metrics").json()["requires_named_device_controls"] is (
            kind != "legacy"
        )
        if kind == "legacy":
            service.require_legacy_device_graph()
        else:
            response = c.post("/api/v1/devices/start")
            assert response.status_code == 400 and "use named endpoint" in response.text
        if kind == "capture":
            service.endpoint_devices = EndpointDeviceHost(service.manager, Backend())
            job = c.post(
                "/api/v1/endpoint-devices/start", json={"inputs": {"mic": 1}, "outputs": {"out": 2}}
            )
            result = wait(service, job.json())
            assert result["state"] == "completed" and result["result"]["state"] == "running"
            job = c.post("/api/v1/endpoint-devices/stop")
            assert wait(service, job.json())["result"]["state"] == "stopped"

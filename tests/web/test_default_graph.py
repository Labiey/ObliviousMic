import copy
import json

import numpy as np

from obliviousmic.endpoint_devices import EndpointDeviceHost
from obliviousmic.web.service import WebService
from tests.graph.test_transactions import graph
from tests.web.test_api import client, login, wait
from tests.web.test_endpoint_devices import Backend, until


def test_fresh_install_matches_new_graph_and_runs_named_device_endpoints(tmp_path):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        initial = c.get("/api/v1/workspace").json()["configuration"]["graph"]
        assert initial["nodes"] == [
            {"id": "capture_1", "type": "core.capture"},
            {"id": "device_sink_1", "type": "core.device_sink"},
        ]
        assert initial["edges"] == [{"from": "capture_1.audio", "to": "device_sink_1.audio"}]
        created = c.post("/api/v1/processing-graphs", json={"name": "New"}).json()
        assert service.workspaces.load(created["profile_id"])["graph"] == initial
        applied = c.post(
            "/api/v1/processing-graphs/save-apply",
            json={"change": {"graph": initial}, "expected_revision": 0, "runtime_revision": 0},
        )
        assert applied.status_code == 200, applied.text
        assert wait(service, applied.json()["job"])["state"] == "completed"
        assert service.requires_named_device_controls
        host = service.endpoint_devices = EndpointDeviceHost(service.manager, Backend())
        started = c.post(
            "/api/v1/endpoint-devices/start", json={"graph_revision": service.manager.revision}
        )
        assert started.status_code == 200, started.text
        assert wait(service, started.json())["result"]["state"] == "running"
        assert host.inputs["capture_1"]["stream"].options["device"] is None
        assert host.outputs["device_sink_1"]["stream"].options["device"] is None
        host.inputs["capture_1"]["stream"].options["callback"](
            np.full((4000, 1), 0.2, np.float32), 4000, None, False
        )
        until(lambda: host.outputs["device_sink_1"]["ring"].count >= 2240)
        output = np.empty((1000, 1), np.float32)
        host.outputs["device_sink_1"]["stream"].options["callback"](output, 1000, None, False)
        np.testing.assert_allclose(output[100:], 0.2, atol=0.001)
        assert wait(service, c.post("/api/v1/endpoint-devices/stop").json())["state"] == "completed"
    restored = WebService(tmp_path)
    try:
        assert restored.requires_named_device_controls
        assert [n["type"] for n in restored.workspace()["configuration"]["graph"]["nodes"]] == [
            "core.capture",
            "core.device_sink",
        ]
    finally:
        restored.close()


def test_existing_saved_graph_is_not_replaced_by_new_install_template(tmp_path):
    service = WebService(tmp_path)
    existing = graph(config={"target_lufs": -23})
    try:
        service.save_configuration({"graph": existing}, 0)
        before = copy.deepcopy(service.workspace()["configuration"])
        disk = service.workspaces.path_for(None).read_bytes()
    finally:
        service.close()
    restored = WebService(tmp_path)
    try:
        assert restored.workspace()["configuration"] == before
        assert restored.workspaces.path_for(None).read_bytes() == disk
        assert json.loads(disk)["graph"]["nodes"][1]["type"] == "org.obliviousmic.loudness"
    finally:
        restored.close()

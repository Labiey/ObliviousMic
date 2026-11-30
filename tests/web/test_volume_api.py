import numpy as np

from obliviousmic.web.service import WebService
from tests.graph.test_transactions import graph, packet
from tests.web.test_api import client, login, wait


def test_native_volume_catalog_default_preset_save_apply_and_live_gain(tmp_path):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        modules = c.get("/api/v1/modules").json()["modules"]
        module = next(m for m in modules if m["manifest"]["module_id"] == "core.volume")
        assert not module["missing_dependencies"]
        assert module["default_preset_id"]
        initial = service.presets.get("core.volume", module["default_preset_id"])
        assert initial["settings"]["volume"] == 1
        preset = service.presets.create(
            "core.volume", "Boost", {"volume": 6, "limiter_enabled": False}
        )
        definition = graph(kind="core.volume")
        definition["nodes"][1]["preset_id"] = preset["preset_id"]
        saved = service.save_configuration({"graph": definition}, 0)
        result = wait(service, service.graph_transaction(saved["graph"], 0, "warm"))
        assert result["result"]["state"] == "COMMITTED"
        url = "/api/v1/nodes/module/parameters"
        assert c.get(url).json()["settings"]["volume"] == 6
        assert (
            c.patch(url, json={"change": {"volume": 10}, "expected_revision": 0}).status_code == 200
        )
        service.manager.process(packet())
        output = service.manager.process(packet(1))
        np.testing.assert_allclose(output[-1].samples[-1], 0.1 * 10**1.67, rtol=1e-6)
        assert c.get(url).json()["settings"]["volume"] == 10
        assert (
            c.patch(url, json={"change": {"volume": 10.01}, "expected_revision": 1}).status_code
            == 400
        )
        assert (
            c.patch(
                url, json={"change": {"limiter_enabled": True}, "expected_revision": 1}
            ).status_code
            == 400
        )
        assert service.manager.active.state == "running"

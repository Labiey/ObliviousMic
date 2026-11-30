from obliviousmic.web.service import WebService
from tests.graph.test_transactions import graph, packet
from tests.web.test_api import client, login, wait


def test_inactive_and_unapplied_nodes_have_actionable_errors_without_starting_devices(tmp_path):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        for method in ("get", "patch"):
            kwargs = {"json": {"change": {"target_lufs": -24}, "expected_revision": 0}}
            response = getattr(c, method)(
                "/api/v1/nodes/module/parameters", **(kwargs if method == "patch" else {})
            )
            assert response.status_code == 400
            assert response.json()["error"] == "live_parameters_inactive"
        assert service.devices is None and service.endpoint_devices is None
        wait(service, service.graph_transaction(graph(), 0, "warm"))
        for method in ("get", "patch"):
            response = getattr(c, method)(
                "/api/v1/nodes/new_draft_node/parameters",
                **(kwargs if method == "patch" else {}),
            )
            assert response.status_code == 400
            assert response.json()["error"] == "live_parameters_node_not_applied"
        assert service.manager.parameter_state("module")["parameter_revision"] == 0


def test_loudness_hot_update_and_max_gain_reapply_are_distinct(tmp_path):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        wait(service, service.graph_transaction(graph(), 0, "warm"))
        url = "/api/v1/nodes/module/parameters"
        before = c.get(url).json()
        assert before["settings"]["max_gain_db"] == 12
        rejected = c.patch(url, json={"change": {"max_gain_db": 6}, "expected_revision": 0})
        assert rejected.status_code == 400
        assert c.get(url).json() == before
        assert (
            c.patch(url, json={"change": {"target_lufs": -24}, "expected_revision": 0}).status_code
            == 200
        )
        service.manager.process(packet())
        current = c.get(url).json()
        assert current["parameter_revision"] == 1
        assert current["settings"]["target_lufs"] == -24
        assert current["settings"]["max_gain_db"] == 12
        result = wait(
            service, service.graph_transaction(graph(2, config={"max_gain_db": 6}), 1, "warm")
        )
        assert result["result"]["state"] == "COMMITTED"
        assert c.get(url).json()["settings"]["max_gain_db"] == 6


def test_parameter_reads_and_writes_are_blocked_during_graph_switch(tmp_path):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        wait(service, service.graph_transaction(graph(), 0, "warm"))
        tx = service.manager.stage(graph(2), expected_revision=1)
        service.manager.request_commit(tx.id)
        url = "/api/v1/nodes/module/parameters"
        assert c.get(url).json()["error"] == "live_parameters_graph_switching"
        assert (
            c.patch(url, json={"change": {"target_lufs": -24}, "expected_revision": 0}).json()[
                "error"
            ]
            == "live_parameters_graph_switching"
        )

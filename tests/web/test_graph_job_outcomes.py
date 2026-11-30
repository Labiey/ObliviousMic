import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from obliviousmic.web.service import WebService
from tests.graph.test_transactions import graph, packet
from tests.web.test_api import wait
from tests.web.test_asset_options import add_core, environment
from tests.web.test_endpoint_devices import until


@pytest.mark.parametrize(
    "phase,code",
    [("requirements", "graph_resource_check_failed"), ("_prepare", "graph_prepare_failed")],
)
def test_rejection_is_failed_job_with_public_phase_and_no_private_exception_text(
    tmp_path, phase, code
):
    service = WebService(tmp_path)
    try:
        with patch.object(
            service.manager, phase, side_effect=ValueError("private path / fixture credential")
        ):
            result = wait(service, service.graph_transaction(graph(), 0, "warm"))
        assert result["state"] == "failed"
        assert result["result"]["state"] == "REJECTED"
        assert result["error_code"] == code
        assert "private path" not in json.dumps(result)
        assert service.manager.revision == service.manager.stable_revision == 0
    finally:
        service.close()


def test_persistence_rollback_is_failed_not_completed(tmp_path):
    service = WebService(tmp_path)
    try:
        wait(service, service.graph_transaction(graph(), 0, "warm"))
        with patch.object(
            service.manager.store, "save_stable", side_effect=OSError("fixture disk")
        ):
            result = wait(service, service.graph_transaction(graph(2), 1, "warm"))
        assert result["state"] == "failed" and result["result"]["state"] == "ROLLED_BACK"
        assert result["error_code"] == "graph_persistence_failed"
        assert service.manager.revision == service.manager.stable_revision == 1
    finally:
        service.close()


@pytest.mark.parametrize("stop_before_boundary", [False, True])
def test_pending_graph_job_only_completes_after_commit_or_idle_finish(
    tmp_path, stop_before_boundary
):
    service = WebService(tmp_path)
    host = SimpleNamespace(state="running", worker=None, stop=lambda: None)
    service.devices = host
    try:
        job = service.graph_transaction(graph(), 0, "warm")
        until(lambda: service.manager.pending is not None)
        assert service.jobs.get(job["job_id"])["state"] == "running"
        assert service.manager.stable_revision == 0
        if stop_before_boundary:
            host.state = "stopped"
        else:
            service.manager.process(packet())
            service.manager.persistence.result(timeout=3)
            service.manager.process(packet(1))
        service.jobs.futures[job["job_id"]].result(timeout=3)
        assert service.jobs.get(job["job_id"])["result"]["state"] == "COMMITTED"
        assert service.manager.stable_revision == 1
    finally:
        host.state = "stopped"
        service.close()


def test_template_cannot_override_private_runtime_and_automatic_core_is_valid(tmp_path):
    service, resources = environment(tmp_path)
    try:
        voice = service.create_voice("Fixture")["profile_id"]
        add_core(service, tmp_path, voice)
        document = graph(
            kind="example.separator",
            config={"profile_id": voice, "model_asset": resources[1]["sha256"]},
        )
        failed = wait(service, service.graph_transaction(document, 0, "warm"))
        assert failed["state"] == "failed"
        assert failed["error_code"] == "private_model_asset_unavailable"
        document["nodes"][1]["settings"]["model_asset"] = ""
        assert service.setup.graph(document, None) == document
    finally:
        service.close()

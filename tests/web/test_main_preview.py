import copy
from threading import Event
from unittest.mock import patch

import numpy as np
import pytest

from obliviousmic.endpoint_devices import EndpointDeviceHost
from obliviousmic.web.service import WebService
from tests.graph.test_transactions import graph, packet
from tests.web.test_api import client, login, wait
from tests.web.test_endpoint_devices import Backend, until


@pytest.mark.parametrize("rate", [16000, 48000])
def test_stopping_named_devices_keeps_main_applied_and_preview_matching(tmp_path, rate):
    class Negotiated(Backend):
        def check_input_settings(self, **options):
            if options["samplerate"] != rate:
                raise ValueError("unsupported rate")

        check_output_settings = check_input_settings

    service = WebService(tmp_path)
    try:
        definition = graph()
        definition["execution"] = "dag"
        definition["nodes"][0]["type"] = "core.capture"
        definition["nodes"][-1]["type"] = "core.device_sink"
        report = service.save_apply_graph({"graph": definition}, 0, 0)
        assert wait(service, report["job"])["state"] == "completed"
        host = EndpointDeviceHost(service.manager, Negotiated())
        service.endpoint_devices = host
        bindings = {"inputs": {"source": 1}, "outputs": {"sink": 2}}
        assert host.start(bindings)["state"] == "running"
        original = service.manager.store.main_path.read_bytes()
        assert service.graph_status()["state"] == "applied"
        assert host.stop()["state"] == "stopped"
        assert service.manager.report()["runtime"]["state"] == "idle"
        assert service.graph_status()["state"] == "applied"
        assert service.manager.store.main_path.read_bytes() == original
        assert service.manager.revision == (1 if rate == 16000 else 2)
        assert host.start(bindings)["state"] == "running"
        assert service.manager.report()["runtime"]["state"] == "running"
        assert service.graph_status()["state"] == "applied"
        assert host.stop()["state"] == "stopped"
        assert service.graph_status()["state"] == "applied"
        configuration = service.workspace()["configuration"]
        node = configuration["graph"]["nodes"][1]
        table = service.presets.get(node["type"], node["preset_id"])
        service.parameter_links.update(
            node["type"],
            node["preset_id"],
            {
                "settings": {**table["settings"], "target_lufs": -24},
            },
            table["revision"],
        )
        assert service.graph_status()["state"] == "saved_not_applied"
        assert service.manager.store.main_path.read_bytes() == original
    finally:
        service.close()


def test_actual_runtime_failure_is_not_mislabeled_as_normal_device_stop(tmp_path):
    service = WebService(tmp_path)
    try:
        report = service.save_apply_graph({"graph": graph()}, 0, 0)
        wait(service, report["job"])
        with patch.object(
            service.manager.active, "process", side_effect=ValueError("fixture failure")
        ):
            service.manager.process(packet())
        assert service.manager.report()["runtime"]["state"] == "safe"
        assert service.graph_status()["state"] == "not_applied"
    finally:
        service.close()


def test_failed_apply_after_stop_preserves_applied_main_without_reopening_runtime(tmp_path):
    service = WebService(tmp_path)
    try:
        definition = graph()
        definition["execution"] = "dag"
        definition["nodes"][0]["type"] = "core.capture"
        definition["nodes"][-1]["type"] = "core.device_sink"
        report = service.save_apply_graph({"graph": definition}, 0, 0)
        wait(service, report["job"])
        host = EndpointDeviceHost(service.manager, Backend())
        service.endpoint_devices = host
        host.start({"inputs": {"source": 1}, "outputs": {"sink": 2}})
        host.stop()
        main = service.manager.store.main_path.read_bytes()
        current = service.workspace()["configuration"]
        with patch.object(
            service.manager.store, "save_stable", side_effect=OSError("fixture write failure")
        ):
            report = service.save_apply_graph({"graph": current["graph"]}, current["revision"], 1)
            failed = wait(service, report["job"])
        assert failed["state"] == "failed"
        assert failed["result"]["state"] == "ROLLED_BACK"
        service.manager.control.submit(lambda: None).result(timeout=3)
        assert service.manager.report()["runtime"]["state"] == "idle"
        assert service.graph_status()["state"] == "applied"
        assert service.manager.store.main_path.read_bytes() == main
    finally:
        service.close()


def test_reopening_at_a_new_device_rate_preserves_main_context_and_live_values(tmp_path):
    class Negotiated(Backend):
        def check_input_settings(self, **options):
            if options["samplerate"] != 48000:
                raise ValueError("unsupported")

        check_output_settings = check_input_settings

    service = WebService(tmp_path)
    try:
        definition = graph()
        definition["execution"] = "dag"
        definition["nodes"][0]["type"] = "core.capture"
        definition["nodes"][-1].update(
            type="core.device_sink", settings={"sample_rate": 16000, "channels": 1}
        )
        report = service.save_apply_graph({"graph": definition}, 0, 0)
        initial = wait(service, report["job"])
        assert initial["state"] == "completed", initial
        config = service.workspace()["configuration"]
        node = config["graph"]["nodes"][1]
        table = service.presets.get(node["type"], node["preset_id"])
        service.parameter_links.update(
            node["type"],
            node["preset_id"],
            {
                "settings": {**table["settings"], "target_lufs": -24},
            },
            table["revision"],
        )
        host = EndpointDeviceHost(service.manager, Backend())
        service.endpoint_devices = host
        bindings = {"inputs": {"source": 1}, "outputs": {"sink": 2}}
        host.start(bindings)
        service.manager.update_parameters("module", {"target_lufs": -24}, expected_revision=0)
        host.inputs["source"]["stream"].options["callback"](
            np.zeros((4096, 1), np.float32), 4096, None, False
        )
        until(lambda: service.manager.parameter_state("module")["settings"]["target_lufs"] == -24)
        service.manager.control.submit(lambda: None).result(timeout=3)
        host.stop()
        assert service.graph_status()["state"] == "applied"
        newer = EndpointDeviceHost(service.manager, Negotiated())
        service.endpoint_devices = newer
        assert newer.start(bindings)["state"] == "running"
        assert service.manager.revision == 2
        assert service.manager.parameter_state("module")["settings"]["target_lufs"] == -24
        assert service.graph_status()["state"] == "applied"
        newer.stop()
        assert service.graph_status()["state"] == "applied"
    finally:
        service.close()


def test_main_and_preview_status_track_saved_parameters_routes_and_failed_apply(tmp_path):
    service = WebService(tmp_path)
    try:
        assert service.graph_status()["state"] == "not_applied"
        report = service.save_apply_graph({"graph": graph()}, 0, 0)
        assert wait(service, report["job"])["state"] == "completed"
        assert service.graph_status()["state"] == "applied"
        config = service.workspace()["configuration"]
        node = config["graph"]["nodes"][1]
        table = service.presets.get(node["type"], node["preset_id"])
        service.parameter_links.update(
            node["type"],
            node["preset_id"],
            {
                "settings": {**table["settings"], "target_lufs": -24},
            },
            table["revision"],
        )
        assert service.graph_status()["state"] == "saved_not_applied"
        service.manager.update_parameters("module", {"target_lufs": -24}, expected_revision=0)
        service.manager.process(packet())
        service.manager.control.submit(lambda: None).result(timeout=3)
        assert service.graph_status()["state"] == "applied"
        main = service.manager.store.main_path.read_bytes()
        # Layout and internal revision changes do not require an audio restart.
        moved = copy.deepcopy(config["graph"])
        moved["nodes"][1]["position"] = {"x": 10, "y": 20}
        service.save_configuration({"graph": moved}, config["revision"])
        assert service.graph_status()["state"] == "applied"
        config = service.workspace()["configuration"]
        service.save_configuration(
            {"routes": {**config["routes"], "output_device": "audio:" + "a" * 64}},
            config["revision"],
        )
        assert service.graph_status()["state"] == "saved_not_applied"
        config = service.workspace()["configuration"]
        unfinished = copy.deepcopy(config["graph"])
        unfinished["edges"] = []
        failed = service.save_apply_graph({"graph": unfinished}, config["revision"], 1)
        assert wait(service, failed["job"])["state"] == "failed"
        assert service.manager.store.main_path.read_bytes() == main
        assert service.workspace()["configuration"]["graph"]["edges"] == []
        assert service.graph_status()["state"] == "saved_not_applied"
    finally:
        service.close()
    restored = WebService(tmp_path)
    try:
        assert restored.manager.revision == 1
        assert restored.manager.parameter_state("module")["settings"]["target_lufs"] == -24
        assert restored.graph_status()["state"] == "saved_not_applied"
        assert len(list((tmp_path / "graphs/default").glob("preview.json"))) == 1
        assert not (tmp_path / "graphs/default/graph.json").exists()
        assert [p.name for p in restored.manager.store.state.iterdir()] == ["main.json"]
    finally:
        restored.close()


@pytest.mark.parametrize("change_table", [False, True])
def test_main_promotion_rejects_preview_changes_during_preparation(tmp_path, change_table):
    service = WebService(tmp_path)
    entered, release = Event(), Event()
    try:
        first = service.save_apply_graph({"graph": graph()}, 0, 0)
        wait(service, first["job"])
        old_main = service.manager.store.main_path.read_bytes()
        configuration = service.workspace()["configuration"]
        real_prepare = service.manager._prepare

        def slow_prepare(compiled):
            entered.set()
            assert release.wait(timeout=5)
            return real_prepare(compiled)

        with patch.object(service.manager, "_prepare", side_effect=slow_prepare):
            report = service.save_apply_graph(
                {"graph": configuration["graph"]}, configuration["revision"], 1
            )
            assert entered.wait(timeout=3)
            if change_table:
                node = configuration["graph"]["nodes"][1]
                table = service.presets.get(node["type"], node["preset_id"])
                service.parameter_links.update(
                    node["type"],
                    node["preset_id"],
                    {
                        "settings": {**table["settings"], "max_gain_db": 3},
                    },
                    table["revision"],
                )
            else:
                service.save_configuration({}, report["configuration"]["revision"])
            release.set()
            failed = wait(service, report["job"])
        assert failed["state"] == "failed"
        assert failed["error_code"] == "preview_changed_during_apply"
        assert service.manager.store.main_path.read_bytes() == old_main
        assert service.manager.revision == 1
    finally:
        release.set()
        service.close()


def test_graph_status_api_is_authenticated_and_exposes_no_parameter_values(tmp_path):
    service = WebService(tmp_path)
    with client(service) as c:
        assert c.get("/api/v1/processing-graphs/status").status_code == 401
        login(c)
        value = c.get("/api/v1/processing-graphs/status").json()
        assert set(value) == {"workspace_profile_id", "configuration_revision", "state"}
        assert value["state"] == "not_applied"

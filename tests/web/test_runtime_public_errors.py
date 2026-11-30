"""Realtime failures retain explicit public codes without leaking provider bodies."""

import json
from fractions import Fraction
from threading import Event

import numpy as np
import pytest

from obliviousmic.diagnostics import diagnostic_log
from obliviousmic.endpoint_devices import EndpointDeviceHost
from obliviousmic.sdk import AudioPacket, PortBundle, PublicModuleError, RequestStatus
from obliviousmic.transactions import SafeGraph
from tests.graph.test_endpoints import graph, registry
from tests.helpers import Identity, declaration, registration
from tests.web.test_endpoint_devices import Backend, manager, until


@pytest.mark.parametrize("fault", ["public", "private", "deadline"])
def test_endpoint_runtime_error_preserves_only_public_module_codes(tmp_path, fault):
    description = declaration("test.cloud", async_process=True, deadline_seconds=0.2)
    description["ports"]["inputs"] = [{"id": "text", "kind": "metadata", "schema_version": 1}]
    instances = []
    release = Event()

    class Cloud(Identity):
        def __init__(self):
            super().__init__(description)
            self.fail = False
            instances.append(self)

        def process(self, bundle):
            if self.fail and bundle.ports.get("text"):
                if fault == "deadline":
                    release.wait(2)
                    return PortBundle()
                if fault == "public":
                    raise PublicModuleError("tts_provider_http_400")
                raise ValueError("private-key-and-prompt tts_provider_http_400")
            return PortBundle()

    modules = registry()
    modules.register(registration(description, Cloud))
    document = graph(
        [("text", "core.text_source"), ("tts", "test.cloud"), ("out", "core.device_sink")],
        [("text.text", "tts.text"), ("tts.audio", "out.audio")],
    )
    public_code = "tts_provider_http_400" if fault == "public" else None
    with diagnostic_log(tmp_path) as path:
        control = manager(tmp_path, document, modules)
        control.graph_name = "语音测试"
        host = EndpointDeviceHost(control, Backend())
        try:
            host.start({"inputs": {}, "outputs": {"out": None}})
            for instance in instances:
                instance.fail = True
            host.send_text("text", "synthetic fixture")
            until(host.stop_event.is_set)
            assert host.error == (public_code or "graph_changed_or_failed")
            event = control.report()["events"][-1]
            assert event["error_code"] == public_code
            assert "private-key-and-prompt" not in json.dumps(control.report())
            assert "private-key-and-prompt" not in json.dumps(host.report())
            summary = host.report()["failure"]
            assert summary["node_id"] == "tts" and summary["module_id"] == "test.cloud"
            assert (
                summary["reason"]
                == {
                    "public": public_code,
                    "private": "graph_execution_failed",
                    "deadline": "module_deadline_exceeded",
                }[fault]
            )
            if fault == "deadline":
                assert summary["phase"] == "async_scheduler"
                assert summary["elapsed_ms"] >= summary["deadline_ms"] == 200
        finally:
            release.set()
            host.stop()
            control.close()
    content = path.read_text(encoding="utf-8")
    assert "private-key-and-prompt" not in content and "synthetic fixture" not in content
    events = [json.loads(line) for line in content.splitlines()]
    failure = next(e for e in events if e["event"] == "graph_failed")
    assert failure["at"] == summary["at"] and failure["failure_id"] == summary["failure_id"]
    assert failure["graph_name"] == "语音测试" and failure["revision"] == 1
    assert failure["module_version"] == "1.0.0"
    if fault == "private":
        original = failure["exceptions"][-1]
        assert original["type"] == "ValueError"
        assert original["frames"][-1]["function"] == "process"


def test_request_failure_keeps_endpoint_session_running_and_next_message_playable(tmp_path):
    description = declaration("test.cloud", async_process=True)
    description["ports"]["inputs"] = [{"id": "text", "kind": "metadata", "schema_version": 1}]

    class Cloud(Identity):
        def __init__(self):
            super().__init__(description)
            self.requests = RequestStatus(PublicModuleError)
            self.attempts = 0

        def prepare(self, context, settings):
            self.format = context.outputs["audio"]

        def request(self):
            self.attempts += 1
            if self.attempts == 1:
                raise PublicModuleError("tts_provider_http_429")
            return np.full((160, self.format.channels), 0.1, np.float32)

        def process(self, bundle):
            if not bundle.ports.get("text"):
                return PortBundle()
            text = bundle.ports["text"][0]
            result = self.requests.call(self.request)
            return (
                PortBundle()
                if result is None
                else PortBundle.audio(
                    AudioPacket(result, self.format, Fraction(0), text.stream_id, text.epoch_id)
                )
            )

        def report_monitor(self):
            return self.requests.report()

    modules = registry()
    modules.register(registration(description, Cloud))
    document = graph(
        [("text", "core.text_source"), ("tts", "test.cloud"), ("out", "core.device_sink")],
        [("text.text", "tts.text"), ("tts.audio", "out.audio")],
    )
    control = manager(tmp_path, document, modules)
    host = EndpointDeviceHost(control, Backend())
    try:
        host.start({"inputs": {}, "outputs": {"out": None}})
        host.send_text("text", "first fixture")

        def status():
            return control.active.report()["nodes"][0]["request_status"]

        until(lambda: status().get("failures") == 1)
        assert status()["error_code"] == "tts_provider_http_429"
        assert host.state == "running" and host.error is None
        assert not isinstance(control.active, SafeGraph)
        host.send_text("text", "next fixture")
        until(lambda: host.outputs["out"]["enqueued"] > 0)
        assert status()["successes"] == 1 and status()["error_code"] is None
        assert host.state == "running" and host.error is None
        assert not any(e["kind"] == "safe_graph" for e in control.events)
    finally:
        host.stop()
        control.close()

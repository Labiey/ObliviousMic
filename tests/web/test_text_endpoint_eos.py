import json
from fractions import Fraction
from queue import Full
from threading import Event

import numpy as np
import pytest

from obliviousmic.endpoint_devices import EndpointDeviceHost
from obliviousmic.sdk import AudioFormat, AudioPacket, PortBundle
from tests.graph.test_endpoints import graph, registry
from tests.helpers import Identity, declaration, registration
from tests.web.test_endpoint_devices import Backend, manager, until


def test_text_eos_follows_queued_sentences_and_drains_partial_audio_without_stopping_mic(tmp_path):
    description = declaration("test.voice", async_process=True, maximum_output_frames=333)
    description["ports"]["inputs"] = [{"id": "text", "kind": "metadata", "schema_version": 1}]
    ready, release = Event(), Event()
    received = []

    class Voice(Identity):
        def reset(self, reason):
            self.position = 0

        def process(self, bundle):
            packets = bundle.ports.get("text", ())
            if not packets:
                return PortBundle()
            ready.set()
            assert release.wait(3)
            result = []
            for packet in packets:
                received.append(packet.value["text"])
                result.append(
                    AudioPacket(
                        np.full((333, 1), 0.25, np.float32),
                        AudioFormat(16000),
                        Fraction(self.position, 16000),
                        packet.stream_id,
                        packet.epoch_id,
                    )
                )
                self.position += 333
            return PortBundle.audio(*result)

    modules = registry()
    modules.register(registration(description, lambda: Voice(description)))
    doc = graph(
        [
            ("text", "core.text_source"),
            ("tts", "test.voice"),
            ("delay", "core.delay"),
            ("speaker", "core.device_sink"),
            ("mic", "core.capture"),
            ("live", "core.device_sink"),
        ],
        [
            ("text.text", "tts.text"),
            ("tts.audio", "delay.audio"),
            ("delay.audio", "speaker.audio"),
            ("mic.audio", "live.audio"),
        ],
    )
    control = manager(tmp_path, doc, modules)
    host = EndpointDeviceHost(control, Backend())
    bindings = {"inputs": {"mic": 1}, "outputs": {"speaker": 2, "live": 3}}
    try:
        host.start(bindings)
        host.send_text("text", "first private sentence")
        assert ready.wait(1)
        host.send_text("text", "second private sentence")
        assert host.end_text("text") == host.end_text("text") == {"accepted": True}
        with pytest.raises(ValueError, match="ended"):
            host.send_text("text", "rejected")
        release.set()
        until(lambda: host.outputs["speaker"]["eos"])
        assert received == ["first private sentence", "second private sentence"]
        item = host.outputs["speaker"]
        assert item["ring"].count == item["enqueued"] == 666
        output = np.empty((1024, 1), np.float32)
        item["stream"].options["callback"](output, len(output), None, False)
        np.testing.assert_array_equal(output[:666], 0.25)
        assert not output[666:].any()
        assert item["finished"] and item["played"] == 666 and not item["underruns"]
        host.inputs["mic"]["stream"].options["callback"](
            np.zeros((1600, 1), np.float32), 1600, None, False
        )
        until(lambda: host.inputs["mic"]["processed"] == 1600)
        assert host.state == "running" and not host.outputs["live"]["eos"]
        assert host.report()["closed_text_inputs"] == ["text"]
        assert "private sentence" not in json.dumps(host.report())
        host.stop()
        until(lambda: not host.cleanup_pending)
        host.start(bindings)
        assert host.report()["closed_text_inputs"] == []
        host.send_text("text", "new session")
        until(lambda: received[-1:] == ["new session"])
    finally:
        release.set()
        host.stop()
        control.close()


def test_full_queue_does_not_close_text_input_and_eos_does_not_accept_non_text(
    tmp_path, monkeypatch
):
    doc = graph(
        [("text", "core.text_source"), ("captions", "core.text_sink")],
        [("text.text", "captions.text")],
    )
    control = manager(tmp_path, doc)
    host = EndpointDeviceHost(control, Backend())
    try:
        with pytest.raises(ValueError, match="not running"):
            host.end_text("text")
        host.start({"inputs": {}, "outputs": {}})
        with pytest.raises(ValueError, match="not running"):
            host.end_text("captions")

        def full(_item):
            raise Full

        with monkeypatch.context() as patch:
            patch.setattr(host.text_input, "put_nowait", full)
            with pytest.raises(ValueError, match="queue is full"):
                host.end_text("text")
        assert not host.closed_text_inputs
        host.send_text("text", "accepted after queue recovers")
        host.end_text("text")
        until(lambda: "captions" in control.active.ended_sinks)
        assert host.take_data("captions")[0].value["text"] == "accepted after queue recovers"
    finally:
        host.stop()
        control.close()

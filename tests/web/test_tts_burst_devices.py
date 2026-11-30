"""Generated audio keeps its duration when device rates increase."""

from fractions import Fraction
from types import SimpleNamespace

import numpy as np
import pytest

from obliviousmic.endpoint_devices import EndpointDeviceHost
from obliviousmic.sdk import AudioFormat, AudioPacket, PortBundle, PublicModuleError
from tests.graph.test_endpoints import graph, registry
from tests.helpers import Identity, declaration, registration
from tests.web.test_endpoint_devices import Backend, manager, until


class DeviceRate(Backend):
    def __init__(self, rate):
        self.rate = rate

    def query_devices(self, device=None, direction=None):
        return {**super().query_devices(device, direction), "default_samplerate": self.rate}

    def check_output_settings(self, **options):
        if options["samplerate"] != self.rate:
            raise ValueError("unsupported fixture device rate")


@pytest.mark.parametrize("rate", [48000, 192000])
@pytest.mark.parametrize("downstream", [False, True])
def test_long_tts_burst_resamples_and_drains_without_loss(tmp_path, rate, downstream):
    description = declaration(
        "test.speech",
        rates=(24000,),
        async_process=True,
        maximum_output_frames=960000,
        maximum_block_frames=65536,
    )
    description["ports"]["inputs"] = [{"id": "text", "kind": "metadata", "schema_version": 1}]

    class Speech(Identity):
        def process(self, bundle):
            if not bundle.ports.get("text"):
                return PortBundle()
            packet = bundle.ports["text"][0]
            return PortBundle(
                {
                    "audio": tuple(
                        AudioPacket(
                            np.full((480, 1), 0.25, np.float32),
                            AudioFormat(24000),
                            Fraction(start, 24000),
                            packet.stream_id,
                            packet.epoch_id,
                        )
                        for start in range(0, 30 * 24000, 480)
                    )
                }
            )

    modules = registry()
    modules.register(registration(description, lambda: Speech(description)))
    document = graph(
        [
            ("text", "core.text_source"),
            ("tts", "test.speech"),
            *([("effect", "test.effect")] if downstream else []),
            ("speaker", "core.device_sink"),
        ],
        [("text.text", "tts.text")]
        + (
            [("tts.audio", "effect.audio"), ("effect.audio", "speaker.audio")]
            if downstream
            else [("tts.audio", "speaker.audio")]
        ),
    )
    document["nodes"][-1]["settings"] = {"sample_rate": rate, "channels": 1}
    if downstream:
        effect = declaration("test.effect", rates=(rate,), maximum_block_frames=65536)
        modules.register(registration(effect, lambda: Identity(effect)))
    control = manager(tmp_path, document, modules)
    host = EndpointDeviceHost(control, DeviceRate(rate))
    try:
        assert host.start({"inputs": {}, "outputs": {"speaker": 1}})["state"] == "running"
        item = host.outputs["speaker"]
        assert item["ring"].capacity == 42 * rate
        host.send_text("text", "synthetic fixture")
        host.end_text("text")
        until(lambda: item["eos"] or host.error)
        assert host.error is None
        assert item["ring"].count == 30 * rate
        assert control.active.state == "running"
        played = 0
        while item["ring"].count:
            out = np.empty((min(rate // 10, item["ring"].count), 1), np.float32)
            item["stream"].options["callback"](out, len(out), None, False)
            assert np.isfinite(out).all()
            if played > rate and item["ring"].count > rate:
                np.testing.assert_allclose(out, 0.25, atol=0.001)
            played += len(out)
        assert played == item["played"] == 30 * rate
        assert item["underruns"] == item["governor"].trimmed_frames == 0
    finally:
        host.stop()
        control.close()


def test_declared_burst_still_respects_memory_budget_before_device_open(tmp_path):
    description = declaration("test.large", rates=(8000,), maximum_output_frames=1048576)
    modules = registry()
    modules.register(registration(description, lambda: Identity(description)))
    document = graph(
        [("source", "core.capture"), ("effect", "test.large"), ("speaker", "core.device_sink")],
        [("source.audio", "effect.audio"), ("effect.audio", "speaker.audio")],
    )
    document["nodes"][-1]["settings"] = {"sample_rate": 192000, "channels": 8}
    control = manager(tmp_path, document, modules)
    host = EndpointDeviceHost(control, DeviceRate(192000))
    try:
        plan = control.compiled
        sinks = dict(plan.sinks)
        sinks["speaker"] = {
            **sinks["speaker"],
            "format": {"sample_rate": 192000, "channels": 8, "sample_format": "f32_interleaved"},
        }
        oversized = SimpleNamespace(
            sources=plan.sources,
            sinks=sinks,
            definition=plan.definition,
            nodes=plan.nodes,
            edges=plan.edges,
        )
        with pytest.raises(PublicModuleError, match="audio_burst_memory_budget_exceeded"):
            host._playback_budgets(oversized)
        assert not host.outputs and host.state == "stopped"
    finally:
        host.stop()
        control.close()

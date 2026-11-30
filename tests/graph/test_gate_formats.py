from fractions import Fraction

import numpy as np
import pytest

from obliviousmic.__main__ import builtin_registry
from obliviousmic.adapters import PythonAdapter
from obliviousmic.graph.dag import DAGCompiler
from obliviousmic.graph.dag_runtime import DAGRuntime
from obliviousmic.plugins.declaration import data_port
from obliviousmic.plugins.gate.runtime import Gate, registration
from obliviousmic.sdk import (
    AudioFormat,
    AudioPacket,
    ControlEvent,
    PortBundle,
    PrepareContext,
    StreamContext,
)
from tests.helpers import Identity, declaration
from tests.helpers import registration as module_registration


def prepared(fmt, **settings):
    gate = Gate()
    gate.prepare(
        PrepareContext("gate", {"audio": fmt}, {"audio": fmt}),
        registration().settings(settings),
    )
    return gate


@pytest.mark.parametrize("rate", [8000, 16000, 44100, 48000, 96000, 192000])
@pytest.mark.parametrize("channels", [1, 2, 8])
def test_native_rate_onset_delay_retains_every_channel_and_partial_eos(rate, channels):
    fmt = AudioFormat(rate, channels)
    gate = prepared(fmt)
    frames = rate // 2 + 1
    # Distinct channels catch downmixing, dropping or repeating channel zero.
    samples = np.broadcast_to(
        np.linspace(-0.5, 0.5, channels, dtype=np.float32), (frames, channels)
    ).copy()
    output = []
    origin = Fraction(7, 3)
    for start in range(0, frames, 160):
        packet = AudioPacket(samples[start : start + 160], fmt, origin + Fraction(start, rate))
        controls = (
            (ControlEvent("audio", packet.media_start, True, "main", 0),)
            if Fraction(start, rate) >= Fraction(3, 20)
            else ()
        )
        output.extend(
            gate.process(PortBundle({"audio": (packet,), "control": controls})).ports["audio"]
        )
    output.extend(gate.flush().outputs.ports["audio"])
    delay = round(rate / 5)
    assert gate.report_latency().content_delay_seconds == Fraction(delay, rate)
    assert output[0].media_start == origin
    assert all(p.format == fmt for p in output)
    assert all(a.media_end == b.media_start for a, b in zip(output, output[1:], strict=False))
    pcm = np.concatenate([p.samples for p in output])
    assert pcm.shape == (frames + delay, channels)
    np.testing.assert_array_equal(pcm[:delay], 0)
    np.testing.assert_array_equal(pcm[delay:], samples)
    assert gate.audio_frames == 0 and not gate.flush().outputs.ports


@pytest.mark.parametrize("rate", [16000, 44100, 48000, 192000])
def test_native_rate_attack_release_and_watchdog_use_milliseconds(rate):
    fmt = AudioFormat(rate, 2)
    gate = prepared(
        fmt,
        onset_protection_ms=0,
        max_wait_ms=0,
        attack_ms=20,
        release_ms=30,
        control_timeout_ms=50,
    )

    def send(start, count, value=None):
        packet = AudioPacket(np.ones((count, 2), np.float32), fmt, Fraction(start, rate))
        controls = (
            () if value is None else (ControlEvent("audio", packet.media_start, value, "main", 0),)
        )
        return (
            gate.process(PortBundle({"audio": (packet,), "control": controls}))
            .ports["audio"][0]
            .samples
        )

    attack = round(rate * 0.02)
    # Irregular partial packets must advance a fade by actual sample count.
    blocks, start = [], 0
    for count in [1, 73, attack - 74, 1]:
        blocks.append(send(start, count, True))
        start += count
    opening = np.concatenate(blocks)
    expected = np.minimum(np.arange(attack + 1) / attack, 1).astype(np.float32)
    np.testing.assert_allclose(opening[:, 0], expected, atol=1e-7)
    np.testing.assert_array_equal(opening[:, 0], opening[:, 1])
    release = round(rate * 0.03)
    closing = send(start, release + 1, False)
    expected = np.maximum(1 - np.arange(release + 1) / release, 0).astype(np.float32)
    np.testing.assert_allclose(closing[:, 0], expected, atol=1e-7)
    np.testing.assert_array_equal(closing[:, 0], closing[:, 1])
    start += release + 1
    send(start, 1, True)
    timed_out = send(start + rate // 20, 1)
    np.testing.assert_array_equal(timed_out, 0)
    assert gate.report_monitor()["reason"] == "control_timeout"


def test_budget_is_validated_against_negotiated_rate_and_high_rate_tail_is_declared():
    with pytest.raises(ValueError, match="budget"):
        prepared(AudioFormat(48000), max_hold_frames=9600)
    prepared(AudioFormat(48000), max_hold_frames=9760)
    fmt = AudioFormat(192000, 2)
    adapter = PythonAdapter(registration(), "gate")
    try:
        adapter.prepare(
            PrepareContext("gate", {"audio": fmt}, {"audio": fmt}),
            {"onset_protection_ms": 1000, "max_hold_frames": 262144},
        )
        adapter.start(StreamContext())
        packet = AudioPacket(np.ones((1, 2), np.float32), fmt, flags=frozenset({"eos_partial"}))
        event = ControlEvent("audio", Fraction(0), True, "main", 0)
        first = adapter.process(PortBundle({"audio": (packet,), "control": (event,)}))
        tail = adapter.flush().outputs
        assert sum(p.frames for p in first.ports["audio"] + tail.ports["audio"]) == 192001
        assert all(p.format == fmt for p in tail.ports["audio"])
    finally:
        adapter.dispose()


@pytest.mark.parametrize("rate", [16000, 44100, 48000, 96000, 192000])
def test_control_analysis_rate_does_not_change_main_audio_format_or_frequencies(rate):
    modules = builtin_registry()
    analysis = declaration("test.analysis", rates=(16000,), channels=(1,))
    analysis["ports"]["outputs"] = [data_port("decision", "control")]

    class Decision(Identity):
        def process(self, bundle):
            return PortBundle(
                {
                    "decision": tuple(
                        ControlEvent("audio", p.media_start, True, p.stream_id, p.epoch_id)
                        for p in bundle.ports["audio"]
                    )
                }
            )

    modules.register(module_registration(analysis, lambda: Decision(analysis)))
    doc = {
        "graph_schema": 1,
        "graph_id": "native_gate",
        "revision": 1,
        "execution": "dag",
        "nodes": [
            {"id": "mic", "type": "core.capture"},
            {"id": "analysis", "type": "test.analysis"},
            {"id": "gate", "type": "core.gate"},
            {"id": "out", "type": "core.device_sink"},
        ],
        "edges": [
            {"from": "mic.audio", "to": "analysis.audio"},
            {"from": "mic.audio", "to": "gate.audio"},
            {"from": "analysis.decision", "to": "gate.control"},
            {"from": "gate.audio", "to": "out.audio"},
        ],
    }
    fmt = AudioFormat(rate, 2)
    compiled = DAGCompiler(modules).compile(doc, fmt)
    plan = next(n for n in compiled.nodes if n.node_id == "gate")
    assert plan.formats("inputs")["audio"] == plan.formats("outputs")["audio"] == fmt
    assert not any(
        s.kind in {"core.resampler", "core.channel_mapper"}
        for e in compiled.edges
        if e.target == "gate" or e.source == "gate"
        for s in e.stages
    )
    # At 48 kHz this includes a 20 kHz tone, lost by the old 16 kHz Gate path.
    frames = rate // 2
    wave = (
        0.25 * np.sin(2 * np.pi * (20000 if rate >= 48000 else 1000) * np.arange(frames) / rate)
    ).astype(np.float32)
    samples = np.stack((wave, -wave), axis=1)
    output = []
    with DAGRuntime(compiled) as runtime:
        for start in range(0, frames, 480):
            packet = AudioPacket(samples[start : start + 480], fmt, Fraction(start, rate))
            output.extend(
                runtime.process_endpoints({"mic": PortBundle.audio(packet)})
                .get("out", PortBundle())
                .ports.get("audio", ())
            )
        output.extend(runtime.flush_endpoints()["out"].ports["audio"])
    pcm = np.concatenate([p.samples for p in output])
    delay = round(rate / 5)
    np.testing.assert_array_equal(pcm[:delay], 0)
    np.testing.assert_array_equal(pcm[delay:], samples)

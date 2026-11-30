from fractions import Fraction

import numpy as np
import pytest
import soxr

from obliviousmic.endpoint_devices import EndpointDeviceHost
from obliviousmic.graph import dag_runtime
from obliviousmic.graph.dag import DAGCompiler
from obliviousmic.graph.dag_runtime import DAGRuntime
from obliviousmic.graph.primitives import Merge, MergePrepareContext
from obliviousmic.sdk import AudioFormat, AudioPacket, PortBundle, TextSegment
from obliviousmic.transactions import TransactionManager
from tests.graph.test_endpoints import audio, graph, registry
from tests.helpers import Identity, declaration, registration
from tests.web.test_endpoint_devices import Backend, until


def voice_module(speech):
    description = declaration(
        "test.voice", rates=(24000,), async_process=True, maximum_output_frames=960000
    )
    description["ports"]["inputs"] = [{"id": "text", "kind": "metadata", "schema_version": 1}]

    class Voice(Identity):
        def process(self, bundle):
            text = bundle.ports["text"][0]
            return PortBundle(
                {
                    "audio": tuple(
                        AudioPacket(
                            speech[start:end],
                            AudioFormat(24000),
                            Fraction(start, 24000),
                            text.stream_id,
                            text.epoch_id,
                        )
                        for start, end in ((0, 200), (200, len(speech)))
                        if start < len(speech)
                    )
                }
            )

    return registration(description, lambda: Voice(description))


@pytest.mark.parametrize("speech_port,effects_port", [("in1", "in2"), ("in2", "in1")])
def test_speech_overlay_applies_and_stays_on_the_continuous_clock(
    tmp_path, speech_port, effects_port
):
    speech = np.linspace(0.1, 0.3, 257, dtype=np.float32)[:, None]
    modules = registry()
    modules.register(voice_module(speech))
    document = graph(
        [
            ("effects", "core.capture"),
            ("mic", "core.capture"),
            ("text", "core.text_source"),
            ("voice", "test.voice"),
            ("overlay", "core.merge"),
            ("mix", "core.merge"),
            ("out", "core.device_sink"),
            ("voice_effect", "core.delay"),
        ],
        [
            ("text.text", "voice.text"),
            ("voice.audio", "voice_effect.audio"),
            ("voice_effect.audio", "overlay." + speech_port),
            ("effects.audio", "overlay." + effects_port),
            ("mic.audio", "mix.in1"),
            ("overlay.audio", "mix.in2"),
            ("mix.audio", "out.audio"),
        ],
    )
    document["nodes"][4].update(
        module_version="1.1.0",
        settings={f"{speech_port}_gain": 0.5, "gain": 0.8},
    )
    document["nodes"][5].update(module_version="1.1.0", settings={"max_hold_frames": 65536})
    clock = AudioFormat(48000)
    control = TransactionManager(
        modules, root=tmp_path, probe_frames=480, input_format=clock, output_format=clock
    )
    try:
        tx = control.stage(document, expected_revision=0)
        assert tx.state == "READY", tx.report()
        control.request_commit(tx.id, idle=True)
        assert tx.state == "COMMITTED"
        overlay = next(n for n in control.compiled.nodes if n.node_id == "overlay")
        assert overlay.formats("outputs")["audio"] == clock
        assert "mix_mode" not in overlay.settings_json
        assert [e.target_port for e in control.compiled.edges if e.overlay] == [speech_port]
        host = EndpointDeviceHost(control, Backend())
        assert host._playback_budgets(control.compiled)["out"] == (96000, False, False)

        def tick(position):
            result = control.process_endpoints(
                {
                    "effects": audio(48000, 480, start=position, value=0.2),
                    "mic": audio(48000, 480, start=position, value=0.1),
                }
            )
            packets = result["out"].ports["audio"]
            assert packets[0].media_start == Fraction(position, 48000)
            return np.concatenate([p.samples for p in packets])

        np.testing.assert_allclose(tick(0), 0.09)
        segment = TextSegment("utterance", "test", Fraction(0), Fraction(0))
        control.process_endpoints({"text": PortBundle({"text": (segment.to_packet("main"),)})})

        def receive_speech():
            assert not control.process_endpoints({})
            return not control.active.async_jobs

        until(receive_speech)
        mixed = np.concatenate([tick(480), tick(960)])
        expected = np.full((960, 1), 0.09, np.float32)
        converted = soxr.resample(speech, 24000, 48000, quality="HQ")
        expected[: len(converted)] += converted * 0.1
        np.testing.assert_allclose(mixed, expected, atol=1e-6)
        np.testing.assert_allclose(tick(1440), 0.09)
        assert control.active.report()["state"] == "running"
    finally:
        control.close()


def test_overlay_queue_is_bounded_and_cleared_at_epoch_change():
    fmt = AudioFormat(16000)
    merge = Merge()
    merge.prepare(
        MergePrepareContext(
            "mix",
            {"in1": fmt, "in2": fmt},
            {"audio": fmt},
            on_demand_audio_inputs=frozenset({"in1"}),
        ),
        {
            **registry().get("core.merge").settings({}),
            "normalize": False,
            "max_hold_frames": 240,
        },
    )

    def send(port, value, start=0):
        packets = audio(16000, 160, start=start, value=value).ports["audio"]
        return merge.process(PortBundle({port: packets})).ports["audio"]

    assert not send("in1", 0.3)
    assert not send("in1", 0.7, 160)
    np.testing.assert_allclose(send("in2", 0.2)[0].samples, 0.5)
    np.testing.assert_allclose(send("in2", 0.2, 160)[0].samples, 0.2)
    assert not send("in1", 0.7, 320)
    merge.reset("new epoch")
    np.testing.assert_allclose(send("in2", 0.2)[0].samples, 0.2)
    assert not send("in1", 0.7)
    assert merge.flush().drained


def test_dropped_generated_audio_is_reported_without_stopping_live_mix(monkeypatch):
    modules = registry()
    modules.register(voice_module(np.full((480, 1), 0.6, np.float32)))
    document = graph(
        [
            ("mic", "core.source"),
            ("text", "core.text_source"),
            ("voice", "test.voice"),
            ("mix", "core.merge"),
            ("out", "core.sink"),
        ],
        [
            ("mic.audio", "mix.in1"),
            ("text.text", "voice.text"),
            ("voice.audio", "mix.in2"),
            ("mix.audio", "out.audio"),
        ],
    )
    document["nodes"][3]["settings"] = {"max_hold_frames": 240}
    plan = DAGCompiler(modules).compile(document, AudioFormat(24000))
    logged = []
    monkeypatch.setattr(
        dag_runtime, "record", lambda kind, **details: logged.append((kind, details))
    )
    with DAGRuntime(plan, mode="realtime") as runtime:
        text = TextSegment("private text", "test", Fraction(0), Fraction(0)).to_packet("main")
        runtime.process_endpoints({"text": PortBundle({"text": (text,)})})

        def synthesis_delivered():
            runtime.process_endpoints({})
            return not runtime.async_jobs

        until(synthesis_delivered)
        [warning] = runtime.report()["merge_warnings"]
        assert warning["code"] == "merge_overlay_queue_full"
        assert (warning["node_id"], warning["port"]) == ("mix", "in2")
        assert warning["dropped_frames"] == 480 and warning["dropped_ms"] == 20
        assert logged[0][0] == warning["code"] and logged[0][1]["id"] == warning["id"]
        assert "private text" not in str(logged)
        result = runtime.process_endpoints({"mic": audio(24000, 160, value=0.2)})
        np.testing.assert_allclose(result["out"].ports["audio"][0].samples, 0.1)
        assert runtime.state == "running"


def test_continuous_inputs_share_timeline_and_only_generated_audio_is_queued():
    modules = registry()
    modules.register(voice_module(np.full((240, 1), 0.05, np.float32)))
    document = graph(
        [
            ("left", "core.source"),
            ("right", "core.source"),
            ("text", "core.text_source"),
            ("voice", "test.voice"),
            ("mix", "core.merge"),
            ("out", "core.sink"),
        ],
        [
            ("left.audio", "mix.in3"),
            ("right.audio", "mix.in2"),
            ("voice.audio", "mix.in1"),
            ("text.text", "voice.text"),
            ("mix.audio", "out.audio"),
        ],
    )
    compiled = DAGCompiler(modules).compile(document, AudioFormat(24000))
    with DAGRuntime(compiled) as runtime:
        assert runtime.process_endpoints({"left": audio(24000, 320, value=0.2)}) == {}
        first = runtime.process_endpoints({"right": audio(24000, 160, value=0.1)})
        np.testing.assert_allclose(first["out"].ports["audio"][0].samples, 0.1)
        voice = TextSegment("one", "test", Fraction(0), Fraction(0)).to_packet("main")
        assert runtime.process_endpoints({"text": PortBundle({"text": (voice,)})}) == {}
        assert runtime.process_endpoints({"left": audio(24000, 160, start=320, value=0.2)}) == {}
        rest = runtime.process_endpoints({"right": audio(24000, 320, start=160, value=0.1)})
        packets = rest["out"].ports["audio"]
        assert packets[0].media_start == Fraction(160, 24000)
        samples = np.concatenate([packet.samples for packet in packets])
        np.testing.assert_allclose(samples[:240], 0.35 / 3)
        np.testing.assert_allclose(samples[240:], 0.1)
        assert runtime.flush_endpoints() == {}


def test_restored_generated_only_merge_advances_an_independent_output_timeline(tmp_path):
    modules = registry()
    modules.register(voice_module(np.full((240, 1), 0.15, np.float32)))
    document = graph(
        [
            ("both", "core.text_source"),
            ("later", "core.text_source"),
            ("a", "test.voice"),
            ("b", "test.voice"),
            ("c", "test.voice"),
            ("mix", "core.merge"),
            ("out", "core.device_sink"),
        ],
        [
            ("both.text", "a.text"),
            ("both.text", "b.text"),
            ("later.text", "c.text"),
            ("a.audio", "mix.in1"),
            ("b.audio", "mix.in2"),
            ("c.audio", "mix.in3"),
            ("mix.audio", "out.audio"),
        ],
    )
    document["nodes"][-2].update(module_version="1.1.0", settings={"normalize": False})
    document["nodes"][-1]["settings"] = {"sample_rate": 24000}
    previous = DAGCompiler(modules).compile(document, {})
    assert {e.source for e in previous.edges if e.overlay} == {"a", "b", "c"}
    control = TransactionManager(modules, root=tmp_path)
    try:
        control.store.save_stable(previous)
        compiled = control.restore()
        assert {e.source for e in compiled.edges if e.overlay} == {"a", "b", "c"}
        assert compiled.definition["edges"] == document["edges"]
        host = EndpointDeviceHost(control, Backend())
        assert host._playback_budgets(compiled)["out"][1:] == (True, True)
    finally:
        control.close()
    with DAGRuntime(compiled) as runtime:
        text = TextSegment("one", "test", Fraction(0), Fraction(0)).to_packet("main")
        bundle = PortBundle({"text": (text,)})
        first = runtime.process_endpoints({"both": bundle})["out"].ports["audio"][0]
        second = runtime.process_endpoints({"later": bundle})["out"].ports["audio"][0]
        assert first.frames == second.frames == 240
        assert first.media_start == 0
        assert second.media_start == first.media_end
        np.testing.assert_allclose(first.samples, 0.3)
        np.testing.assert_allclose(second.samples, 0.15)
        assert runtime.flush_endpoints() == {}

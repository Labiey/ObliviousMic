from fractions import Fraction

import numpy as np
import pytest
import soxr

from obliviousmic.graph import GraphCompiler, GraphRuntime, GraphRuntimeError
from obliviousmic.plugins.loudness import registration as loudness
from obliviousmic.plugins.loudness.dsp import LoudnessNormalizer
from obliviousmic.sdk import AudioFormat, AudioPacket, FlushResult, ModuleRegistry, PortBundle
from tests.helpers import Identity, declaration, registration


def plan(manifest=None, factory=None, input_format=None, output_format=None, settings=None):
    module = registration(manifest, factory) if manifest is not None else loudness()
    registry = ModuleRegistry()
    registry.register(module)
    definition = {
        "graph_schema": 1,
        "graph_id": "test",
        "revision": 1,
        "nodes": [
            {"id": "source", "type": "core.source"},
            {"id": "module", "type": module.manifest.module_id, "settings": settings or {}},
            {"id": "sink", "type": "core.sink"},
        ],
        "edges": [
            {"from": "source.audio", "to": "module.audio"},
            {"from": "module.audio", "to": "sink.audio"},
        ],
    }
    return GraphCompiler(registry).compile(
        definition, input_format or AudioFormat(16000), desired_output_format=output_format
    )


def run(compiled, x, sizes=(137,), mode="offline", origin=Fraction(0)):
    outputs = []
    with GraphRuntime(compiled, mode=mode) as runtime:
        pos = 0
        seq = 0
        while pos < len(x):
            count = sizes[seq % len(sizes)]
            packet = AudioPacket(
                x[pos : pos + count],
                compiled.input_format,
                origin + Fraction(pos, compiled.input_format.sample_rate),
                sequence=seq,
            )
            outputs.extend(runtime.process(packet))
            pos += packet.frames
            seq += 1
        outputs.extend(runtime.flush())
        assert runtime.flush() == ()
        report = runtime.report()
    if outputs:
        assert outputs[0].media_start == origin
        assert all(
            left.media_end == right.media_start
            for left, right in zip(outputs[:-1], outputs[1:], strict=True)
        )
    return np.concatenate([p.samples for p in outputs]) if outputs else np.empty(
        (0, compiled.output_format.channels), np.float32
    ), report


@pytest.mark.parametrize("count", [1, 159, 160, 161, 16001])
def test_loudness_matches_old_linear_dsp_across_final_short_blocks(count):
    x = np.random.default_rng(1).uniform(-0.2, 0.2, (count, 1)).astype(np.float32)
    compiled = plan()
    candidate, report = run(compiled, x, (1, 97, 333))
    reference = LoudnessNormalizer(16000).process(x[:, 0])
    np.testing.assert_allclose(candidate[:, 0], reference, rtol=1e-5, atol=2e-6)
    assert report["input_frames"] == report["output_frames"] == count


@pytest.mark.parametrize("count", [1, 48000, 48002, 46337])
def test_48k_16k_48k_uses_reference_frame_counts_and_preserves_tail_pts(count):
    x = np.random.default_rng(42).uniform(-0.1, 0.1, (count, 1)).astype(np.float32)
    compiled = plan(
        declaration(rates=(16000,), channels=(1,)),
        input_format=AudioFormat(48000),
        output_format=AudioFormat(48000),
    )
    output, report = run(compiled, x, (17, 641, 99), origin=Fraction(7, 10))
    reference = soxr.resample(
        soxr.resample(x, 48000, 16000, quality="HQ"), 16000, 48000, quality="HQ"
    )
    assert len(output) == len(reference)
    np.testing.assert_allclose(output, reference, atol=1e-6, rtol=1e-5)
    assert report["output_frames"] == len(reference)


def test_realtime_worker_and_offline_worker_share_pcm_semantics():
    x = np.random.default_rng(2).uniform(-0.1, 0.1, (4913, 1)).astype(np.float32)
    compiled = plan(settings={"lookahead_ms": 5})
    offline, _ = run(compiled, x, (333, 11, 641), "offline")
    realtime, _ = run(compiled, x, (160,), "realtime")
    np.testing.assert_array_equal(offline, realtime)
    assert len(offline) == len(x) + 80
    assert abs(float(offline[-1, 0])) > 0


def test_exact_block_adaptation_is_bounded_and_eos_is_explicit():
    manifest = declaration(
        exact_block_frames=640,
        preferred_block_frames=640,
        minimum_block_frames=640,
        allow_partial_eos=True,
    )
    module = Identity(manifest)
    compiled = plan(manifest, lambda: module)
    x = np.arange(1297, dtype=np.float32)[:, None]
    output, _ = run(compiled, x, (17, 700, 4))
    assert module.calls == [640, 640, 17]
    np.testing.assert_array_equal(output, x)
    manifest["processing"]["allow_partial_eos"] = False
    with pytest.raises(GraphRuntimeError, match="EOS failed"):
        run(plan(manifest), x, (1300,))


def test_buffer_residual_never_exceeds_one_module_block():
    compiled = plan(declaration())
    with GraphRuntime(compiled) as runtime:
        for index in range(100):
            runtime.process(
                AudioPacket(
                    np.ones((17, 1), np.float32), AudioFormat(16000), Fraction(index * 17, 16000)
                )
            )
            assert runtime.nodes[0].buffered_frames < 160
        runtime.flush()


@pytest.mark.parametrize("exact", [False, True])
def test_preferred_chunks_batch_ready_audio_without_exceeding_module_maximum(exact):
    manifest = declaration(allow_partial_eos=True)
    manifest["processing"].update(preferred_block_frames=160, maximum_block_frames=700)
    if exact:
        manifest["processing"]["exact_block_frames"] = 160
    sizes = []

    class Observed(Identity):
        def process(self, bundle):
            sizes.extend(p.frames for p in bundle.ports.get("audio", ()))
            return super().process(bundle)

    source = np.random.default_rng(5).uniform(-0.2, 0.2, (1601, 1)).astype(np.float32)
    output, _ = run(plan(manifest, lambda: Observed(manifest)), source, (1601,))
    np.testing.assert_array_equal(output, source)
    assert sizes == ([160] * 10 + [1] if exact else [640, 640, 320, 1])


def test_topological_flush_sends_upstream_tail_before_downstream_eos():
    manifest = declaration("test.tail", max_tail_frames=10)

    class Tail(Identity):
        def process(self, bundle):
            self.last = bundle.ports["audio"][-1]
            return super().process(bundle)

        def flush(self):
            tail = self.last.with_samples(
                np.full((10, 1), 2, np.float32), media_start=self.last.media_end
            )
            return FlushResult(PortBundle.audio(tail))

    registry = ModuleRegistry()
    registry.register(registration(manifest, lambda: Tail(manifest)))
    registry.register(registration())
    definition = {
        "graph_schema": 1,
        "graph_id": "tail",
        "revision": 1,
        "nodes": [
            {"id": "source", "type": "core.source"},
            {"id": "tail", "type": "test.tail"},
            {"id": "downstream", "type": "test.identity"},
            {"id": "sink", "type": "core.sink"},
        ],
        "edges": [
            {"from": "source.audio", "to": "tail.audio"},
            {"from": "tail.audio", "to": "downstream.audio"},
            {"from": "downstream.audio", "to": "sink.audio"},
        ],
    }
    compiled = GraphCompiler(registry).compile(definition, AudioFormat(16000))
    output, _ = run(compiled, np.ones((161, 1), np.float32), (17,))
    assert len(output) == 171
    np.testing.assert_array_equal(output[-10:], 2)


def test_discontinuity_discards_old_epoch_state_and_rejects_stale_packets():
    compiled = plan(declaration())
    with GraphRuntime(compiled) as runtime:
        old = AudioPacket(np.ones((100, 1), np.float32), AudioFormat(16000))
        assert runtime.process(old) == ()
        new = AudioPacket(
            np.zeros((160, 1), np.float32),
            AudioFormat(16000),
            epoch_id=1,
            flags=frozenset({"discontinuity"}),
        )
        outputs = runtime.process(new)
        np.testing.assert_array_equal(outputs[0].samples, 0)
        assert outputs[0].epoch_id == 1
        with pytest.raises(GraphRuntimeError):
            runtime.process(old)
        assert runtime.state == "failed"


def test_timeline_gap_does_not_silently_merge_or_reach_sink():
    compiled = plan(declaration())
    with GraphRuntime(compiled) as runtime:
        x = np.ones((160, 1), np.float32)
        runtime.process(AudioPacket(x, AudioFormat(16000)))
        with pytest.raises(GraphRuntimeError):
            runtime.process(AudioPacket(x, AudioFormat(16000), Fraction(1)))

    manifest = declaration()

    class WrongTimeline(Identity):
        def process(self, bundle):
            packet = bundle.ports["audio"][0]
            return PortBundle.audio(packet.with_samples(packet.samples, media_start=Fraction(1)))

    with pytest.raises(GraphRuntimeError):
        run(plan(manifest, WrongTimeline), np.ones((160, 1), np.float32))


def test_prepare_failure_disposes_already_prepared_modules_and_never_runs():
    disposed = []
    first = declaration("test.first")
    second = declaration("test.second")

    class First(Identity):
        def dispose(self):
            disposed.append("first")

    class Fail(Identity):
        def prepare(self, context, settings):
            raise RuntimeError("resource unavailable")

        def dispose(self):
            disposed.append("fail")

    registry = ModuleRegistry()
    registry.register(registration(first, lambda: First(first)))
    registry.register(registration(second, lambda: Fail(second)))
    definition = {
        "graph_schema": 1,
        "graph_id": "fail",
        "revision": 1,
        "nodes": [
            {"id": "source", "type": "core.source"},
            {"id": "first", "type": "test.first"},
            {"id": "second", "type": "test.second"},
            {"id": "sink", "type": "core.sink"},
        ],
        "edges": [
            {"from": "source.audio", "to": "first.audio"},
            {"from": "first.audio", "to": "second.audio"},
            {"from": "second.audio", "to": "sink.audio"},
        ],
    }
    runtime = GraphRuntime(GraphCompiler(registry).compile(definition, AudioFormat(16000)))
    with pytest.raises(GraphRuntimeError, match="prepare failed"):
        runtime.prepare()
    assert sorted(disposed) == ["fail", "first"]
    assert runtime.nodes == []
    assert runtime.state == "failed"
    runtime.close()


def test_channel_policy_is_explicit():
    compiled = plan(
        declaration(channels=(1,)),
        input_format=AudioFormat(16000, 2),
        output_format=AudioFormat(16000),
    )
    x = np.tile(np.array([[0.1, 0.9]], np.float32), (160, 1))
    out, _ = run(compiled, x)
    np.testing.assert_array_equal(out[:, 0], x[:, 0])


@pytest.mark.parametrize("source_rate,sink_rate", [(44100, 48000), (48000, 44100)])
def test_fractional_rate_conversion_matches_independent_soxr(source_rate, sink_rate):
    x = np.random.default_rng(14).uniform(-0.1, 0.1, (source_rate + 1, 1)).astype(np.float32)
    compiled = plan(
        declaration(rates=(16000,), channels=(1,)),
        input_format=AudioFormat(source_rate),
        output_format=AudioFormat(sink_rate),
    )
    output, _ = run(compiled, x, (1, 383, 641))
    reference = soxr.resample(
        soxr.resample(x, source_rate, 16000, quality="HQ"), 16000, sink_rate, quality="HQ"
    )
    assert len(output) == len(reference)
    np.testing.assert_allclose(output, reference, atol=1e-6, rtol=1e-5)

from fractions import Fraction

import numpy as np
import pytest

from obliviousmic.graph.compiler import GraphCompileError
from obliviousmic.graph.dag import DAGCompiler
from obliviousmic.graph.dag_runtime import DAGRuntime
from obliviousmic.graph.primitives import register_primitives
from obliviousmic.graph.runtime import GraphRuntimeError
from obliviousmic.sdk import AudioFormat, AudioPacket, ModuleRegistry, PortBundle, TextSegment


def graph(nodes, edges):
    return {
        "graph_schema": 1,
        "graph_id": "endpoints",
        "revision": 1,
        "execution": "dag",
        "nodes": [{"id": key, "type": kind} for key, kind in nodes],
        "edges": [{"from": a, "to": b} for a, b in edges],
    }


def registry():
    result = ModuleRegistry()
    register_primitives(result)
    return result


def audio(rate, frames, start=0, value=0.2, **kwargs):
    return PortBundle.audio(
        AudioPacket(
            np.full((frames, 1), value, np.float32),
            AudioFormat(rate),
            Fraction(start, rate),
            **kwargs,
        )
    )


def test_generic_metadata_source_cannot_feed_a_text_sink():
    document = graph(
        [("meta", "core.metadata_source"), ("captions", "core.text_sink")],
        [("meta.metadata", "captions.text")],
    )
    with pytest.raises(GraphCompileError, match="port_contract_mismatch") as rejected:
        DAGCompiler(registry()).compile(document, {})
    assert rejected.value.__cause__.location["node_id"] == "captions"
    assert rejected.value.__cause__.location["port"] == "text"


def test_independent_inputs_and_outputs_negotiate_and_drain_without_losing_tail():
    document = graph(
        [
            ("mic", "core.capture"),
            ("file", "core.file_source"),
            ("mix", "core.merge"),
            ("monitor", "core.device_sink"),
            ("record", "core.file_sink"),
        ],
        [
            ("mic.audio", "mix.in1"),
            ("file.audio", "mix.in2"),
            ("mix.audio", "monitor.audio"),
            ("mix.audio", "record.audio"),
        ],
    )
    plan = DAGCompiler(registry()).compile(
        document,
        {"mic": AudioFormat(16000), "file": AudioFormat(48000)},
        negotiated_output_format={"record": AudioFormat(48000)},
    )
    assert plan.sinks["record"]["format"]["sample_rate"] == 48000
    assert plan.sources["file"]["format"]["sample_rate"] == 48000
    collected = {"monitor": [], "record": []}
    with DAGRuntime(plan) as runtime:
        with pytest.raises(GraphRuntimeError, match="process_endpoints"):
            runtime.process(next(iter(audio(16000, 10).ports["audio"])))
        assert runtime.state == "running"
        for key, rate, frames, block, value in (
            ("mic", 16000, 1001, 73, 0.2),
            ("file", 48000, 3003, 301, 0.6),
        ):
            for start in range(0, frames, block):
                for sink, bundle in runtime.process_endpoints(
                    {
                        key: audio(rate, min(block, frames - start), start, value),
                    }
                ).items():
                    collected[sink].extend(bundle.ports["audio"])
        for sink, bundle in runtime.flush_endpoints().items():
            collected[sink].extend(bundle.ports["audio"])
        assert runtime.flush_endpoints() == {}
    for key, expected, rate in (("monitor", 1001, 16000), ("record", 3003, 48000)):
        packets = collected[key]
        assert sum(p.frames for p in packets) == expected
        assert packets[0].media_start == 0 and packets[-1].media_end == Fraction(expected, rate)
        assert all(a.media_end == b.media_start for a, b in zip(packets, packets[1:], strict=False))
        samples = np.concatenate([p.samples for p in packets])
        assert np.isfinite(samples).all()
        np.testing.assert_allclose(samples[400:-400], 0.4, atol=1e-4)


def test_text_only_and_mixed_outputs_do_not_require_dummy_audio():
    document = graph(
        [
            ("keyboard", "core.text_source"),
            ("caption", "core.text_sink"),
            ("mic", "core.source"),
            ("speaker", "core.sink"),
        ],
        [("keyboard.text", "caption.text"), ("mic.audio", "speaker.audio")],
    )
    packet = TextSegment("text-1", "你好 world 日本語", Fraction(1), Fraction(2)).to_packet(
        "keyboard"
    )
    with DAGRuntime(DAGCompiler(registry()).compile(document, AudioFormat(16000))) as runtime:
        outputs = runtime.process_endpoints({"keyboard": PortBundle({"text": (packet,)})})
        assert set(outputs) == {"caption"}
        assert outputs["caption"].ports["text"] == (packet,)
        outputs = runtime.process_endpoints({"mic": audio(16000, 87)})
        assert set(outputs) == {"speaker"}
        assert outputs["speaker"].ports["audio"][0].frames == 87
        assert runtime.process_endpoints({}) == {}
        assert runtime.flush_endpoints() == {}
    text_only = graph(
        [("text", "core.text_source"), ("out", "core.text_sink")], [("text.text", "out.text")]
    )
    with DAGRuntime(DAGCompiler(registry()).compile(text_only, {})) as runtime:
        assert runtime.process_endpoints({"text": PortBundle({"text": (packet,)})})["out"].ports[
            "text"
        ] == (packet,)
        assert runtime.flush_endpoints() == {}


@pytest.mark.parametrize("bad", ["missing", "wrong_format", "wrong_packet", "epoch"])
def test_endpoint_validation_fails_closed(bad):
    document = graph([("mic", "core.source"), ("out", "core.sink")], [("mic.audio", "out.audio")])
    with DAGRuntime(DAGCompiler(registry()).compile(document, AudioFormat(16000))) as runtime:
        key = "missing" if bad == "missing" else "mic"
        bundle = audio(
            48000 if bad == "wrong_format" else 16000,
            160,
            **({"epoch_id": 1} if bad == "epoch" else {}),
        )
        if bad == "wrong_packet":
            bundle = PortBundle({"audio": ("not PCM",)})
        with pytest.raises(GraphRuntimeError):
            runtime.process_endpoints({key: bundle})
        assert runtime.state == "failed" and runtime.completed == {}


def test_compilation_rejects_unknown_missing_and_invalid_endpoint_formats():
    document = graph(
        [("a", "core.source"), ("b", "core.source"), ("out", "core.sink")],
        [("a.audio", "out.audio")],
    )
    for formats in ({"a": AudioFormat(16000)}, {"a": AudioFormat(16000), "b": None}):
        with pytest.raises(ValueError):
            DAGCompiler(registry()).compile(document, formats)
    with pytest.raises(ValueError, match="source-to-sink"):
        DAGCompiler(registry()).compile(document, AudioFormat(16000))


@pytest.mark.parametrize("branches", [2, 3, 8])
def test_merge_normalizes_all_connected_branches_and_preserves_partial_eos(branches):
    nodes = [(f"s{i}", "core.source") for i in range(1, branches + 1)]
    nodes += [("merge", "core.merge"), ("out", "core.sink")]
    edges = [(f"s{i}.audio", f"merge.in{i}") for i in range(1, branches + 1)]
    edges += [("merge.audio", "out.audio")]
    plan = DAGCompiler(registry()).compile(graph(nodes, edges), AudioFormat(16000))
    assert set(next(n for n in plan.nodes if n.node_id == "merge").formats("inputs")) == {
        f"in{i}" for i in range(1, branches + 1)
    }
    with DAGRuntime(plan) as runtime:
        outputs = []
        for i in range(1, branches + 1):
            result = runtime.process_endpoints({f"s{i}": audio(16000, 333, value=i / 10)})
            outputs.extend(result.get("out", PortBundle()).ports.get("audio", ()))
        outputs.extend(runtime.flush_endpoints()["out"].ports["audio"])
        samples = np.concatenate([p.samples for p in outputs])
        assert len(samples) == 333
        np.testing.assert_allclose(samples, (branches + 1) / 20, atol=1e-7)


def test_merge_drains_available_audio_before_checking_the_alignment_budget():
    document = graph(
        [("a", "core.source"), ("b", "core.source"), ("mix", "core.merge"), ("out", "core.sink")],
        [("a.audio", "mix.in1"), ("b.audio", "mix.in2"), ("mix.audio", "out.audio")],
    )
    document["nodes"][2]["settings"] = {"max_hold_frames": 960}
    plan = DAGCompiler(registry()).compile(document, AudioFormat(48000))
    with DAGRuntime(plan) as runtime:
        assert runtime.process_endpoints({"b": audio(48000, 960, value=0.4)}) == {}
        result = runtime.process_endpoints(
            {"a": audio(48000, 960), "b": audio(48000, 480, start=960)}
        )
        samples = np.concatenate([p.samples for p in result["out"].ports["audio"]])
        assert len(samples) == 960
        np.testing.assert_allclose(samples, 0.3)
        tail = runtime.process_endpoints({"a": audio(48000, 480, start=960)})
        assert tail["out"].ports["audio"][0].media_start == Fraction(1, 50)
        assert runtime.flush_endpoints() == {}


def test_merge_refuses_to_drop_an_unmatched_branch_tail():
    document = graph(
        [
            ("a", "core.source"),
            ("b", "core.source"),
            ("merge", "core.merge"),
            ("out", "core.sink"),
        ],
        [("a.audio", "merge.in1"), ("b.audio", "merge.in2"), ("merge.audio", "out.audio")],
    )
    with DAGRuntime(DAGCompiler(registry()).compile(document, AudioFormat(16000))) as runtime:
        runtime.process_endpoints({"a": audio(16000, 333), "b": audio(16000, 320)})
        with pytest.raises(GraphRuntimeError, match="EOS failed"):
            runtime.flush_endpoints()
        assert runtime.state == "failed"


@pytest.mark.parametrize("normalize", [False, True])
def test_merge_independent_gains_sparse_ports_hot_update_and_partial_tail(normalize):
    # The third branch uses in8, so gains must follow port names, not list indexes.
    document = graph(
        [(key, "core.source") for key in ("a", "b", "c")]
        + [("merge", "core.merge"), ("out", "core.sink")],
        [("a.audio", "merge.in1"), ("b.audio", "merge.in2"), ("c.audio", "merge.in8")]
        + [("merge.audio", "out.audio")],
    )
    document["nodes"][-2]["settings"] = {
        "normalize": normalize,
        "gain": 0.5,
        "in1_gain": 0.25,
        "in2_gain": 1.5,
        "in8_gain": -1.0,
    }
    plan = DAGCompiler(registry()).compile(document, AudioFormat(16000))
    divisor = 3 if normalize else 1
    with DAGRuntime(plan) as runtime:
        result = runtime.process_endpoints(
            {
                key: audio(16000, 160, value=value)
                for key, value in (("a", 0.2), ("b", 0.4), ("c", 0.1))
            }
        )
        expected = (0.2 * 0.25 + 0.4 * 1.5 - 0.1) * 0.5 / divisor
        np.testing.assert_allclose(result["out"].ports["audio"][0].samples, expected, atol=1e-7)
        runtime.adapters["merge"].update_parameters({"in2_gain": 0.0}, expected_revision=0)
        # Different block boundaries and an incomplete final block must retain all samples.
        outputs = []
        for key, frames, value in (("a", 173, 0.2), ("b", 160, 0.4), ("c", 173, 0.1)):
            result = runtime.process_endpoints({key: audio(16000, frames, 160, value)})
            outputs.extend(result.get("out", PortBundle()).ports.get("audio", ()))
        result = runtime.process_endpoints({"b": audio(16000, 13, 320, 0.4)})
        outputs.extend(result.get("out", PortBundle()).ports.get("audio", ()))
        outputs.extend(runtime.flush_endpoints()["out"].ports.get("audio", ()))
        assert sum(p.frames for p in outputs) == 173
        np.testing.assert_allclose(
            np.concatenate([p.samples for p in outputs]),
            (0.2 * 0.25 - 0.1) * 0.5 / divisor,
            atol=1e-7,
        )


def test_removed_split_and_mix_are_not_registered_and_invalid_gains_are_rejected():
    modules = registry()
    assert {m["module_id"] for m in modules.describe()} == {"core.merge", "core.delay"}
    for removed in ("core.split", "core.mix"):
        with pytest.raises(ValueError, match="not registered"):
            modules.get(removed)
    for invalid in ({"in1_gain": 2.1}, {"in8_gain": "1"}, {"left_gain": 0.5}):
        with pytest.raises(ValueError):
            modules.get("core.merge").settings(invalid)


def test_direct_fanout_outputs_remain_readonly_and_have_identical_samples():
    document = graph(
        [
            ("a", "core.source"),
            ("left", "core.sink"),
            ("right", "core.sink"),
        ],
        [("a.audio", "left.audio"), ("a.audio", "right.audio")],
    )
    with DAGRuntime(DAGCompiler(registry()).compile(document, AudioFormat(16000))) as runtime:
        outputs = runtime.process_endpoints({"a": audio(16000, 160)})
        left, right = (outputs[key].ports["audio"][0] for key in ("left", "right"))
        np.testing.assert_array_equal(left.samples, right.samples)
        assert not left.samples.flags.writeable and not right.samples.flags.writeable
        with pytest.raises(ValueError):
            left.samples[:] = 1
        runtime.flush_endpoints()


def test_buffered_output_reaches_downstream_and_explicit_queue_budgets_remain_enforced():
    from obliviousmic.graph.execution import create_runtime
    from obliviousmic.sdk import FlushResult
    from tests.helpers import Identity, declaration, registration

    description = declaration("test.buffered", maximum_output_frames=100000, max_tail_frames=100000)

    class Buffered(Identity):
        def start(self, stream):
            self.values = []

        def process(self, bundle):
            self.values.extend(bundle.ports.get("audio", ()))
            return PortBundle()

        def flush(self):
            result = PortBundle({"audio": tuple(self.values)})
            self.values = []
            return FlushResult(result)

    modules = registry()
    modules.register(registration(description, lambda: Buffered(description)))
    document = graph(
        [
            ("source", "core.source"),
            ("buffer", "test.buffered"),
            ("delay", "core.delay"),
            ("sink", "core.sink"),
        ],
        [
            ("source.audio", "buffer.audio"),
            ("buffer.audio", "delay.audio"),
            ("delay.audio", "sink.audio"),
        ],
    )
    plan = DAGCompiler(modules).compile(document, AudioFormat(16000))
    with create_runtime(plan) as runtime:
        assert runtime.limit == 100000
        for start in range(0, 80000, 4000):
            runtime.process_endpoints({"source": audio(16000, 4000, start)})
        output = runtime.flush_endpoints()["sink"].ports["audio"]
        assert sum(p.frames for p in output) == 80000
    with create_runtime(plan, queue_limit_frames=65536) as runtime:
        for start in range(0, 80000, 4000):
            runtime.process_endpoints({"source": audio(16000, 4000, start)})
        with pytest.raises(GraphRuntimeError):
            runtime.flush_endpoints()
    invalid = declaration("test.unbounded", maximum_output_frames=1048577)
    with pytest.raises(ValueError):
        registration(invalid)


def test_merge_automatically_holds_declared_buffered_branch_and_respects_explicit_cap():
    import json

    from obliviousmic.graph.execution import create_runtime
    from obliviousmic.sdk import FlushResult
    from tests.helpers import Identity, declaration, registration

    description = declaration("test.delayed", maximum_output_frames=100000, max_tail_frames=100000)

    class Buffered(Identity):
        def start(self, stream):
            self.values = []

        def process(self, bundle):
            self.values.extend(bundle.ports.get("audio", ()))
            return PortBundle()

        def flush(self):
            values = self.values
            self.values = []
            return FlushResult(PortBundle({"audio": tuple(values)}))

    modules = registry()
    modules.register(registration(description, lambda: Buffered(description)))
    doc = graph(
        [
            ("source", "core.source"),
            ("buffer", "test.delayed"),
            ("merge", "core.merge"),
            ("sink", "core.sink"),
        ],
        [
            ("source.audio", "buffer.audio"),
            ("buffer.audio", "merge.in1"),
            ("source.audio", "merge.in2"),
            ("merge.audio", "sink.audio"),
        ],
    )
    plan = DAGCompiler(modules).compile(doc, AudioFormat(16000))
    join = next(n for n in plan.nodes if n.node_id == "merge")
    assert json.loads(join.settings_json)["max_hold_frames"] == 100000
    with create_runtime(plan) as runtime:
        for start in range(0, 80000, 4000):
            assert runtime.process_endpoints({"source": audio(16000, 4000, start)}) == {}
        result = runtime.flush_endpoints()["sink"].ports["audio"]
        assert sum(p.frames for p in result) == 80000
        np.testing.assert_allclose(np.concatenate([p.samples for p in result]), 0.2)
    next(n for n in doc["nodes"] if n["id"] == "merge")["settings"] = {"max_hold_frames": 1000}
    plan = DAGCompiler(modules).compile(doc, AudioFormat(16000))
    assert (
        json.loads(next(n for n in plan.nodes if n.node_id == "merge").settings_json)[
            "max_hold_frames"
        ]
        == 1000
    )
    with create_runtime(plan) as runtime:
        with pytest.raises(GraphRuntimeError):
            runtime.process_endpoints({"source": audio(16000, 4000)})


def test_buffered_fanout_has_independent_output_port_and_sink_transfer_budgets():
    from obliviousmic.graph.execution import create_runtime
    from obliviousmic.sdk import FlushResult
    from tests.helpers import Identity, declaration, registration

    description = declaration(
        "test.fanout_buffer", maximum_output_frames=600000, max_tail_frames=600000
    )

    class Buffered(Identity):
        def start(self, stream):
            self.values = []

        def process(self, bundle):
            self.values.extend(bundle.ports.get("audio", ()))
            return PortBundle()

        def flush(self):
            values, self.values = self.values, []
            return FlushResult(PortBundle({"audio": tuple(values)}))

    modules = registry()
    modules.register(registration(description, lambda: Buffered(description)))
    doc = graph(
        [
            ("source", "core.source"),
            ("buffer", "test.fanout_buffer"),
            ("a", "core.sink"),
            ("b", "core.sink"),
            ("c", "core.sink"),
        ],
        [
            ("source.audio", "buffer.audio"),
            ("buffer.audio", "a.audio"),
            ("buffer.audio", "b.audio"),
            ("buffer.audio", "c.audio"),
        ],
    )
    with create_runtime(DAGCompiler(modules).compile(doc, AudioFormat(16000))) as runtime:
        for start in range(0, 600000, 4000):
            runtime.process_endpoints({"source": audio(16000, 4000, start)})
        result = runtime.flush_endpoints()
        assert set(result) == {"a", "b", "c"}
        for bundle in result.values():
            assert sum(p.frames for p in bundle.ports["audio"]) == 600000

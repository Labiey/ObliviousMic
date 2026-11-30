from fractions import Fraction
from threading import Barrier, Event
from time import monotonic

import numpy as np
import pytest

from obliviousmic.graph.dag import DAGCompiler
from obliviousmic.graph.dag_runtime import DAGRuntime
from obliviousmic.graph.primitives import register_primitives
from obliviousmic.plugins.declaration import audio, data_port, manifest
from obliviousmic.plugins.gate.runtime import registration as gate_registration
from obliviousmic.sdk import (
    AudioFormat,
    AudioPacket,
    ControlEvent,
    ModuleRegistry,
    PortBundle,
    StreamContext,
)
from tests.helpers import Identity, registration


def registry():
    r = ModuleRegistry()
    register_primitives(r)
    r.register(gate_registration())
    return r


def definition(nodes, edges):
    return {
        "graph_schema": 1,
        "graph_id": "dag",
        "revision": 1,
        "execution": "dag",
        "nodes": [{"id": "source", "type": "core.source"}]
        + nodes
        + [{"id": "sink", "type": "core.sink"}],
        "edges": [{"from": a, "to": b} for a, b in edges],
    }


def packet(start=0, frames=160, **kwargs):
    return AudioPacket(
        np.full((frames, 1), 0.1, np.float32), AudioFormat(16000), Fraction(start, 16000), **kwargs
    )


def test_parallel_audio_branches_meet_at_media_aligned_mix():
    barrier = Barrier(2)
    d = manifest("test.parallel", [audio()], [audio()])

    class Branch(Identity):
        def process(self, bundle):
            barrier.wait(timeout=2)
            return super().process(bundle)

    r = registry()
    r.register(registration(d, lambda: Branch(d)))
    g = definition(
        [
            {"id": "a", "type": "test.parallel", "settings": {"gain": 0.5}},
            {"id": "b", "type": "test.parallel", "settings": {"gain": 1.5}},
            {"id": "mix", "type": "core.merge"},
        ],
        [
            ("source.audio", "a.audio"),
            ("source.audio", "b.audio"),
            ("a.audio", "mix.in1"),
            ("b.audio", "mix.in2"),
            ("mix.audio", "sink.audio"),
        ],
    )
    with DAGRuntime(DAGCompiler(r).compile(g, AudioFormat(16000))) as rt:
        out = rt.process(packet())
        np.testing.assert_allclose(out[0].samples, 0.1, atol=1e-8)
        assert rt.flush() == ()
        # Fanout conversions with identical formats/block grids share one stream.
        assert len(rt.chains) == 4


def test_mixed_block_sizes_and_delay_aligner_preserve_tail():
    r = registry()
    g = definition(
        [
            {"id": "delay", "type": "core.delay", "settings": {"delay_ms": 5}},
            {"id": "mix", "type": "core.merge"},
        ],
        [
            ("source.audio", "delay.audio"),
            ("source.audio", "mix.in1"),
            ("delay.audio", "mix.in2"),
            ("mix.audio", "sink.audio"),
        ],
    )
    with DAGRuntime(DAGCompiler(r).compile(g, AudioFormat(16000))) as rt:
        out = []
        for start in range(0, 321, 17):
            out.extend(rt.process(packet(start, min(17, 321 - start))))
        out.extend(rt.flush())
        samples = np.concatenate([p.samples for p in out])[:, 0]
        assert len(samples) == 401
        np.testing.assert_array_equal(samples[:80], 0)
        np.testing.assert_array_equal(samples[80:], np.float32(0.1))
        assert rt.report()["delay_aligners"][0]["frames"] == 80


def identity_graph(r, factory, async_mode=False, max_wait=700):
    d = manifest(
        "test.identity_control",
        [audio(rates=[16000], channels=[1])],
        [data_port("decision", "control")],
        async_process=async_mode,
    )
    r.register(registration(d, lambda: factory(d)))
    return definition(
        [
            {"id": "identity", "type": "test.identity_control"},
            {
                "id": "gate",
                "type": "core.gate",
                "settings": {"max_wait_ms": max_wait, "onset_protection_ms": 0},
            },
        ],
        [
            ("source.audio", "identity.audio"),
            ("source.audio", "gate.audio"),
            ("identity.decision", "gate.control"),
            ("gate.audio", "sink.audio"),
        ],
    )


class Scores(Identity):
    opened = True

    def process(self, bundle):
        out = []
        for p in bundle.ports["audio"]:
            out.append(ControlEvent("audio", p.media_start, self.opened, p.stream_id, p.epoch_id))
        return PortBundle({"decision": tuple(out)})


def test_gate_matches_boolean_control_pts_and_flushes_fail_closed():
    r = registry()
    g = identity_graph(r, Scores)
    with DAGRuntime(DAGCompiler(r).compile(g, AudioFormat(16000))) as rt:
        out = rt.process(packet())
        assert len(out) == 1
        np.testing.assert_array_equal(out[0].samples, packet().samples)
        rt.flush()

    class Absent(Scores):
        opened = False

    r = registry()
    g = identity_graph(r, Absent)
    with DAGRuntime(DAGCompiler(r).compile(g, AudioFormat(16000))) as rt:
        np.testing.assert_array_equal(rt.process(packet())[0].samples, 0)
        assert (
            next(n for n in rt.monitor_report()["nodes"] if n["id"] == "gate")["gate"]["reason"]
            == "manual_closed"
        )


def test_default_gate_onset_buffer_aligns_at_merge_and_keeps_partial_eos():
    r = registry()
    g = identity_graph(r, Scores)
    next(n for n in g["nodes"] if n["id"] == "gate")["settings"].pop("onset_protection_ms")
    g["nodes"].insert(-1, {"id": "mix", "type": "core.merge"})
    g["edges"] = [e for e in g["edges"] if e["to"] != "sink.audio"]
    g["edges"].extend(
        {"from": a, "to": b}
        for a, b in [
            ("gate.audio", "mix.in1"),
            ("source.audio", "mix.in2"),
            ("mix.audio", "sink.audio"),
        ]
    )
    out = []
    with DAGRuntime(DAGCompiler(r).compile(g, AudioFormat(16000))) as rt:
        for start in range(0, 321, 17):
            out.extend(rt.process(packet(start, min(17, 321 - start))))
        out.extend(rt.flush())
        assert rt.report()["delay_aligners"][0]["frames"] == 3200
    samples = np.concatenate([p.samples for p in out])[:, 0]
    assert len(samples) == 3521
    np.testing.assert_array_equal(samples[:3200], 0)
    np.testing.assert_array_equal(samples[3200:], np.float32(0.1))


def test_identity_monitor_reports_live_signals_gate_state_and_resets_without_private_payloads():
    class PrivateScores(Scores):
        def report_monitor(self):
            return {
                "score": 1.0,
                "veto": 0.8,
                "confidence": 1.0,
                "open_threshold": 0.55,
                "secret": "do-not-publish",
                "text": "private",
            }

    r = registry()
    g = identity_graph(r, PrivateScores)
    with DAGRuntime(DAGCompiler(r).compile(g, AudioFormat(16000))) as rt:
        rt.process(packet())
        report = rt.monitor_report()
        nodes = {n["id"]: n for n in report["nodes"]}
        assert nodes["identity"]["observation"]["score"] == 1
        assert nodes["identity"]["observation"]["veto"] == 0.8
        assert nodes["identity"]["observation"]["age_seconds"] >= 0
        gate = nodes["gate"]["gate"]
        assert gate["opened"] and gate["reason"] == "manual_open"
        assert "open_threshold" not in gate
        assert nodes["identity"]["gate"]["open_threshold"] == 0.55
        assert "secret" not in str(report) and "do-not-publish" not in str(report)
        assert report["edges"] == [{"from": "identity", "to": "gate"}]
        rt.reset(StreamContext("fresh", 1))
        reset = rt.monitor_report()
        assert all(n["observation"]["age_seconds"] is None for n in reset["nodes"])
        assert all(n["gate"]["age_seconds"] is None for n in reset["nodes"])


def test_async_late_result_cannot_reopen_already_emitted_audio():
    release = Event()

    class Slow(Scores):
        def process(self, bundle):
            assert release.wait(2)
            return super().process(bundle)

    r = registry()
    g = identity_graph(r, Slow, True, 0)
    with DAGRuntime(DAGCompiler(r).compile(g, AudioFormat(16000)), mode="realtime") as rt:
        first = rt.process(packet())
        np.testing.assert_array_equal(first[0].samples, 0)
        assert (
            next(n for n in rt.monitor_report()["nodes"] if n["id"] == "gate")["gate"]["reason"]
            == "decision_timeout"
        )
        release.set()
        rt.flush()
        assert rt.output_frames == 160
        np.testing.assert_array_equal(first[0].samples, 0)


def test_optional_monitor_failure_never_changes_audio_lifecycle():
    class BrokenMonitor(Scores):
        def report_monitor(self):
            raise RuntimeError("monitor unavailable")

    r = registry()
    g = identity_graph(r, BrokenMonitor)
    with DAGRuntime(DAGCompiler(r).compile(g, AudioFormat(16000))) as rt:
        np.testing.assert_array_equal(rt.process(packet())[0].samples, packet().samples)
        assert rt.state == "running"
        assert rt.adapters["identity"].state == "running"


def test_async_analysis_drains_accumulated_bundles_without_one_launch_per_input_limit():
    entered, release = Event(), Event()
    batches = []

    class Delayed(Scores):
        def process(self, bundle):
            batches.append(len(bundle.ports["audio"]))
            entered.set()
            assert release.wait(2)
            return super().process(bundle)

    r = registry()
    graph = identity_graph(r, Delayed, True)
    with DAGRuntime(DAGCompiler(r).compile(graph, AudioFormat(16000)), mode="realtime") as rt:
        try:
            output = list(rt.process(packet()))
            assert entered.wait(2)
            first = rt.async_jobs["identity"][0]
            for pos in range(160, 1280, 160):
                output.extend(rt.process(packet(pos)))
            release.set()
            first.result(timeout=2)
            output.extend(rt.process(packet(1280)))
            if "identity" in rt.async_jobs:
                rt.async_jobs["identity"][0].result(timeout=2)
            output.extend(rt.flush())
            assert [batch for batch in batches if batch] == [1, 8]
            assert not rt.pending["identity"] and not rt.queued_at
            assert sum(p.frames for p in output) == 1440
            assert [p.media_start for p in output] == [
                Fraction(i, 16000) for i in range(0, 1440, 160)
            ]
        finally:
            release.set()


def test_epoch_reset_and_type_cycle_validation():
    r = registry()
    g = identity_graph(r, Scores)
    with DAGRuntime(DAGCompiler(r).compile(g, AudioFormat(16000))) as rt:
        rt.process(packet())
        out = rt.process(packet(epoch_id=1, flags=frozenset({"discontinuity"})))
        assert out[0].epoch_id == 1
        with pytest.raises(RuntimeError):
            rt.process(packet(160))
    g["edges"].append({"from": "gate.audio", "to": "identity.audio"})
    with pytest.raises(ValueError):
        DAGCompiler(r).compile(g, AudioFormat(16000))


def test_async_deadline_fails_closed_and_metrics_remain_bounded():
    entered, release = Event(), Event()

    class Blocked(Scores):
        def process(self, bundle):
            entered.set()
            assert release.wait(2)
            return super().process(bundle)

    r = registry()
    graph = identity_graph(r, Blocked, True, 0)
    runtime = DAGRuntime(
        DAGCompiler(r).compile(graph, AudioFormat(16000)), mode="realtime", deadline_seconds=0.1
    )
    try:
        runtime.prepare()
        runtime.start()
        pcm = runtime.process(packet())
        assert entered.wait(2)
        future, generation, job_id, _ = runtime.async_jobs["identity"]
        runtime.async_jobs["identity"] = (future, generation, job_id, monotonic() - 1)
        with pytest.raises(RuntimeError) as failure:
            runtime.process(packet(160))
        assert "deadline" in str(failure.value.__cause__)
        np.testing.assert_array_equal(pcm[0].samples, 0)
        nodes = {n["id"]: n for n in runtime.report()["nodes"]}
        assert nodes["gate"]["service_rtf"]["p95"] >= 0
        assert nodes["gate"]["queue_wait_seconds"]["p95"] >= 0
    finally:
        release.set()
        runtime.close()

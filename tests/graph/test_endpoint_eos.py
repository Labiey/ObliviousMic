from fractions import Fraction
from threading import Event
from time import monotonic, sleep

import numpy as np
import pytest

from obliviousmic.graph.dag import DAGCompiler
from obliviousmic.graph.dag_runtime import DAGRuntime
from obliviousmic.graph.runtime import GraphRuntimeError
from obliviousmic.sdk import AudioFormat, FlushResult, PortBundle, StreamContext
from tests.graph.test_endpoints import audio, graph, registry
from tests.helpers import Identity, declaration, registration


def until(check):
    deadline = monotonic() + 3
    while not check():
        assert monotonic() < deadline
        sleep(0.002)


def test_finite_branch_flush_is_independent_and_preserves_its_partial_tail():
    entered, release = Event(), Event()
    manifest = declaration("test.tail", async_process=True, max_tail_frames=4096)

    class Tail(Identity):
        def __init__(self):
            super().__init__(manifest)
            self.packets = []

        def process(self, bundle):
            self.packets.extend(bundle.ports.get("audio", ()))
            return PortBundle()

        def flush(self):
            entered.set()
            assert release.wait(3)
            return FlushResult(PortBundle({"audio": tuple(self.packets)}))

        def stop(self):
            # The host must own the returned tail before module stop releases it.
            for packet in self.packets:
                packet.samples.setflags(write=True)
                packet.samples.fill(0)
            self.packets.clear()

    modules = registry()
    modules.register(registration(manifest, Tail))
    document = graph(
        [
            ("file", "core.file_source"),
            ("tail", "test.tail"),
            ("file_out", "core.device_sink"),
            ("mic", "core.capture"),
            ("mic_out", "core.device_sink"),
        ],
        [
            ("file.audio", "tail.audio"),
            ("tail.audio", "file_out.audio"),
            ("mic.audio", "mic_out.audio"),
        ],
    )
    runtime = DAGRuntime(
        DAGCompiler(modules).compile(document, AudioFormat(16000)), mode="realtime"
    )
    outputs = []
    try:
        runtime.prepare()
        runtime.start()
        runtime.process_endpoints({"file": audio(16000, 333)})
        started = monotonic()
        runtime.end_sources(["file"])
        assert monotonic() - started < 0.2

        def flushing():
            runtime.process_endpoints({})
            return entered.is_set()

        until(flushing)
        for i in range(20):
            result = runtime.process_endpoints({"mic": audio(16000, 160, i * 160)})
            assert result["mic_out"].ports["audio"][0].frames == 160
        assert "file_out" not in runtime.ended_sinks
        release.set()

        def finished():
            result = runtime.process_endpoints({})
            outputs.extend(result.get("file_out", PortBundle()).ports.get("audio", ()))
            return "file_out" in runtime.ended_sinks

        until(finished)
        assert sum(p.frames for p in outputs) == 333
        assert outputs[0].media_start == 0 and outputs[-1].media_end == Fraction(333, 16000)
        np.testing.assert_array_equal(np.concatenate([p.samples for p in outputs]), np.float32(0.2))
        assert runtime.end_sources(["file"]) == {}
        assert runtime.state == "running"
        runtime.flush_endpoints()
        np.testing.assert_array_equal(np.concatenate([p.samples for p in outputs]), np.float32(0.2))
    finally:
        release.set()
        runtime.close()


def test_join_waits_for_all_ended_producers_and_reset_reopens_sources():
    document = graph(
        [("a", "core.source"), ("b", "core.source"), ("mix", "core.merge"), ("out", "core.sink")],
        [("a.audio", "mix.in1"), ("b.audio", "mix.in2"), ("mix.audio", "out.audio")],
    )
    with DAGRuntime(DAGCompiler(registry()).compile(document, AudioFormat(16000))) as runtime:
        outputs = []
        for result in (
            runtime.process_endpoints({"a": audio(16000, 333), "b": audio(16000, 320)}),
            runtime.end_sources(["a"]),
            runtime.process_endpoints({"b": audio(16000, 13, 320)}),
            runtime.flush_endpoints(),
        ):
            outputs.extend(result.get("out", PortBundle()).ports.get("audio", ()))
        assert sum(p.frames for p in outputs) == 333
        runtime.reset(StreamContext("new", 1))
        assert not runtime.ended and not runtime.ending_jobs
        result = runtime.process_endpoints(
            {
                "a": audio(16000, 160, stream_id="new", epoch_id=1),
                "b": audio(16000, 160, stream_id="new", epoch_id=1),
            }
        )
        assert result["out"].ports["audio"][0].frames == 160


def test_injecting_an_ended_source_fails_closed():
    document = graph(
        [("source", "core.source"), ("out", "core.sink")], [("source.audio", "out.audio")]
    )
    with DAGRuntime(DAGCompiler(registry()).compile(document, AudioFormat(16000))) as runtime:
        runtime.end_sources(["source"])
        with pytest.raises(GraphRuntimeError):
            runtime.process_endpoints({"source": audio(16000, 160)})
        assert runtime.state == "failed"


def test_transaction_eos_before_first_packet_keeps_the_other_source_and_epoch(tmp_path):
    from tests.web.test_endpoint_devices import manager

    document = graph(
        [
            ("file", "core.file_source"),
            ("file_out", "core.sink"),
            ("mic", "core.capture"),
            ("mic_out", "core.sink"),
        ],
        [("file.audio", "file_out.audio"), ("mic.audio", "mic_out.audio")],
    )
    control = manager(tmp_path, document)
    try:
        assert control.end_sources(["file"]) == {}
        epoch = control.epoch
        result = control.process_endpoints({"mic": audio(16000, 160)})
        assert result["mic_out"].ports["audio"][0].frames == 160
        assert control.epoch == epoch and "file" in control.active.ended
        with pytest.raises(ValueError, match="known source"):
            control.end_sources(["unknown"])
        assert control.active.state == "running"
    finally:
        control.close()

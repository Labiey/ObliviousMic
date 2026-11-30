from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from threading import Event
from time import sleep

from obliviousmic.graph.dag import DAGCompiler
from obliviousmic.graph.dag_runtime import DAGRuntime
from obliviousmic.graph.primitives import Primitive
from obliviousmic.plugins.declaration import audio, data_port, manifest, settings
from obliviousmic.sdk import (
    AudioFormat,
    Manifest,
    ModuleRegistration,
    ModuleRegistry,
    PortBundle,
    TextSegment,
)
from tests.graph.test_endpoints import audio as pcm
from tests.graph.test_endpoints import graph


def plan(factory, **processing):
    declaration = manifest("example.speech", [data_port("text")], [data_port("text")], **processing)
    factory.MANIFEST = declaration
    registry = ModuleRegistry()
    registry.register(ModuleRegistration(Manifest(declaration), settings({}), factory))
    graph = {
        "graph_schema": 1,
        "graph_id": "batch",
        "revision": 1,
        "execution": "dag",
        "nodes": [
            {"id": "source", "type": "core.text_source"},
            {"id": "module", "type": "example.speech"},
            {"id": "sink", "type": "core.text_sink"},
        ],
        "edges": [
            {"from": "source.text", "to": "module.text"},
            {"from": "module.text", "to": "sink.text"},
        ],
    }
    return DAGCompiler(registry).compile(graph, {})


def packets(start, end):
    return PortBundle(
        {
            "text": tuple(
                TextSegment(str(i), str(i), Fraction(i), Fraction(i + 1)).to_packet("source")
                for i in range(start, end)
            )
        }
    )


def test_async_batch_limit_preserves_text_order_and_does_not_merge_network_calls():
    entered, release = Event(), Event()
    calls = []

    class Echo(Primitive):
        def process(self, bundle):
            calls.append(len(bundle.ports["text"]))
            entered.set()
            assert release.wait(2)
            return bundle

    with DAGRuntime(
        plan(Echo, async_process=True, maximum_batch_packets=1, deadline_seconds=2), mode="realtime"
    ) as runtime:
        assert runtime.process_endpoints({"source": packets(0, 1)}) == {}
        assert entered.wait(1)
        assert runtime.process_endpoints({"source": packets(1, 5)}) == {}
        release.set()
        result = runtime.flush_endpoints()["sink"].ports["text"]
        assert [p.value["id"] for p in result] == [str(i) for i in range(5)]
        assert calls == [1] * 5


def test_node_specific_deadline_applies_to_synchronous_processing():
    class Slow(Primitive):
        def process(self, bundle):
            sleep(0.04)
            return bundle

    with DAGRuntime(plan(Slow, deadline_seconds=0.5), deadline_seconds=0.01) as runtime:
        assert runtime.process_endpoints({"source": packets(0, 1)})["sink"].ports["text"]
        assert runtime.flush_endpoints() == {}


def test_queued_utterance_age_is_not_its_execution_deadline():
    class Speech(Primitive):
        def process(self, bundle):
            sleep(0.04)
            return bundle

    with DAGRuntime(
        plan(Speech, async_process=True, maximum_batch_packets=1, deadline_seconds=0.3),
        mode="realtime",
    ) as runtime:
        # The last request waits longer than its execution deadline in the FIFO,
        # but each request finishes within its own deadline and retains order.
        runtime.process_endpoints({"source": packets(0, 12)})
        result = runtime.flush_endpoints()["sink"].ports["text"]
        assert [p.value["id"] for p in result] == [str(i) for i in range(12)]
        assert runtime.report()["nodes"][0]["queue_wait_seconds"]["p95"] > 0.3


def test_an_occupied_async_pool_cannot_block_the_audio_pool():
    entered, release = Event(), Event()

    class Slow(Primitive):
        def process(self, bundle):
            entered.set()
            assert release.wait(3)
            return bundle

    class Audio(Primitive):
        def process(self, bundle):
            return bundle

    class FastText(Audio):
        pass

    registry = ModuleRegistry()
    for factory, spec in (
        (
            Slow,
            manifest(
                "example.slow",
                [data_port("text")],
                [data_port("text")],
                async_process=True,
                deadline_seconds=3,
            ),
        ),
        (
            FastText,
            manifest(
                "example.fast_text",
                [data_port("text")],
                [data_port("text")],
                async_process=True,
                deadline_seconds=0.1,
            ),
        ),
        (Audio, manifest("example.audio", [audio()], [audio()], deadline_seconds=0.5)),
    ):
        factory.MANIFEST = spec
        registry.register(ModuleRegistration(Manifest(spec), settings({}), factory))
    definition = graph(
        [
            ("source", "core.text_source"),
            ("slow", "example.slow"),
            ("captions", "core.text_sink"),
            ("waiting", "example.fast_text"),
            ("waiting_captions", "core.text_sink"),
            ("mic", "core.capture"),
            ("audio", "example.audio"),
            ("speaker", "core.device_sink"),
        ],
        [
            ("source.text", "slow.text"),
            ("slow.text", "captions.text"),
            ("source.text", "waiting.text"),
            ("waiting.text", "waiting_captions.text"),
            ("mic.audio", "audio.audio"),
            ("audio.audio", "speaker.audio"),
        ],
    )
    plan = DAGCompiler(registry).compile(definition, AudioFormat(16000))
    with DAGRuntime(plan, mode="realtime", workers=1) as runtime:
        try:
            runtime.process_endpoints({"source": packets(0, 1)})
            assert entered.wait(1)
            sleep(0.15)  # The other text node is still waiting for its worker.
            for i in range(4):
                outputs = runtime.process_endpoints({"mic": pcm(16000, 160, i * 160)})
                assert outputs["speaker"].ports["audio"][0].frames == 160
            assert runtime.state == "running"
        finally:
            release.set()
        final = runtime.flush_endpoints()
        assert final["captions"].ports["text"][0].value["id"] == "0"
        assert final["waiting_captions"].ports["text"][0].value["id"] == "0"


def test_ready_async_audio_starts_while_a_synchronous_sibling_is_running():
    sync_started, async_started, release = Event(), Event(), Event()

    class Blocking(Primitive):
        def process(self, bundle):
            sync_started.set()
            assert release.wait(3)
            return bundle

    class Analysis(Primitive):
        def process(self, bundle):
            async_started.set()
            return bundle

    registry = ModuleRegistry()
    for factory, name, asynchronous in (
        (Blocking, "example.blocking", False),
        (Analysis, "example.analysis", True),
    ):
        spec = manifest(name, [audio()], [audio()], async_process=asynchronous)
        factory.MANIFEST = spec
        registry.register(ModuleRegistration(Manifest(spec), settings({}), factory))
    document = graph(
        [
            ("mic", "core.source"),
            ("sync", "example.blocking"),
            ("async", "example.analysis"),
            ("sync_sink", "core.sink"),
            ("async_sink", "core.sink"),
        ],
        [
            ("mic.audio", "sync.audio"),
            ("mic.audio", "async.audio"),
            ("sync.audio", "sync_sink.audio"),
            ("async.audio", "async_sink.audio"),
        ],
    )
    compiled = DAGCompiler(registry).compile(document, AudioFormat(16000))
    with DAGRuntime(compiled, mode="realtime", workers=1) as runtime, ThreadPoolExecutor(1) as loop:
        tick = loop.submit(runtime.process_endpoints, {"mic": pcm(16000, 160)})
        try:
            assert sync_started.wait(1)
            assert async_started.wait(1)
        finally:
            release.set()
        result = tick.result(timeout=2)
        assert result["sync_sink"].ports["audio"][0].frames == 160
        final = runtime.flush_endpoints()
        assert (result.get("async_sink") or final["async_sink"]).ports["audio"][0].frames == 160

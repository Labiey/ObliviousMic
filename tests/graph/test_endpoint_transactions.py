from fractions import Fraction

import numpy as np
import pytest

from obliviousmic.__main__ import builtin_registry
from obliviousmic.plugins.declaration import data_port
from obliviousmic.sdk import AudioFormat, AudioPacket, PortBundle, StreamContext, TextSegment
from obliviousmic.transactions import SafeGraph, TransactionManager
from tests.helpers import Identity, declaration, registration


def document(revision=1):
    return {
        "graph_schema": 1,
        "graph_id": "named",
        "revision": revision,
        "execution": "dag",
        "nodes": [
            {"id": "mic", "type": "core.capture"},
            {"id": "file", "type": "core.file_source"},
            {"id": "text", "type": "core.text_source"},
            {"id": "monitor", "type": "core.device_sink"},
            {"id": "record", "type": "core.file_sink"},
            {"id": "captions", "type": "core.text_sink"},
        ],
        "edges": [
            {"from": "mic.audio", "to": "monitor.audio"},
            {"from": "file.audio", "to": "record.audio"},
            {"from": "text.text", "to": "captions.text"},
        ],
    }


def audio(rate, frames, start=0, epoch=0):
    return PortBundle.audio(
        AudioPacket(
            np.full((frames, 1), 0.1, np.float32),
            AudioFormat(rate),
            Fraction(start, rate),
            epoch_id=epoch,
        )
    )


def text(identifier="one", epoch=0):
    return PortBundle(
        {
            "text": (
                TextSegment(identifier, "私有字幕", Fraction(0), Fraction(1), "zh").to_packet(
                    "text", StreamContext("main", epoch)
                ),
            )
        }
    )


def test_mixed_independent_formats_commit_process_and_restore_without_dropping_endpoints(tmp_path):
    manager = TransactionManager(builtin_registry(), root=tmp_path)
    tx = manager.stage(
        document(),
        expected_revision=0,
        input_formats={"mic": AudioFormat(16000), "file": AudioFormat(44100)},
        output_formats={"monitor": AudioFormat(16000), "record": AudioFormat(44100)},
    )
    assert tx.state == "READY"
    manager.request_commit(tx.id, idle=True)
    result = manager.process_endpoints(
        {"mic": audio(16000, 160), "file": audio(44100, 441), "text": text()}
    )
    assert set(result) == {"monitor", "record", "captions"}
    assert result["monitor"].ports["audio"][0].frames == 160
    assert result["record"].ports["audio"][0].format == AudioFormat(44100)
    assert TextSegment.from_packet(result["captions"].ports["text"][0]).text == "私有字幕"
    assert manager.process_endpoints({}) == {}
    with pytest.raises(ValueError, match="process_endpoints"):
        manager.process(audio(16000, 160, 160).ports["audio"][0])
    assert not isinstance(manager.active, SafeGraph)
    manager.close()
    restored = TransactionManager(builtin_registry(), root=tmp_path)
    restored.restore()
    assert restored.compiled.sources["file"]["format"]["sample_rate"] == 44100
    result = restored.process_endpoints({"file": audio(44100, 441), "text": text("restored")})
    assert set(result) == {"record", "captions"} and not isinstance(restored.active, SafeGraph)
    restored.close()


def test_multi_input_epochs_require_explicit_reset_and_unknown_sources_do_not_destroy_graph(
    tmp_path,
):
    manager = TransactionManager(builtin_registry(), root=tmp_path)
    tx = manager.stage(document(), expected_revision=0)
    manager.request_commit(tx.id, idle=True)
    manager.process_endpoints({"text": text()})
    with pytest.raises(ValueError, match="reset_endpoints"):
        manager.process_endpoints({"text": text("new", 2)})
    manager.reset_endpoints(StreamContext("main", 2))
    result = manager.process_endpoints({"text": text("new", 2)})
    assert result["captions"].ports["text"][0].epoch_id == manager.epoch
    with pytest.raises(ValueError, match="unknown"):
        manager.process_endpoints({"unrelated": text()})
    assert not isinstance(manager.active, SafeGraph)
    manager.close()


def text_only(revision=1):
    return {
        "graph_schema": 1,
        "graph_id": "text",
        "revision": revision,
        "execution": "dag",
        "nodes": [
            {"id": "text", "type": "core.text_source"},
            {"id": "captions", "type": "core.text_sink"},
        ],
        "edges": [{"from": "text.text", "to": "captions.text"}],
    }


def test_text_only_health_probe_and_activation_suppress_uncertain_transcripts(tmp_path):
    manager = TransactionManager(builtin_registry(), root=tmp_path)
    tx = manager.stage(text_only(), expected_revision=0, input_formats={})
    assert tx.state == "READY"
    manager.request_commit(tx.id, idle=True)
    candidate = manager.stage(text_only(2), expected_revision=1, input_formats={})
    manager.request_commit(candidate.id)
    result = manager.process_endpoints({"text": text()})
    assert not result["captions"].ports["text"]
    manager.persistence.result(timeout=2)
    manager.process_endpoints({})
    assert candidate.state == "COMMITTED"
    assert manager.process_endpoints({"text": text("committed")})["captions"].ports["text"]
    manager.close()


@pytest.mark.parametrize("source_rate", [44100, 48000])
def test_health_probe_covers_internal_resampling_grid_before_delayed_merge(tmp_path, source_rate):
    modules = builtin_registry()
    for name, rate in [("test.low", 16000), ("test.high", 48000)]:
        spec = declaration(name, rates=(rate,), channels=(1,))
        if name == "test.low":
            spec["ports"]["outputs"].append(data_port("decision", "control"))
        modules.register(registration(spec))
    graph = {
        "graph_schema": 1,
        "graph_id": "resampled_merge",
        "revision": 1,
        "execution": "dag",
        "nodes": [
            {"id": "mic", "type": "core.capture"},
            {"id": "clips", "type": "core.soundboard"},
            {"id": "low", "type": "test.low"},
            {"id": "gate", "type": "core.gate"},
            {"id": "high", "type": "test.high"},
            {"id": "merge", "type": "core.merge"},
            {"id": "vb", "type": "core.device_sink"},
            {"id": "headphones", "type": "core.device_sink"},
        ],
        "edges": [
            {"from": "mic.audio", "to": "low.audio"},
            {"from": "low.audio", "to": "gate.audio"},
            {"from": "low.decision", "to": "gate.control"},
            {"from": "gate.audio", "to": "high.audio"},
            {"from": "high.audio", "to": "merge.in1"},
            {"from": "clips.audio", "to": "merge.in2"},
            {"from": "merge.audio", "to": "vb.audio"},
            {"from": "clips.audio", "to": "headphones.audio"},
        ],
    }
    manager = TransactionManager(modules, root=tmp_path, input_format=AudioFormat(source_rate))
    try:
        tx = manager.stage(
            graph,
            expected_revision=0,
            input_formats={"mic": AudioFormat(source_rate), "clips": AudioFormat(48000, 2)},
            output_formats={"vb": AudioFormat(48000), "headphones": AudioFormat(192000)},
        )
        # Even with equal-rate source/sink endpoints, an internal 16 kHz hop
        # must not shorten only one branch by a sample during the EOS probe.
        assert tx.state == "READY", tx.report()
        manager.request_commit(tx.id, idle=True)
        assert tx.state == "COMMITTED"
    finally:
        manager.close()


def test_endpoint_changes_require_idle_activation(tmp_path):
    manager = TransactionManager(builtin_registry(), root=tmp_path)
    tx = manager.stage(text_only(), expected_revision=0, input_formats={})
    manager.request_commit(tx.id, idle=True)
    tx = manager.stage(document(2), expected_revision=1)
    assert tx.state == "READY"
    with pytest.raises(ValueError, match="idle"):
        manager.request_commit(tx.id)
    assert tx.state == "READY"
    manager.request_commit(tx.id, idle=True)
    assert tx.state == "COMMITTED"
    manager.close()


def test_failed_named_candidate_rolls_back_and_never_leaks_audio_or_transcripts(tmp_path):
    modules = builtin_registry()
    old = declaration("test.old")
    bad = declaration("test.bad")

    class Bad(Identity):
        def process(self, bundle):
            if any(np.any(p.samples) for p in bundle.ports.get("audio", ())):
                raise ValueError("failed")
            return super().process(bundle)

    modules.register(registration(old))
    modules.register(registration(bad, lambda: Bad(bad)))

    def graph(revision, kind):
        doc = text_only(revision)
        doc["nodes"] += [
            {"id": "source", "type": "core.capture"},
            {"id": "processor", "type": kind},
            {"id": "sink", "type": "core.device_sink"},
        ]
        doc["edges"] += [
            {"from": "source.audio", "to": "processor.audio"},
            {"from": "processor.audio", "to": "sink.audio"},
        ]
        return doc

    manager = TransactionManager(modules, root=tmp_path)
    tx = manager.stage(graph(1, "test.old"), expected_revision=0)
    manager.request_commit(tx.id, idle=True)
    manager.process_endpoints({"source": audio(16000, 160)})
    tx = manager.stage(graph(2, "test.bad"), expected_revision=1)
    assert tx.state == "READY"
    manager.request_commit(tx.id)
    result = manager.process_endpoints({"source": audio(16000, 160, 160), "text": text()})
    assert tx.state == "ROLLED_BACK" and manager.revision == 1
    assert not result["captions"].ports["text"]
    assert all(not p.samples.any() for p in result["sink"].ports["audio"])
    resumed = manager.process_endpoints({"source": audio(16000, 160, 320), "text": text("after")})
    assert np.max(resumed["sink"].ports["audio"][0].samples) > 0
    assert resumed["captions"].ports["text"]
    manager.close()


def test_named_format_mapping_order_does_not_change_primary_format_or_plan_identity():
    from obliviousmic.graph.execution import compile_graph

    left = {"mic": AudioFormat(16000), "file": AudioFormat(44100)}
    right = dict(reversed(list(left.items())))
    modules = builtin_registry()
    a = compile_graph(document(), modules, left)
    b = compile_graph(document(), modules, right)
    assert a.input_format == b.input_format == AudioFormat(16000)
    assert a.graph_hash == b.graph_hash

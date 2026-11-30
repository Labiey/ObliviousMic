import copy

import pytest

from obliviousmic.graph import GraphCompileError, GraphCompiler
from obliviousmic.plugins.loudness import registration as loudness
from obliviousmic.sdk import AudioFormat, ModuleRegistry
from tests.helpers import declaration, registration


def graph():
    return {
        "graph_schema": 1,
        "graph_id": "linear",
        "revision": 1,
        "nodes": [
            {"id": "source", "type": "core.source"},
            {"id": "a", "type": "test.fixed"},
            {"id": "b", "type": "test.identity"},
            {"id": "sink", "type": "core.sink"},
        ],
        "edges": [
            {"from": "source.audio", "to": "a.audio"},
            {"from": "a.audio", "to": "b.audio"},
            {"from": "b.audio", "to": "sink.audio"},
        ],
    }


def compiler():
    registry = ModuleRegistry()
    registry.register(registration(declaration("test.fixed", rates=(16000,), channels=(1,))))
    registry.register(registration())
    registry.register(loudness())
    return GraphCompiler(registry)


def test_formats_are_negotiated_and_no_redundant_resampling():
    result = compiler().compile(graph(), AudioFormat(48000, 2))
    stages = result.report()["stages"]
    converters = [stage for stage in stages if stage["type"] == "core.resampler"]
    assert [
        (s["input_format"]["sample_rate"], s["output_format"]["sample_rate"]) for s in converters
    ] == [(48000, 16000), (16000, 48000)]
    modules = [stage for stage in result.stages if stage.registration is not None]
    assert all(stage.input_format == AudioFormat(16000) for stage in modules)
    assert stages[0]["type"] == "core.channel_mapper"
    assert result.output_format == AudioFormat(48000, 2)
    assert all(stage["reason"] for stage in stages if stage["type"].startswith("core."))


def test_deterministic_snapshot_hash_and_desired_device_format():
    definition = graph()
    original = copy.deepcopy(definition)
    result = compiler().compile(
        definition,
        AudioFormat(16000),
        desired_output_format=AudioFormat(48000),
        negotiated_output_format=AudioFormat(44100),
    )
    repeat = compiler().compile(
        dict(reversed(list(definition.items()))),
        AudioFormat(16000),
        desired_output_format=AudioFormat(48000),
        negotiated_output_format=AudioFormat(44100),
    )
    assert result.graph_hash == repeat.graph_hash
    assert result.report()["desired_output_format"]["sample_rate"] == 48000
    assert result.report()["negotiated_output_format"]["sample_rate"] == 44100
    definition["nodes"].clear()
    assert result.definition == original
    report = result.report()
    report["stages"].clear()
    assert result.report()["stages"]


@pytest.mark.parametrize(
    "mutation,match",
    [
        (lambda d: d["nodes"].append(dict(d["nodes"][1])), "duplicate"),
        (lambda d: d["edges"][0].update(to="missing.audio"), "unknown node"),
        (lambda d: d["edges"][0].update(to="a.missing"), "unknown port"),
        (lambda d: d["edges"].append({"from": "b.audio", "to": "a.audio"}), "cycle"),
        (lambda d: d["edges"].append({"from": "source.audio", "to": "b.audio"}), "serial"),
        (lambda d: d["edges"].pop(), "serial"),
        (lambda d: d["nodes"][1].update(settings={"unknown": True}), "settings"),
        (lambda d: d["nodes"][1].update(module_version="2.0.0"), "version"),
        (lambda d: d.update(graph_schema=2), "graph_schema"),
    ],
)
def test_invalid_graphs_are_rejected_before_prepare(mutation, match):
    definition = graph()
    mutation(definition)
    with pytest.raises(GraphCompileError, match=match):
        compiler().compile(definition, AudioFormat(48000))


def test_port_type_mismatch_is_located():
    registry = ModuleRegistry()
    manifest = declaration("test.metadata")
    manifest["ports"]["outputs"] = [{"id": "audio", "kind": "metadata", "schema_version": 1}]
    registry.register(registration(manifest))
    definition = graph()
    definition["nodes"][1]["type"] = "test.metadata"
    registry.register(registration())
    with pytest.raises(GraphCompileError, match="incompatible port types"):
        GraphCompiler(registry).compile(definition, AudioFormat(16000))


def test_same_format_inserts_no_rate_or_channel_conversion():
    compiled = compiler().compile(graph(), AudioFormat(16000))
    assert not any(
        stage.kind in {"core.resampler", "core.channel_mapper"} for stage in compiled.stages
    )

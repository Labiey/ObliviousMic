import copy

from obliviousmic.__main__ import builtin_registry
from obliviousmic.graph.compiler import GraphCompiler
from obliviousmic.graph.dag import DAGCompiler
from obliviousmic.graph.format_report import format_report
from obliviousmic.plugins.declaration import audio, data_port, manifest
from obliviousmic.sdk import AudioFormat
from obliviousmic.web.service import WebService
from tests.helpers import Identity, registration
from tests.web.test_api import client, login


def graph(registry):
    document = manifest(
        "test.fixed16",
        [audio(rates=[16000])],
        [audio(rates=[16000]), data_port("control", "control")],
    )
    registry.register(registration(document, lambda: Identity(document)))
    return {
        "graph_schema": 1,
        "graph_id": "rates",
        "revision": 1,
        "execution": "dag",
        "nodes": [
            {"id": "capture", "type": "core.capture"},
            {"id": "gate", "type": "core.gate"},
            {"id": "fixed", "type": "test.fixed16"},
            {"id": "merge", "type": "core.merge"},
            {"id": "sink", "type": "core.device_sink"},
        ],
        "edges": [
            {"from": a, "to": b}
            for a, b in [
                ("capture.audio", "gate.audio"),
                ("fixed.control", "gate.control"),
                ("capture.audio", "fixed.audio"),
                ("gate.audio", "merge.in1"),
                ("fixed.audio", "merge.in2"),
                ("merge.audio", "sink.audio"),
            ]
        ],
    }


def test_report_identifies_resampling_on_each_audio_branch_without_guessing_from_control():
    registry = builtin_registry()
    definition = graph(registry)
    plan = DAGCompiler(registry).compile(
        definition, AudioFormat(48000), negotiated_output_format=AudioFormat(192000)
    )
    report = format_report(plan)
    assert report["nodes"]["gate"]["inputs"]["audio"]["sample_rate"] == 48000
    assert report["nodes"]["fixed"]["outputs"]["audio"]["sample_rate"] == 16000
    assert report["nodes"]["merge"]["inputs"]["in2"]["sample_rate"] == 48000
    assert set(report["nodes"]["gate"]["inputs"]) == {"audio"}
    assert [
        (e["from"], e["to"], e["input_rate"], e["output_rate"])
        for e in report["edges"]
        if e["resampling"]
    ] == [
        ("capture.audio", "fixed.audio", 48000, 16000),
        ("fixed.audio", "merge.in2", 16000, 48000),
        ("merge.audio", "sink.audio", 48000, 192000),
    ]


def test_format_preview_never_prepares_modules_or_changes_active_graph_and_layout_uses_main(
    tmp_path,
):
    service = WebService(tmp_path)
    definition = graph(service.registry)
    routes = {
        "sample_rate": 48000,
        "channels": 1,
        "output_sample_rate": 44100,
        "output_channels": 1,
    }
    with client(service) as browser:
        login(browser)
        response = browser.post(
            "/api/v1/graphs/rates/formats",
            json={
                "graph": definition,
                "routes": routes,
                "prefer_applied": True,
            },
        )
        assert response.status_code == 200, response.text
        assert response.json()["scope"] == "preview"
        assert response.json()["nodes"]["sink"]["inputs"]["audio"]["sample_rate"] == 44100
        assert not service.jobs.list() and service.manager.compiled is None
        resolved = service.setup.graph(definition, None)
        service.manager.compiled = DAGCompiler(service.registry).compile(
            resolved,
            {"capture": AudioFormat(96000)},
            negotiated_output_format={"sink": AudioFormat(192000)},
        )
        moved = copy.deepcopy(definition)
        moved["revision"] = 33
        moved["nodes"][0]["position"] = {"x": 100, "y": 200}
        response = browser.post(
            "/api/v1/graphs/rates/formats",
            json={
                "graph": moved,
                "routes": routes,
                "prefer_applied": True,
            },
        )
        assert response.status_code == 200, response.text
        assert response.json()["scope"] == "applied"
        assert response.json()["nodes"]["capture"]["outputs"]["audio"]["sample_rate"] == 96000
        assert response.json()["nodes"]["sink"]["inputs"]["audio"]["sample_rate"] == 192000
        moved["edges"] = [e for e in moved["edges"] if e["to"] != "gate.audio"]
        response = browser.post("/api/v1/graphs/rates/formats", json={"graph": moved})
        assert response.status_code == 400
        assert service.manager.compiled.input_format.sample_rate == 96000


def test_text_to_audio_and_text_edges_do_not_inherit_a_microphone_sample_rate():
    registry = builtin_registry()
    document = manifest("test.tts", [data_port("text")], [audio(rates=[48000]), data_port("text")])
    registry.register(registration(document, lambda: Identity(document)))
    definition = {
        "graph_schema": 1,
        "graph_id": "tts",
        "revision": 1,
        "execution": "dag",
        "nodes": [
            {"id": "text", "type": "core.text_source"},
            {"id": "tts", "type": "test.tts"},
            {"id": "sink", "type": "core.device_sink"},
            {"id": "subtitles", "type": "core.text_sink"},
        ],
        "edges": [
            {"from": "text.text", "to": "tts.text"},
            {"from": "tts.audio", "to": "sink.audio"},
            {"from": "tts.text", "to": "subtitles.text"},
        ],
    }
    report = format_report(
        DAGCompiler(registry).compile(
            definition, AudioFormat(16000), negotiated_output_format=AudioFormat(44100)
        )
    )
    assert report["nodes"]["tts"]["inputs"] == {}
    assert report["nodes"]["text"] == {"inputs": {}, "outputs": {}}
    assert len(report["edges"]) == 1
    assert report["edges"][0]["input_rate"] == 48000
    assert report["edges"][0]["output_rate"] == 44100


def test_serial_graph_reports_modules_and_their_actual_resampling_boundary():
    registry = builtin_registry()
    document = manifest("test.fixed", [audio(rates=[16000])], [audio(rates=[16000])])
    registry.register(registration(document, lambda: Identity(document)))
    definition = {
        "graph_schema": 1,
        "graph_id": "serial",
        "revision": 1,
        "nodes": [
            {"id": "in", "type": "core.source"},
            {"id": "fixed", "type": "test.fixed"},
            {"id": "out", "type": "core.sink"},
        ],
        "edges": [
            {"from": "in.audio", "to": "fixed.audio"},
            {"from": "fixed.audio", "to": "out.audio"},
        ],
    }
    report = format_report(
        GraphCompiler(registry).compile(
            definition, AudioFormat(48000), negotiated_output_format=AudioFormat(44100)
        )
    )
    assert [edge["resampling"] for edge in report["edges"]] == [True, True]
    assert report["nodes"]["fixed"]["inputs"]["audio"]["sample_rate"] == 16000

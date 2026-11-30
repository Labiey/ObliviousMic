import json
from fractions import Fraction

import numpy as np
import pytest
import soundfile as sf

from obliviousmic.endpoint_offline import process_endpoint_files
from obliviousmic.sdk import TextSegment
from tests.graph.test_endpoints import graph, registry


def wav(path, rate, frames, value):
    sf.write(path, np.full((frames, 1), value, np.float32), rate, subtype="FLOAT")
    return path


def document():
    return graph(
        [
            ("a", "core.file_source"),
            ("b", "core.file_source"),
            ("text", "core.text_source"),
            ("mix", "core.merge"),
            ("mixed", "core.file_sink"),
            ("original", "core.file_sink"),
            ("captions", "core.text_sink"),
        ],
        [
            ("a.audio", "mix.in1"),
            ("b.audio", "mix.in2"),
            ("mix.audio", "mixed.audio"),
            ("a.audio", "original.audio"),
            ("text.text", "captions.text"),
        ],
    )


def test_multiple_files_rates_and_private_text_publish_complete_named_outputs(tmp_path):
    inputs = {
        "a": wav(tmp_path / "a.wav", 16000, 16333, 0.2),
        "b": wav(tmp_path / "b.wav", 48000, 48999, 0.4),
    }
    outputs = {
        "mixed": tmp_path / "mix.wav",
        "original": tmp_path / "copy.flac",
        "captions": tmp_path / "captions.jsonl",
    }
    private_text = "私有字幕 English 日本語"
    result = process_endpoint_files(
        document(),
        registry(),
        audio_inputs=inputs,
        text_inputs={"text": [TextSegment("s1", private_text, Fraction(0), Fraction(1))]},
        outputs=outputs,
        report_path=tmp_path / "report.json",
    )
    for key in ("mixed", "original"):
        values, rate = sf.read(outputs[key])
        assert rate == 16000 and len(values) == 16333
        np.testing.assert_allclose(values[150:-150], 0.3 if key == "mixed" else 0.2, atol=1e-5)
    caption = json.loads(outputs["captions"].read_text("utf-8"))
    assert caption["private"] and caption["value"]["text"] == private_text
    serialized = json.dumps(result, ensure_ascii=False)
    assert private_text not in serialized and str(tmp_path) not in serialized
    assert result["outputs"]["captions"]["packets"] == 1
    assert not list(tmp_path.glob("*.partial"))


def test_text_only_graph_needs_no_audio_and_retains_endpoint_identity(tmp_path):
    doc = graph(
        [
            ("a", "core.text_source"),
            ("b", "core.text_source"),
            ("x", "core.text_sink"),
            ("y", "core.text_sink"),
        ],
        [("a.text", "x.text"), ("b.text", "y.text")],
    )
    segment = TextSegment("same", "hello", Fraction(100), Fraction(101))
    result = process_endpoint_files(
        doc,
        registry(),
        text_inputs={"a": [segment], "b": [segment]},
        outputs={"x": tmp_path / "x.jsonl", "y": tmp_path / "y.jsonl"},
        report_path=tmp_path / "report.json",
    )
    assert result["runtime"]["input_frames"] == 0
    assert json.loads((tmp_path / "x.jsonl").read_text("utf-8"))["start"] == "100"


def test_invalid_bindings_destinations_and_unmatched_tail_publish_nothing(tmp_path):
    inputs = {
        "a": wav(tmp_path / "a.wav", 16000, 320, 0.2),
        "b": wav(tmp_path / "b.wav", 48000, 480, 0.4),
    }
    outputs = {
        "mixed": tmp_path / "mix.wav",
        "original": tmp_path / "copy.wav",
        "captions": tmp_path / "captions.jsonl",
    }
    options = dict(
        graph=document(),
        registry=registry(),
        audio_inputs=inputs,
        text_inputs={"text": []},
        outputs=outputs,
        report_path=tmp_path / "report.json",
    )
    with pytest.raises(ValueError, match="every output"):
        process_endpoint_files(**{**options, "outputs": {"mixed": outputs["mixed"]}})
    with pytest.raises(ValueError, match="distinct"):
        process_endpoint_files(**{**options, "outputs": {**outputs, "mixed": inputs["a"]}})
    with pytest.raises(Exception, match="EOS failed"):
        process_endpoint_files(**options)
    assert all(not path.exists() for path in outputs.values())
    assert not (tmp_path / "report.json").exists()
    assert not list(tmp_path.glob("*.partial"))


def test_publication_race_rolls_back_our_outputs_and_preserves_the_racing_file(
    tmp_path, monkeypatch
):
    import obliviousmic.endpoint_offline as module

    inputs = {
        "a": wav(tmp_path / "a.wav", 16000, 320, 0.2),
        "b": wav(tmp_path / "b.wav", 48000, 960, 0.4),
    }
    outputs = {
        "mixed": tmp_path / "mix.wav",
        "original": tmp_path / "copy.wav",
        "captions": tmp_path / "captions.jsonl",
    }
    link = module.os.link
    raced = outputs["original"]

    def race(source, destination):
        if destination == raced:
            raced.write_bytes(b"someone else's result")
        link(source, destination)

    monkeypatch.setattr(module.os, "link", race)
    with pytest.raises(FileExistsError):
        process_endpoint_files(
            document(),
            registry(),
            audio_inputs=inputs,
            text_inputs={"text": []},
            outputs=outputs,
            report_path=tmp_path / "report.json",
        )
    assert raced.read_bytes() == b"someone else's result"
    assert not outputs["mixed"].exists() and not outputs["captions"].exists()
    assert not (tmp_path / "report.json").exists()
    assert not list(tmp_path.glob("*.partial"))

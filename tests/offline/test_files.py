import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
import soundfile as sf

from obliviousmic.offline import process_file
from obliviousmic.plugins.loudness import registration as loudness
from obliviousmic.plugins.loudness.dsp import LoudnessNormalizer
from obliviousmic.sdk import ModuleRegistry
from tests.helpers import Identity, declaration, registration


def registry():
    result = ModuleRegistry()
    result.register(loudness())
    return result


def graph():
    return json.loads((Path(__file__).parents[2] / "examples/loudness.json").read_text("utf-8"))


def source(path, frames=16001, rate=16000, channels=1):
    x = np.random.default_rng(5).uniform(-0.1, 0.1, (frames, channels)).astype(np.float32)
    sf.write(path, x, rate, subtype="FLOAT")
    return x


@pytest.mark.parametrize("suffix", [".wav", ".flac"])
@pytest.mark.parametrize("frames", [0, 1, 16001])
def test_file_eos_parity_and_auditable_graph_snapshot(tmp_path, suffix, frames):
    incoming = tmp_path / "input.wav"
    x = source(incoming, frames)
    output = tmp_path / ("output" + suffix)
    if frames == 0 and suffix == ".flac":
        with pytest.raises(ValueError, match="empty stream"):
            process_file(incoming, output, graph(), registry(), graph_runtime_v1=True)
        assert set(tmp_path.iterdir()) == {incoming}
        return
    report = process_file(
        incoming, output, graph(), registry(), graph_runtime_v1=True, block_frames=137
    )
    actual, rate = sf.read(output, dtype="float32", always_2d=True)
    expected = LoudnessNormalizer(16000).process(x[:, 0])
    assert rate == 16000
    assert len(actual) == frames
    np.testing.assert_allclose(actual[:, 0], expected, atol=1.2e-7, rtol=0)
    assert report["input"]["sha256"] == hashlib.sha256(incoming.read_bytes()).hexdigest()
    assert report["output"]["sha256"] == hashlib.sha256(output.read_bytes()).hexdigest()
    assert report["graph_snapshot"] == graph()
    assert len(report["compiled_graph"]["hash"]) == 64
    assert report["output"]["frames"] == frames
    assert report["runtime"]["state"] == "stopped"
    assert report["errors"] == []
    assert report["dropped_frames"] == 0
    saved = Path(str(output) + ".processing.json")
    assert json.loads(saved.read_text("utf-8")) == report
    assert not list(tmp_path.glob("*.partial"))


def test_final_resampling_and_limiter_tail_are_written(tmp_path):
    incoming = tmp_path / "input.wav"
    source(incoming, 48001, 48000)
    definition = graph()
    definition["nodes"][1]["settings"]["lookahead_ms"] = 5
    definition["nodes"][2]["settings"] = {"sample_rate": 16000, "channels": 1}
    output = tmp_path / "out.wav"
    report = process_file(incoming, output, definition, registry(), graph_runtime_v1=True)
    audio, rate = sf.read(output, always_2d=True)
    # Loudness runs at 48k and emits its bounded 240-frame tail before final SoXR EOS.
    assert rate == 16000
    assert len(audio) == round((48001 + 240) * 16000 / 48000)
    assert report["compiled_graph"]["negotiated_output_format"]["sample_rate"] == 16000
    assert report["runtime"]["output_frames"] == len(audio)


def test_failures_leave_no_output_report_or_temporary_and_preserve_input(tmp_path):
    incoming = tmp_path / "input.wav"
    source(incoming)
    original = incoming.read_bytes()
    definition = graph()
    manifest = declaration("test.failure")

    class Fail(Identity):
        def process(self, bundle):
            raise ValueError("processing failure")

    modules = ModuleRegistry()
    modules.register(registration(manifest, lambda: Fail(manifest)))
    definition["nodes"][1].update(type="test.failure", settings={})
    output = tmp_path / "out.wav"
    with pytest.raises(RuntimeError):
        process_file(incoming, output, definition, modules, graph_runtime_v1=True)
    assert incoming.read_bytes() == original
    assert set(tmp_path.iterdir()) == {incoming}


def test_output_report_collision_and_optin_are_checked_before_processing(tmp_path):
    incoming = tmp_path / "input.wav"
    source(incoming)
    with pytest.raises(ValueError, match="graph_runtime_v1"):
        process_file(incoming, tmp_path / "out.wav", graph(), registry())
    with pytest.raises(ValueError, match="distinct"):
        process_file(incoming, incoming, graph(), registry(), graph_runtime_v1=True)
    occupied = tmp_path / "out.wav"
    occupied.write_bytes(b"keep existing")
    with pytest.raises(FileExistsError):
        process_file(incoming, occupied, graph(), registry(), graph_runtime_v1=True)
    assert occupied.read_bytes() == b"keep existing"


def test_report_publication_failure_removes_only_new_staged_result(tmp_path):
    incoming = tmp_path / "input.wav"
    source(incoming)
    real_link = os.link

    def fail_report(source, destination):
        if str(destination).endswith(".processing.json"):
            raise OSError("report unavailable")
        return real_link(source, destination)

    with patch("obliviousmic.offline.os.link", side_effect=fail_report), pytest.raises(OSError):
        process_file(incoming, tmp_path / "out.wav", graph(), registry(), graph_runtime_v1=True)
    assert set(tmp_path.iterdir()) == {incoming}


def test_cli_runs_from_a_clean_import_path_with_default_runtime(tmp_path):
    incoming = tmp_path / "input.wav"
    source(incoming, 161)
    root = Path(__file__).parents[2]
    env = {**os.environ, "PYTHONPATH": str(root / "src")}
    cmd = [
        sys.executable,
        "-m",
        "obliviousmic",
        "offline",
        str(incoming),
        str(tmp_path / "out.wav"),
        "--graph",
        str(root / "examples/loudness.json"),
    ]
    success = subprocess.run(cmd, cwd=tmp_path, env=env, capture_output=True)
    assert success.returncode == 0, success.stderr.decode()
    assert json.loads(success.stdout)["output"]["frames"] == 161
    assert (tmp_path / "data" / "tmp").is_dir()

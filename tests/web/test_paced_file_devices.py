import json

import numpy as np
import pytest
import soundfile as sf

from obliviousmic.endpoint_devices import EndpointDeviceHost
from tests.graph.test_endpoints import graph
from tests.web.test_endpoint_devices import Backend, manager, until


def test_finite_file_releases_its_tail_and_capture_remains_live(tmp_path):
    path = tmp_path / "private.wav"
    sf.write(path, np.full(1001, 0.25, np.float32), 16000, subtype="FLOAT")
    doc = graph(
        [
            ("mic", "core.capture"),
            ("live", "core.device_sink"),
            ("file", "core.file_source"),
            ("delay", "core.delay"),
            ("voice", "core.device_sink"),
        ],
        [
            ("mic.audio", "live.audio"),
            ("file.audio", "delay.audio"),
            ("delay.audio", "voice.audio"),
        ],
    )
    control = manager(tmp_path / "state", doc)
    host = EndpointDeviceHost(control, Backend())
    released = []
    try:
        host.start(
            {"inputs": {"mic": 1}, "outputs": {"live": 2, "voice": 3}},
            files={"file": path},
            release_file=released.append,
        )
        until(lambda: host.outputs["voice"]["eos"])
        item = host.outputs["voice"]
        assert item["enqueued"] == item["ring"].count == 1001
        assert item["buffered"] and released == ["file"]
        output = np.empty((2048, 1), np.float32)
        item["stream"].options["callback"](output, len(output), None, False)
        np.testing.assert_array_equal(output[:1001], 0.25)
        assert not np.any(output[1001:])
        assert item["played"] == 1001 and item["finished"]
        assert item["tail_padding_frames"] == 1047 and not item["underruns"]
        host.inputs["mic"]["stream"].options["callback"](
            np.full((1600, 1), 0.4, np.float32), 1600, None, False
        )
        until(lambda: host.outputs["live"]["enqueued"] > 0)
        assert host.state == "running" and not host.error
        assert host.report()["files"]["file"]["state"] == "ended"
        assert str(path) not in json.dumps(host.report())
        host.stop()
        assert released == ["file"] and path.is_file()  # Local callers retain their source.
    finally:
        host.stop()
        control.close()


def test_file_format_is_negotiated_and_normal_stop_closes_an_unfinished_reader(tmp_path):
    path = tmp_path / "input.wav"
    sf.write(path, np.zeros(48000 * 10, np.float32), 48000)
    doc = graph(
        [("file", "core.file_source"), ("out", "core.device_sink")], [("file.audio", "out.audio")]
    )
    control = manager(tmp_path / "state", doc)
    host = EndpointDeviceHost(control, Backend())
    released = []
    try:
        host.start(
            {"inputs": {}, "outputs": {"out": 1}},
            files={"file": path},
            release_file=released.append,
        )
        until(lambda: host.files["file"].position > 0)
        assert control.compiled.sources["file"]["format"]["sample_rate"] == 48000
        assert host.files["file"].position < 48000  # Paced, not an eager whole-file read.
        assert host.stop()["state"] == "stopped"
        assert released == ["file"] and host.files["file"].closed
        path.rename(tmp_path / "unlocked.wav")
    finally:
        host.stop()
        control.close()


def test_failed_upload_cleanup_blocks_restart_and_can_be_retried_after_stop(tmp_path):
    path = tmp_path / "input.wav"
    sf.write(path, np.zeros(160, np.float32), 16000)
    doc = graph(
        [("file", "core.file_source"), ("out", "core.device_sink")], [("file.audio", "out.audio")]
    )
    control = manager(tmp_path / "state", doc)
    host = EndpointDeviceHost(control, Backend())
    allowed = [False]

    def release(_key):
        if not allowed[0]:
            raise PermissionError("fixture locked upload")

    try:
        bindings = {"inputs": {}, "outputs": {"out": 1}}
        host.start(bindings, files={"file": path}, release_file=release)
        until(lambda: host.state == "error" and not host.worker.is_alive())
        host.stop()
        assert host.cleanup_pending and host.error == "file_cleanup_failed"
        with pytest.raises(ValueError, match="still stopping"):
            host.start(bindings, files={"file": path})
        allowed[0] = True
        assert not host.stop()["cleanup_pending"]
    finally:
        allowed[0] = True
        host.stop()
        control.close()

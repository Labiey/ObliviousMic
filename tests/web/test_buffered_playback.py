import numpy as np

from obliviousmic.endpoint_devices import EndpointDeviceHost
from tests.graph.test_endpoints import graph, registry
from tests.helpers import declaration, registration
from tests.web.test_endpoint_devices import Backend, manager


def test_buffered_capture_waits_for_jitter_headroom_without_dropping_or_trimming_pcm(
    tmp_path, monkeypatch
):
    modules = registry()
    modules.register(registration(declaration("test.buffered", maximum_output_frames=32000)))
    doc = graph(
        [("mic", "core.capture"), ("effect", "test.buffered"), ("sink", "core.device_sink")],
        [("mic.audio", "effect.audio"), ("effect.audio", "sink.audio")],
    )
    control = manager(tmp_path, doc, modules)
    host = EndpointDeviceHost(control, Backend())
    now = [0.0]
    monkeypatch.setattr("obliviousmic.endpoint_devices.monotonic", lambda: now[0])
    try:
        host.start({"inputs": {"mic": 1}, "outputs": {"sink": 2}})
        item = host.outputs["sink"]
        assert item["buffered"] and not item["generated"]
        assert item["ring"].push(np.full((32000, 1), 0.25, np.float32))
        playback = item["stream"].options["callback"]
        out = np.empty((1600, 1), np.float32)
        playback(out, 1600, None, False)
        assert not np.any(out) and item["ring"].count == 32000
        now[0] = 0.24
        playback(out, 1600, None, False)
        assert not np.any(out) and item["ring"].count == 32000
        now[0] = 0.26
        for _ in range(20):
            playback(out, 1600, None, False)
            np.testing.assert_array_equal(out, 0.25)
        assert item["played"] == 32000 and item["ring"].count == 0
        assert not item["underruns"] and not item["governor"].trimmed_frames
        # A late next window records the actual missing frames. Rebuffering waits
        # for headroom again; it does not skip part of the next speech window.
        playback(out, 1600, None, False)
        assert item["underruns"] == 1 and item["missing_frames"] == 1600
        assert item["ring"].push(np.full((32000, 1), 0.5, np.float32))
        playback(out, 1600, None, False)
        assert not np.any(out) and item["ring"].count == 32000
        now[0] = 0.52
        playback(out, 1600, None, False)
        np.testing.assert_array_equal(out, 0.5)
        assert item["waiting_frames"] == 4800
    finally:
        host.stop()
        control.close()

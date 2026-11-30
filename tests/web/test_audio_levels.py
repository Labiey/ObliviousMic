import json
from math import log10, sqrt
from time import monotonic
from unittest.mock import patch

import numpy as np
import pytest

from obliviousmic.__main__ import builtin_registry
from obliviousmic.audio_levels import LevelMeter
from obliviousmic.devices import DeviceHost
from obliviousmic.endpoint_devices import EndpointDeviceHost
from obliviousmic.transactions import TransactionManager
from obliviousmic.web.service import WebService
from tests.graph.test_endpoints import graph
from tests.graph.test_transactions import graph as legacy_graph
from tests.web.test_api import client, login
from tests.web.test_devices import Backend
from tests.web.test_endpoint_devices import Backend as EndpointBackend
from tests.web.test_endpoint_devices import manager, until


def test_channel_weighted_rms_peak_clipping_silence_and_bounded_private_statistics():
    meter = LevelMeter(2)
    first = np.tile(np.array([0.5, -1.1], np.float32), (100, 1))
    saved = first.copy()
    with patch("obliviousmic.audio_levels.monotonic", return_value=1):
        meter.update(first)
        meter.update(np.tile(np.array([0.25, 0], np.float32), (300, 1)))
    report = meter.report(now=1.1)
    assert report["active"]
    assert report["channels"][0]["peak_dbfs"] == pytest.approx(20 * log10(0.5))
    assert report["channels"][0]["rms_dbfs"] == pytest.approx(20 * log10(sqrt(43.75 / 400)))
    assert report["channels"][1]["clipped"]
    np.testing.assert_array_equal(first, saved)
    first.fill(0)
    assert meter.report(now=1.1) == report  # No PCM is retained; reads do not consume peaks.
    assert meter.report(now=1.21)["channels"][0]["peak_dbfs"] is None
    assert not meter.report(False, now=1.1)["active"]
    for _ in range(100):
        meter.update(np.zeros((2, 2), np.float32))
    assert len(meter.blocks) == 64
    assert meter.report()["channels"][0]["rms_dbfs"] is None
    meter.update(np.array([[np.nan, np.inf]], np.float32))
    json.dumps(meter.report(), allow_nan=False)


def test_levels_use_actual_played_output_not_queued_audio_and_reset_on_stop(tmp_path):
    control = manager(
        tmp_path,
        graph([("a", "core.capture"), ("x", "core.device_sink")], [("a.audio", "x.audio")]),
    )
    host = EndpointDeviceHost(control, EndpointBackend())
    try:
        host.start({"inputs": {"a": 7}, "outputs": {"x": 8}})
        host.inputs["a"]["stream"].options["callback"](
            np.full((4000, 1), 0.5, np.float32), 4000, None, False
        )
        until(lambda: host.outputs["x"]["ring"].count >= 2240)
        before = {s["direction"]: s for s in host.levels()}
        assert before["input"]["channels"][0]["peak_dbfs"] == pytest.approx(-6.0206, abs=0.001)
        assert before["output"]["channels"][0]["peak_dbfs"] is None
        out = np.empty((1000, 1), np.float32)
        host.outputs["x"]["stream"].options["callback"](out, 1000, None, False)
        after = {s["direction"]: s for s in host.levels()}
        assert after["output"]["device"] == 8
        assert after["output"]["channels"][0]["peak_dbfs"] == pytest.approx(
            20 * log10(float(np.abs(out).max()))
        )
        assert after["output"]["channels"][0]["rms_dbfs"] == pytest.approx(
            20 * log10(float(np.sqrt(np.mean(out.astype(np.float64) ** 2))))
        )
        host.stop()
        assert all(not s["active"] for s in host.levels())
        assert all(s["channels"][0]["peak_dbfs"] is None for s in host.levels())
    finally:
        host.stop()
        control.close()


def test_legacy_levels_auth_and_high_rate_websocket_dont_open_devices(tmp_path):
    service = WebService(tmp_path)
    host = DeviceHost(service.manager, Backend())
    host.state, host.muted = "running", False
    host.routes.update(input_device=3, output_device=4)
    service.devices = host
    host.input_level.update(np.full((160, 1), 0.25, np.float32))
    try:
        with client(service) as c:
            assert c.get("/api/v1/audio-levels").status_code == 401
            assert c.get("/api/v1/identity-monitor").status_code == 401
            login(c)
            payload = c.get("/api/v1/audio-levels").json()
            assert payload["streams"][0]["device"] == 3
            assert payload["streams"][0]["channels"][0]["peak_dbfs"] == pytest.approx(
                -12.0412, abs=0.001
            )
            with c.websocket_connect("ws://127.0.0.1/ws/v1/events") as socket:
                assert socket.receive_json()["type"] == "metrics"
                start = monotonic()
                assert socket.receive_json()["type"] == "audio_levels"
                identity = socket.receive_json()
                assert identity["type"] == "identity_monitor"
                assert identity["data"]["nodes"] == []
                assert identity["data"]["workspace_profile_id"] is None
                assert socket.receive_json()["type"] == "audio_levels"
                assert monotonic() - start < 0.9
        assert host.input_stream is host.output_stream is None
    finally:
        service.close()


def test_legacy_callbacks_include_underrun_silence_and_restart_resets_levels(tmp_path):
    control = TransactionManager(builtin_registry(), root=tmp_path)
    tx = control.stage(legacy_graph(kind="core.delay"), expected_revision=0)
    control.request_commit(tx.id, idle=True)
    host = DeviceHost(control, Backend(), prefill_seconds=0)
    try:
        host.start()
        host.output.push(np.full((2, 1), 0.5, np.float32))
        out = np.empty((4, 1), np.float32)
        host.output_stream.options["callback"](out, 4, None, False)
        level = host.levels()[1]["channels"][0]
        assert level["peak_dbfs"] == pytest.approx(20 * log10(0.5))
        assert level["rms_dbfs"] == pytest.approx(20 * log10(sqrt(0.125)))
        host.input_stream.options["callback"](np.full((8, 1), 0.25, np.float32), 8, None, False)
        assert host.levels()[0]["channels"][0]["peak_dbfs"] == pytest.approx(20 * log10(0.25))
        host.stop()
        host.start()
        assert all(not s["active"] for s in host.levels())
    finally:
        host.stop()
        control.close()

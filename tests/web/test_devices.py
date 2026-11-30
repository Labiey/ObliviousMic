import subprocess
from fractions import Fraction
from threading import Event
from unittest.mock import patch

import numpy as np
import pytest

from obliviousmic.__main__ import builtin_registry
from obliviousmic.devices import DEVICE_OPEN_TIMEOUT, DeviceHost, OutputRing, probe_progress
from obliviousmic.transactions import TransactionManager, adapters
from tests.graph.test_transactions import graph


class Stream:
    def __init__(self, **options):
        self.options = options
        self.active = self.closed = False

    def start(self):
        self.active = True

    def stop(self):
        self.active = False

    def close(self):
        self.closed = True


class Backend:
    InputStream = OutputStream = Stream

    def query_devices(self, device=None, direction=None):
        info = {
            "name": "test device",
            "max_input_channels": 2,
            "max_output_channels": 2,
            "default_samplerate": 48000,
            "hostapi": 0,
        }
        return [info] if direction is None else info

    def query_hostapis(self):
        return [{"name": "fake"}]

    def check_input_settings(self, **options):
        if options["samplerate"] != 48000:
            raise ValueError("unsupported")

    check_output_settings = check_input_settings


def test_ring_wrap_capacity_and_nonblocking_silence():
    ring = OutputRing(8, 1)
    assert ring.push(np.arange(6, dtype=np.float32)[:, None])
    target = np.empty((4, 1), np.float32)
    assert ring.pull_into(target) == 4
    np.testing.assert_array_equal(target[:, 0], [0, 1, 2, 3])
    assert ring.push(np.arange(6, 12, dtype=np.float32)[:, None])
    assert not ring.push(np.ones((1, 1), np.float32))
    assert ring.pull_into(target) == 4
    np.testing.assert_array_equal(target[:, 0], [4, 5, 6, 7])
    assert ring.pull_into(target) == 4
    np.testing.assert_array_equal(target[:, 0], [8, 9, 10, 11])
    assert ring.pull_into(target) == 0
    np.testing.assert_array_equal(target, 0)


def test_native_open_preflight_timeout_keeps_graph_and_no_audio_worker(tmp_path):
    manager = TransactionManager(builtin_registry(), root=tmp_path)
    tx = manager.stage(graph(), expected_revision=0)
    manager.request_commit(tx.id, idle=True)
    host = DeviceHost(manager, Backend(), prefill_seconds=0)
    host.native_backend = True
    with patch(
        "obliviousmic.devices.subprocess.run",
        side_effect=subprocess.TimeoutExpired(
            "probe",
            DEVICE_OPEN_TIMEOUT,
            output=b'{"stage":"opening_input","elapsed_seconds":0.42}\n',
        ),
    ):
        with pytest.raises(ValueError, match="device_open_timeout"):
            host.start()
    assert host.state == "error" and host.muted and host.worker is None
    assert host.report()["open_diagnostics"]["stage"] == "opening_input"
    assert host.report()["open_diagnostics"]["deadline_seconds"] == DEVICE_OPEN_TIMEOUT
    assert manager.active.report()["state"] == "running"
    host.native_backend = False
    assert host.start()["state"] == "running"
    host.stop()
    manager.close()


def test_native_probe_allows_permission_grace_and_captures_ready_phase(tmp_path):
    manager = TransactionManager(builtin_registry(), root=tmp_path)
    host = DeviceHost(manager, Backend(), prefill_seconds=0)
    response = subprocess.CompletedProcess(
        [], 0, stdout=b'{"stage":"ready","elapsed_seconds":9.2}\n', stderr=b""
    )
    with patch("obliviousmic.devices.subprocess.run", return_value=response) as run:
        assert host._preflight() == {
            "stage": "ready",
            "elapsed_seconds": 9.2,
            "deadline_seconds": DEVICE_OPEN_TIMEOUT,
        }
    assert run.call_args.kwargs["timeout"] == 30
    assert run.call_args.kwargs["check"] is True
    manager.close()


def test_probe_progress_ignores_unstructured_output_and_accepts_text_or_bytes():
    text = 'private driver details\n[]\n{"stage":"unknown","elapsed_seconds":1}\n'
    text += '{"stage":"opening_output","elapsed_seconds":0.12345}\n'
    assert probe_progress(text) == {"stage": "opening_output", "elapsed_seconds": 0.123}
    assert probe_progress(text.encode()) == probe_progress(text)


def test_probe_closes_partial_output_and_reports_its_direction(monkeypatch, capsys):
    import json
    import sys
    from types import SimpleNamespace

    from obliviousmic.device_probe import main

    output = Stream()

    def fail(**_):
        raise ValueError("capture unavailable")

    monkeypatch.setitem(
        sys.modules,
        "sounddevice",
        SimpleNamespace(OutputStream=lambda **_: output, InputStream=fail),
    )
    options = {
        "input_device": None,
        "output_device": None,
        "input_rate": 48000,
        "output_rate": 48000,
        "input_channels": 1,
        "output_channels": 1,
        "block": 480,
    }
    monkeypatch.setattr(sys, "argv", ["probe", json.dumps(options)])
    with pytest.raises(ValueError, match="capture unavailable"):
        main()
    stages = [json.loads(line)["stage"] for line in capsys.readouterr().out.splitlines()]
    assert stages == ["initializing", "opening_output", "opening_input", "closing_output"]
    assert output.closed


def test_device_diagnostics_split_driver_status_and_software_missing_frames(tmp_path):
    from types import SimpleNamespace

    manager = TransactionManager(builtin_registry(), root=tmp_path)
    tx = manager.stage(graph(), expected_revision=0)
    manager.request_commit(tx.id, idle=True)
    host = DeviceHost(manager, Backend(), prefill_seconds=0)
    host.start()
    assert host.output.push(np.ones((2, 1), np.float32))
    out = np.empty((4, 1), np.float32)
    host.output_stream.options["callback"](out, 4, None, SimpleNamespace(output_underflow=True))
    report = host.report()
    assert report["underruns"] == report["software_underruns"] == 1
    assert report["driver_output_underflows"] == report["output_status_events"] == 1
    assert report["missing_output_frames"] == report["output_played_frames"] == 2
    assert report["output_requested_frames"] == 4
    np.testing.assert_array_equal(out[:, 0], [1, 1, 0, 0])
    host.stop()
    host.start()
    assert host.report()["underruns"] == host.report()["missing_output_frames"] == 0
    host.stop()
    manager.close()


def test_capture_prefills_processed_audio_before_playback_starts(tmp_path):
    order = []

    class Input(Stream):
        def start(self):
            super().start()
            order.append("capture")
            block = host.block
            for _ in range(8):
                self.options["callback"](np.ones((block, 1), np.float32) * 0.03, block, None, False)

    class Output(Stream):
        def start(self):
            assert host.output.count >= round(manager.output_format.sample_rate * 0.04)
            order.append("playback")
            super().start()

    backend = Backend()
    backend.InputStream, backend.OutputStream = Input, Output
    manager = TransactionManager(builtin_registry(), root=tmp_path)
    tx = manager.stage(graph(), expected_revision=0)
    manager.request_commit(tx.id, idle=True)
    host = DeviceHost(manager, backend, prefill_seconds=0.04)
    assert host.start()["state"] == "running"
    assert order == ["capture", "playback"]
    assert host.report()["prefill"]["state"] == "ready"
    out = np.empty((host.block, 1), np.float32)
    host.output_stream.options["callback"](out, len(out), None, False)
    assert host.report()["software_underruns"] == 0
    assert host.report()["enqueued_output_frames"] == (
        host.output_played_frames + host.output.count
    )
    host.stop()
    manager.close()


def test_prefill_missing_input_is_bounded_and_closes_unstarted_output(tmp_path):
    manager = TransactionManager(builtin_registry(), root=tmp_path)
    tx = manager.stage(graph(), expected_revision=0)
    manager.request_commit(tx.id, idle=True)
    streams = []

    class Observed(Stream):
        def __init__(self, **options):
            super().__init__(**options)
            streams.append(self)

    backend = Backend()
    backend.InputStream = backend.OutputStream = Observed
    host = DeviceHost(manager, backend, prefill_timeout=0.01)
    with pytest.raises(ValueError, match="output_prefill_timeout"):
        host.start()
    assert host.state == "error" and host.muted
    assert host.report()["prefill"]["state"] == "timeout"
    assert all(stream.closed and not stream.active for stream in streams)
    assert not host.worker.is_alive()
    manager.close()


def test_device_failure_during_prefill_cancels_wait_and_keeps_specific_error(tmp_path):
    class Disconnected(Stream):
        def start(self):
            super().start()
            self.options["finished_callback"]()

    manager = TransactionManager(builtin_registry(), root=tmp_path)
    tx = manager.stage(graph(), expected_revision=0)
    manager.request_commit(tx.id, idle=True)
    backend = Backend()
    backend.InputStream = Disconnected
    host = DeviceHost(manager, backend)
    with pytest.raises(ValueError, match="device_disconnected"):
        host.start()
    assert host.error == "device_disconnected" and host.muted
    assert not host.worker.is_alive()
    manager.close()


def test_excessive_live_playback_backlog_recovers_without_stopping_devices(tmp_path):
    manager = TransactionManager(builtin_registry(), root=tmp_path)
    tx = manager.stage(graph(), expected_revision=0)
    manager.request_commit(tx.id, idle=True)
    host = DeviceHost(manager, Backend(), prefill_seconds=0)
    host.start()
    inp, output = host.input_stream, host.output_stream
    assert host.output.push(np.ones((host.governor.hard + host.block * 10, 1), np.float32))
    host.governor.over_limit_since = -1  # The backlog has outlasted the grace interval.
    out = np.ones((host.block, 1), np.float32)
    output.options["callback"](out, len(out), None, False)
    assert host.state == "running" and host.error is None and not host.muted
    assert not inp.closed and not output.closed
    assert host.governor.recovery_events == 1
    assert host.output.count <= host.governor.target
    assert np.isfinite(out).all()
    host.stop()
    manager.close()


def test_user_stop_and_worker_fault_share_one_ordered_native_handle_cleanup(tmp_path):
    from threading import Thread

    processing, release, capture_stopped = Event(), Event(), Event()
    calls = []

    class Input(Stream):
        def stop(self):
            calls.append("input.stop")
            capture_stopped.set()
            super().stop()

        def close(self):
            assert not host.worker.is_alive()
            calls.append("input.close")
            super().close()

    class Output(Stream):
        def stop(self):
            assert not host.worker.is_alive()
            calls.append("output.stop")
            super().stop()

        def close(self):
            calls.append("output.close")
            super().close()

    manager = TransactionManager(builtin_registry(), root=tmp_path)
    tx = manager.stage(graph(), expected_revision=0)
    manager.request_commit(tx.id, idle=True)

    def process(packet):
        processing.set()
        assert release.wait(2)
        raise ValueError("inference fault concurrent with stop")

    manager.process = process
    backend = Backend()
    backend.InputStream, backend.OutputStream = Input, Output
    host = DeviceHost(manager, backend, prefill_seconds=0)
    host.start()
    inp, output = host.input_stream, host.output_stream
    inp.options["callback"](np.zeros((host.block, 1), np.float32), host.block, None, False)
    assert processing.wait(2)
    stopping = Thread(target=host.stop, daemon=True)
    stopping.start()
    try:
        assert capture_stopped.wait(2)
    finally:
        release.set()
    stopping.join(2)
    assert not stopping.is_alive() and not host.worker.is_alive()
    assert calls == ["input.stop", "output.stop", "input.close", "output.close"]
    assert host.state == "stopped" and inp.closed and output.closed and host.muted
    manager.close()


def test_service_shutdown_does_not_dispose_a_graph_still_in_use_by_a_stalled_worker(tmp_path):
    from obliviousmic.web.service import WebService

    entered, release = Event(), Event()
    service = WebService(tmp_path)
    tx = service.manager.stage(graph(), expected_revision=0)
    service.manager.request_commit(tx.id, idle=True)

    def stalled(packet):
        entered.set()
        release.wait(4)
        return []

    service.manager.process = stalled
    host = service.devices = DeviceHost(service.manager, Backend(), prefill_seconds=0)
    host.start()
    inp, output = host.input_stream, host.output_stream
    inp.options["callback"](np.zeros((host.block, 1), np.float32), host.block, None, False)
    assert entered.wait(2)
    try:
        with pytest.raises(RuntimeError, match="cannot dispose graph"):
            service.close()
        assert not service.manager.closed
        assert not inp.closed and not output.closed and host.muted
    finally:
        release.set()
        host.worker.join(2)
        service.close()


def test_device_negotiation_worker_hot_restart_and_disconnect(tmp_path):
    manager = TransactionManager(builtin_registry(), root=tmp_path)
    tx = manager.stage(graph(), expected_revision=0)
    manager.request_commit(tx.id, idle=True)
    host = DeviceHost(manager, Backend(), prefill_seconds=0)
    assert host.list()[0]["host_api"] == "fake"
    host.configure({"sample_rate": 16000, "output_sample_rate": 16000})
    assert manager.input_format.sample_rate == manager.output_format.sample_rate == 48000
    assert manager.revision == 2
    manager.update_parameters("module", {"target_lufs": -23}, expected_revision=0)
    processed = Event()
    worker_names = []
    original = manager.process

    def observe(packet):
        from threading import current_thread

        worker_names.append(current_thread().name)
        result = original(packet)
        processed.set()
        return result

    manager.process = observe
    host.start()
    inp, out = host.input_stream, host.output_stream
    with pytest.raises(ValueError, match="stop"):
        host.configure({"sample_rate": 48000})
    inp.options["callback"](np.full((host.block, 1), 0.03, np.float32), host.block, None, False)
    assert processed.wait(2)
    assert worker_names == ["obmic-audio-worker"]
    assert adapters(manager.active)["module"].settings["target_lufs"] == -23
    assert adapters(manager.active)["module"].parameter_revision == 1
    assert manager.snapshot_definition()["nodes"][1]["settings"]["target_lufs"] == -23
    pcm = np.empty((host.block, 1), np.float32)
    out.options["callback"](pcm, host.block, None, False)
    assert np.isfinite(pcm).all()
    inp.options["finished_callback"]()
    host.worker.join(2)
    assert host.muted and host.state == "error" and inp.closed and out.closed
    out.options["callback"](pcm, host.block, None, False)
    np.testing.assert_array_equal(pcm, 0)
    host.stop()
    host.configure({"sample_rate": 48000, "output_sample_rate": 48000})
    assert adapters(manager.active)["module"].settings["target_lufs"] == -23
    manager.close()


def test_native_variable_callback_quantum_is_split_without_losing_frames_or_pts(tmp_path):
    manager = TransactionManager(builtin_registry(), root=tmp_path)
    tx = manager.stage(graph(), expected_revision=0)
    manager.request_commit(tx.id, idle=True)
    packets, seen = [], Event()

    def collect(packet):
        packets.append(packet)
        if len(packets) == 3:
            seen.set()
        return []

    manager.process = collect
    host = DeviceHost(manager, Backend(), prefill_seconds=0)
    host.start()
    inp, output = host.input_stream, host.output_stream
    for stream in (inp, output):
        assert stream.options["blocksize"] == 0 and stream.options["latency"] == "low"
    source = np.arange(host.block * 2 + 7, dtype=np.float32)[:, None] / 1000
    inp.options["callback"](source, len(source), None, False)
    assert seen.wait(2)
    assert [p.frames for p in packets] == [host.block, host.block, 7]
    assert [p.media_start for p in packets] == [Fraction(i, 16000) for i in (0, 160, 320)]
    np.testing.assert_array_equal(np.concatenate([p.samples for p in packets]), source)
    assert host.report()["dropped_input_frames"] == host.report()["overruns"] == 0
    assert host.report()["input_callback_max_frames"] == len(source)
    host.stop()
    manager.close()


def test_capture_drop_marks_new_epoch_and_worker_error_closes_devices(tmp_path):
    manager = TransactionManager(builtin_registry(), root=tmp_path)
    tx = manager.stage(graph(), expected_revision=0)
    manager.request_commit(tx.id, idle=True)
    packets = []
    seen = Event()

    def fail(packet):
        packets.append(packet)
        seen.set()
        raise ValueError("simulated failure")

    manager.process = fail
    host = DeviceHost(manager, Backend(), prefill_seconds=0)
    host.start()
    inp, out = host.input_stream, host.output_stream
    push = host.capture.push
    host.capture.push = lambda *_: False
    inp.options["callback"](np.zeros((host.block + 1, 1), np.float32), host.block + 1, None, False)
    host.capture.push = push
    inp.options["callback"](np.zeros((host.block, 1), np.float32), host.block, None, False)
    assert seen.wait(2)
    host.worker.join(2)
    assert packets[0].media_start == Fraction(host.block + 1, 16000)
    assert "discontinuity" in packets[0].flags
    assert host.overruns == 1 and host.muted and inp.closed and out.closed
    host.stop()
    manager.close()

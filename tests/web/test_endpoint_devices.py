import json
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from threading import Event
from time import monotonic, sleep

import numpy as np
import pytest

from obliviousmic.endpoint_devices import EndpointDeviceHost
from obliviousmic.sdk import AudioFormat, AudioPacket, PortBundle
from obliviousmic.transactions import SafeGraph, TransactionManager
from tests.graph.test_endpoints import graph, registry
from tests.helpers import Identity, declaration, registration
from tests.web.test_devices import Stream


class Backend:
    InputStream = OutputStream = Stream

    def query_devices(self, device=None, direction=None):
        return {"name": "device-" + str(device), "hostapi": 0, "default_samplerate": 16000}

    def check_input_settings(self, **options):
        pass

    check_output_settings = check_input_settings


def until(condition):
    deadline = monotonic() + 3
    while not condition():
        assert monotonic() < deadline, "bounded wait expired"
        sleep(0.005)


def manager(tmp_path, document, modules=None):
    result = TransactionManager(modules or registry(), root=tmp_path, probe_frames=160)
    tx = result.stage(document, expected_revision=0)
    assert tx.state == "READY", tx.error
    result.request_commit(tx.id, idle=True)
    return result


def test_independent_microphones_playback_formats_and_text_do_not_share_callbacks(tmp_path):
    doc = graph(
        [
            ("a", "core.capture"),
            ("b", "core.capture"),
            ("text", "core.text_source"),
            ("x", "core.device_sink"),
            ("y", "core.device_sink"),
            ("captions", "core.text_sink"),
        ],
        [("a.audio", "x.audio"), ("b.audio", "y.audio"), ("text.text", "captions.text")],
    )
    control = manager(tmp_path, doc)
    host = EndpointDeviceHost(control, Backend())
    bindings = {"inputs": {"a": 1, "b": 2}, "outputs": {"x": 3, "y": 4}}
    try:
        assert host.start(bindings)["state"] == "running"
        private_text = "私有字幕"
        host.send_text("text", private_text, "zh")
        for key, value in (("a", 0.2), ("b", 0.4)):
            host.inputs[key]["stream"].options["callback"](
                np.full((4000, 1), value, np.float32), 4000, None, False
            )
        until(
            lambda: (
                all(item["ring"].count >= 2240 for item in host.outputs.values())
                and host.data_counts["captions"] == 1
            )
        )
        for key, value in (("x", 0.2), ("y", 0.4)):
            item = host.outputs[key]
            target = np.empty((1000, 1), np.float32)
            item["stream"].options["callback"](target, 1000, None, False)
            np.testing.assert_allclose(target[100:], value, atol=0.001)
            assert item["played"] == 1000
        assert private_text not in json.dumps(host.report(), ensure_ascii=False)
        assert host.take_data("captions")[0].value["text"] == private_text
        assert host.take_data("captions") == ()
        streams = [item["stream"] for item in (*host.inputs.values(), *host.outputs.values())]
        assert host.stop()["state"] == "stopped"
        assert all(stream.closed for stream in streams)
        assert isinstance(control.active, SafeGraph)
        assert all(item["ring"].count == 0 for item in host.outputs.values())
        assert host.start()["state"] == "running"  # Reloads stable runtime, no stale speech.
        assert all(item["ring"].count == 0 for item in host.outputs.values())
        assert host.bindings == bindings
    finally:
        host.stop()
        control.close()


def test_stop_releases_audio_worker_waiting_for_a_synchronous_module(tmp_path):
    entered, release = Event(), Event()
    manifest = declaration(deadline_seconds=8)
    armed = Event()

    class SlowModule(Identity):
        def process(self, bundle):
            if armed.is_set():
                entered.set()
                assert release.wait(6)
            return super().process(bundle)

    modules = registry()
    modules.register(registration(manifest, lambda: SlowModule(manifest)))
    doc = graph(
        [("mic", "core.capture"), ("plugin", "test.identity"), ("speaker", "core.device_sink")],
        [("mic.audio", "plugin.audio"), ("plugin.audio", "speaker.audio")],
    )
    control = manager(tmp_path, doc, modules)
    host = EndpointDeviceHost(control, Backend())
    try:
        host.start({"inputs": {"mic": 1}, "outputs": {"speaker": 2}})
        runtime = control.active
        mic = host.inputs["mic"]["stream"]
        speaker = host.outputs["speaker"]["stream"]
        armed.set()
        samples = np.full((160, 1), 0.25, np.float32)
        mic.options["callback"](samples, len(samples), None, False)
        assert entered.wait(2)

        stopped = host.stop()
        assert stopped["state"] == "stopped" and stopped["error"] is None
        assert not host.worker.is_alive() and mic.closed and speaker.closed
        assert stopped["cleanup_pending"] and not runtime.in_flight["plugin"].done()
        assert isinstance(control.active, SafeGraph) and control.active.idle
        playback = np.ones_like(samples)
        speaker.options["callback"](playback, len(playback), None, False)
        assert not playback.any()
        with pytest.raises(ValueError, match="still stopping"):
            host.start()

        armed.clear()
        release.set()
        until(lambda: not host.cleanup_pending)
        assert host.start()["state"] == "running"
        assert host.outputs["speaker"]["ring"].count == 0
    finally:
        release.set()
        host.stop()
        control.close()


def test_stop_wakes_idle_worker_without_another_graph_dispatch(tmp_path, monkeypatch):
    waiting = Event()
    calls = []

    class IdleWake(Event):
        def wait(self, timeout=None):
            waiting.set()
            return super().wait(4)

    doc = graph(
        [("text", "core.text_source"), ("captions", "core.text_sink")],
        [("text.text", "captions.text")],
    )
    control = manager(tmp_path, doc)
    host = EndpointDeviceHost(control, Backend())
    host.wake = IdleWake()
    monkeypatch.setattr(control, "process_endpoints", lambda inputs, **clock: calls.append(inputs))
    try:
        host.start({"inputs": {}, "outputs": {}})
        assert waiting.wait(2)
        assert host.stop()["state"] == "stopped"
        assert not calls
    finally:
        host.stop()
        control.close()


def test_stop_stays_available_during_busy_metrics_and_package_commit(tmp_path):
    from obliviousmic.web.service import WebService
    from tests.web.test_api import client, login, wait

    armed, audio_entered, release_audio = Event(), Event(), Event()
    install_entered, release_install = Event(), Event()
    manifest = declaration(deadline_seconds=8)

    class SlowModule(Identity):
        def process(self, bundle):
            if armed.is_set():
                audio_entered.set()
                assert release_audio.wait(7)
            return super().process(bundle)

    def install(ctx):
        def publish():
            install_entered.set()
            assert release_install.wait(7)

        return ctx.commit(publish)

    service = WebService(tmp_path)
    service.registry.register(registration(manifest, lambda: SlowModule(manifest)))
    doc = graph(
        [("mic", "core.capture"), ("plugin", "test.identity"), ("out", "core.device_sink")],
        [("mic.audio", "plugin.audio"), ("plugin.audio", "out.audio")],
    )
    tx = service.manager.stage(doc, expected_revision=0)
    assert tx.state == "READY"
    service.manager.request_commit(tx.id, idle=True)
    host = service.endpoint_devices = EndpointDeviceHost(service.manager, Backend())
    with client(service) as c, ThreadPoolExecutor(3) as requests:
        login(c)
        started = c.post(
            "/api/v1/endpoint-devices/start", json={"graph_revision": service.manager.revision}
        )
        assert wait(service, started.json())["state"] == "completed"
        assert c.get("/api/v1/metrics").json()["runtime"]["state"] == "running"
        try:
            service.jobs.max_active = 1
            package = service.jobs.submit("package_install", install)
            assert install_entered.wait(1)
            armed.set()
            host.inputs["mic"]["stream"].options["callback"](
                np.zeros((160, 1), dtype=np.float32), 160, None, False
            )
            assert audio_entered.wait(1)
            metrics, identity, health = (
                requests.submit(c.get, "/api/v1/" + path)
                for path in ("metrics", "identity-monitor", "health")
            )
            assert metrics.result(1).json()["runtime"]["state"] == "running"
            assert identity.result(1).json()["state"] == "running"
            assert health.result(1).status_code == 200
            stop = requests.submit(c.post, "/api/v1/endpoint-devices/stop").result(1)
            assert wait(service, stop.json())["result"]["state"] == "stopped"
            assert not host.worker.is_alive()
            assert service.jobs.get(package["job_id"])["state"] == "running"
        finally:
            release_audio.set()
            release_install.set()


def test_restart_after_device_fault_retires_the_stopped_runtime(tmp_path):
    doc = graph(
        [("mic", "core.capture"), ("speaker", "core.device_sink")],
        [("mic.audio", "speaker.audio")],
    )
    control = manager(tmp_path, doc)
    host = EndpointDeviceHost(control, Backend())
    try:
        host.start({"inputs": {"mic": 1}, "outputs": {"speaker": 2}})
        host.inputs["mic"]["stream"].options["finished_callback"]()
        host.worker.join(2)
        assert host.error == "device_disconnected" and not host.worker.is_alive()

        previous = control.active
        assert host.start()["state"] == "running"
        assert control.active is not previous
        samples = np.ones((4000, 1), np.float32)
        host.inputs["mic"]["stream"].options["callback"](samples, len(samples), None, False)
        until(lambda: host.outputs["speaker"]["enqueued"] > 0)
    finally:
        host.stop()
        control.close()


def test_capture_backlog_is_batched_without_waiting_dropping_or_rebasing(tmp_path):
    doc = graph(
        [("mic", "core.capture"), ("out", "core.device_sink")],
        [("mic.audio", "out.audio")],
    )
    control = manager(tmp_path, doc)
    host = EndpointDeviceHost(control, Backend())
    calls = []
    process = control.process_endpoints

    def tracked(inputs, **clock):
        for bundle in inputs.values():
            calls.extend((p.media_start, p.frames) for p in bundle.ports["audio"])
        return process(inputs, **clock)

    control.process_endpoints = tracked
    try:
        host.start({"inputs": {"mic": 1}, "outputs": {"out": 2}})
        with control.lock:
            host.inputs["mic"]["stream"].options["callback"](
                np.full((1600, 1), 0.1, np.float32),
                1600,
                None,
                False,
            )
        until(lambda: sum(frames for _, frames in calls) == 1600)
        assert any(frames > 160 for _, frames in calls)
        position = 0
        for start, frames in calls:
            assert start == Fraction(position, 16000)
            assert 0 < frames <= min(2560, control.compiled.max_input_frames)
            position += frames
        # An isolated block must flow immediately, without waiting to fill a batch.
        host.inputs["mic"]["stream"].options["callback"](
            np.full((160, 1), 0.1, np.float32),
            160,
            None,
            False,
        )
        until(lambda: sum(frames for _, frames in calls) == 1760)
        assert calls[-1] == (Fraction(1600, 16000), 160)
        assert host.state == "running" and not host.error
    finally:
        host.stop()
        control.close()


def test_three_capture_sources_survive_a_worker_pause_and_drain_with_contiguous_pts(tmp_path):
    doc = graph(
        [(key, "core.capture") for key in ("a", "b", "c")]
        + [("merge", "core.merge"), ("out", "core.device_sink")],
        [(f"{key}.audio", f"merge.in{i}") for i, key in enumerate(("a", "b", "c"), 1)]
        + [("merge.audio", "out.audio")],
    )
    control = manager(tmp_path, doc)
    entered, release = Event(), Event()
    process = control.process_endpoints
    calls = {key: [] for key in ("a", "b", "c")}

    def paused(inputs, **clock):
        if inputs and not entered.is_set():
            entered.set()
            assert release.wait(3)
        for key, bundle in inputs.items():
            calls[key].extend((p.media_start, p.frames) for p in bundle.ports["audio"])
        return process(inputs, **clock)

    control.process_endpoints = paused
    host = EndpointDeviceHost(control, Backend())
    samples = np.full((160, 1), 0.1, np.float32)
    try:
        host.start({"inputs": {"a": 1, "b": 2, "c": 3}, "outputs": {"out": 4}})
        callbacks = {key: item["stream"].options["callback"] for key, item in host.inputs.items()}
        for callback in callbacks.values():
            callback(samples, 160, None, False)
        assert entered.wait(1)
        # 1.2 seconds of real input while the worker is paused: the former
        # 64-slot queue failed halfway through; this must retain every sample.
        for _ in range(120):
            for callback in callbacks.values():
                assert callback(samples, 160, None, False)
        assert host.state == "running" and not host.error
        release.set()
        until(lambda: all(item["processed"] == 121 * 160 for item in host.inputs.values()))
        for key, values in calls.items():
            position = 0
            for start, frames in values:
                assert start == Fraction(position, 16000)
                assert 0 < frames <= 2560
                position += frames
            assert position == 121 * 160
            item = host.report()["inputs"][key]
            assert item["peak_queued_blocks"] >= 120
            assert item["capacity_blocks"] == 256
            assert item["callback_count"] == 121
            assert item["callback_min_frames"] == item["callback_max_frames"] == 160
            assert item["queued_frames"] == 0
        assert host.state == "running" and not host.error
    finally:
        release.set()
        host.stop()
        control.close()


@pytest.mark.parametrize("delay", [False, True])
def test_text_only_generated_speech_polls_async_and_plays_a_long_burst_without_latency_trim(
    tmp_path,
    delay,
):
    # The delay branch uses complete 160-frame blocks: a live chunk adapter
    # retains a final partial block until EOS, independently of playback policy.
    burst = 49920 if delay else 50000
    description = declaration("test.voice", async_process=True, maximum_output_frames=50000)
    description["ports"]["inputs"] = [{"id": "text", "kind": "metadata", "schema_version": 1}]
    ready, release = Event(), Event()

    class Voice(Identity):
        def process(self, bundle):
            if not bundle.ports.get("text"):
                return PortBundle()
            packet = bundle.ports["text"][0]
            ready.set()
            assert release.wait(3)
            return PortBundle.audio(
                AudioPacket(
                    np.full((burst, 1), 0.25, np.float32),
                    AudioFormat(16000),
                    Fraction(0),
                    packet.stream_id,
                    packet.epoch_id,
                )
            )

    modules = registry()
    modules.register(registration(description, lambda: Voice(description)))
    doc = graph(
        [
            ("text", "core.text_source"),
            ("tts", "test.voice"),
            *([("delay", "core.delay")] if delay else []),
            ("speaker", "core.device_sink"),
        ],
        [("text.text", "tts.text")]
        + (
            [("tts.audio", "delay.audio"), ("delay.audio", "speaker.audio")]
            if delay
            else [("tts.audio", "speaker.audio")]
        ),
    )
    control = manager(tmp_path, doc, modules)
    host = EndpointDeviceHost(control, Backend())
    try:
        started = monotonic()
        assert host.start({"inputs": {}, "outputs": {"speaker": 1}})["state"] == "running"
        assert monotonic() - started < 0.5 and not host.inputs
        item = host.outputs["speaker"]
        out = np.empty((burst // 10, 1), np.float32)
        item["stream"].options["callback"](out, len(out), None, False)
        assert not np.any(out) and not item["underruns"]
        host.send_text("text", "hello")
        assert ready.wait(1)
        release.set()
        until(lambda: item["ring"].count == burst)  # No microphone callback drives this completion.
        assert item["buffered"]
        assert item["generated"] and item["startup_hold_seconds"] == 0
        for _ in range(10):
            item["stream"].options["callback"](out, len(out), None, False)
            np.testing.assert_array_equal(out, 0.25)
        assert item["played"] == burst and not item["ring"].count
        assert not item["governor"].trimmed_frames
        assert host.state == "running"
        # Stop while a second provider call is still running. Its eventual
        # result must never be played; restart waits for owned adapter disposal.
        ready.clear()
        release.clear()
        host.send_text("text", "second sentence")
        assert ready.wait(1)
        playback = item["stream"].options["callback"]
        assert host.stop()["cleanup_pending"]
        out.fill(1)
        playback(out, len(out), None, False)
        assert not np.any(out)
        release.set()
        until(lambda: not host.cleanup_pending)
    finally:
        release.set()
        host.stop()
        control.close()


def test_duplicate_devices_and_file_roles_are_rejected_before_opening(tmp_path):
    doc = graph(
        [
            ("a", "core.capture"),
            ("b", "core.capture"),
            ("x", "core.device_sink"),
            ("y", "core.device_sink"),
        ],
        [("a.audio", "x.audio"), ("b.audio", "y.audio")],
    )
    control = manager(tmp_path, doc)
    host = EndpointDeviceHost(control, Backend())
    try:
        with pytest.raises(ValueError, match="fan-out or Merge"):
            host.start({"inputs": {"a": 1, "b": 1}, "outputs": {"x": 2, "y": 3}})
        assert host.state == "stopped" and not host.inputs and not host.outputs
        doc["revision"] = 2
        doc["nodes"][-1]["type"] = "core.file_sink"
        tx = control.stage(doc, expected_revision=1)
        control.request_commit(tx.id, idle=True)
        with pytest.raises(ValueError, match="offline"):
            host.start({"inputs": {"a": 1, "b": 2}, "outputs": {"x": 3, "y": 4}})
    finally:
        control.close()


def test_capture_overflow_mutes_all_outputs_and_device_cleanup_is_owned(tmp_path):
    doc = graph([("a", "core.capture"), ("x", "core.device_sink")], [("a.audio", "x.audio")])
    control = manager(tmp_path, doc)
    host = EndpointDeviceHost(control, Backend(), blocks=2)
    try:
        host.start({"inputs": {"a": 1}, "outputs": {"x": 2}})
        capture = host.inputs["a"]["stream"].options["callback"]
        # More than two preallocated slots in a single callback cannot be silently dropped.
        capture(np.ones((1600, 1), np.float32), 1600, None, False)
        assert host.stop_event.is_set() and host.error == "capture_buffer_overflow"
        diagnostics = host.report()["failure_diagnostics"]
        assert diagnostics["endpoint"] == "a"
        assert diagnostics["capacity_blocks"] == diagnostics["queued_blocks"] == 2
        assert diagnostics["queued_frames"] > 0
        target = np.ones((160, 1), np.float32)
        host._playback(host.outputs["x"])(target, 160, None, False)
        assert not np.any(target)
        host.stop()
        assert not host.worker.is_alive()
    finally:
        host.stop()
        control.close()


def test_live_backlog_recovery_is_per_output_and_reports_clock_and_discarded_frames(tmp_path):
    doc = graph(
        [("a", "core.capture"), ("x", "core.device_sink"), ("y", "core.device_sink")],
        [("a.audio", "x.audio"), ("a.audio", "y.audio")],
    )
    control = manager(tmp_path, doc)
    host = EndpointDeviceHost(control, Backend())
    try:
        host.start({"inputs": {"a": 1}, "outputs": {"x": 2, "y": 3}})
        for key, duration, value in (("x", 0.7, 0.5), ("y", 0.14, 0.25)):
            item = host.outputs[key]
            rate = item["format"].sample_rate
            samples = np.full((round(rate * duration), 1), value, np.float32)
            assert item["ring"].push(samples)
            item["enqueued"] += len(samples)
            item["playing"] = True
            if key == "x":
                item["governor"].over_limit_since = -1
            out = np.empty((rate // 100, 1), np.float32)
            item["stream"].options["callback"](out, len(out), None, False)
            assert np.isfinite(out).all()
            if key == "y":
                np.testing.assert_array_equal(out, value)
        assert host.state == "running" and host.error is None and host.worker.is_alive()
        report = host.report()["outputs"]
        assert report["x"]["playback_latency"]["recovery_events"] == 1
        assert report["y"]["playback_latency"]["recovery_events"] == 0
        for item in report.values():
            assert item["clock"]["algorithm"] == "soxr_variable_rate"
            assert item["enqueued_frames"] == (
                item["played_frames"]
                + item["queued_frames"]
                + item["playback_latency"]["trimmed_frames"]
            )
    finally:
        host.stop()
        control.close()


def test_software_capture_backpressure_is_atomic_and_preserves_the_first_failure(tmp_path):
    from obliviousmic.audio_buffers import CaptureQueue, OutputRing, PlaybackGovernor
    from obliviousmic.audio_levels import LevelMeter

    control = manager(
        tmp_path,
        graph([("a", "core.capture"), ("x", "core.device_sink")], [("a.audio", "x.audio")]),
    )
    host = EndpointDeviceHost(control, Backend())
    item = {
        "block": 160,
        "queue": CaptureQueue(2, 160, 1),
        "level": LevelMeter(1),
        "position": 0,
        "status_events": 0,
    }
    receive = host._capture(item, software=True)
    try:
        assert receive(np.ones((320, 1), np.float32), 320, None, False)
        assert not receive(np.ones((160, 1), np.float32), 160, None, False)
        assert item["position"] == 320 and item["queue"].count == 2
        assert not host.error
        item["queue"].take()
        assert receive(np.ones((160, 1), np.float32), 160, None, False)
        assert item["position"] == 480
        item["queue"].take()
        ring = OutputRing(1000, 1)
        host.outputs["test"] = {"ring": ring, "buffered": False, "governor": PlaybackGovernor(1000)}
        ring.push(np.ones((201, 1), np.float32))
        assert not receive(np.ones((160, 1), np.float32), 160, None, False)
        assert item["position"] == 480
        ring.pull_into(np.empty((201, 1), np.float32))
        assert receive(np.ones((160, 1), np.float32), 160, None, False)
        host.outputs.clear()
        host._fail("original_failure")
        host._fail("secondary_cleanup_failure")
        assert host.error == "original_failure"
    finally:
        host.stop()
        control.close()


def test_http_text_session_is_private_and_blocks_graph_rebinding(tmp_path):
    from obliviousmic.web.service import WebService
    from tests.web.test_api import client, login, wait

    service = WebService(tmp_path)
    doc = graph(
        [("text", "core.text_source"), ("captions", "core.text_sink")],
        [("text.text", "captions.text")],
    )
    tx = service.manager.stage(doc, expected_revision=0)
    service.manager.request_commit(tx.id, idle=True)
    service.endpoint_devices = EndpointDeviceHost(service.manager, Backend())
    with client(service) as c:
        login(c)
        job = c.post("/api/v1/endpoint-devices/start", json={"inputs": {}, "outputs": {}})
        assert wait(service, job.json())["result"]["state"] == "running"
        private_text = "private caption 日本語 中文"
        response = c.post("/api/v1/endpoint-devices/text/text", json={"text": private_text})
        assert response.json() == {"accepted": True}
        until(lambda: service.endpoint_devices.data_counts["captions"] == 1)
        metrics = c.get("/api/v1/metrics")
        assert private_text not in metrics.text
        assert metrics.json()["endpoint_devices"]["data_packets"] == {"captions": 1}
        doc["revision"] = 2
        response = c.post(
            "/api/v1/graphs/endpoints/transactions",
            json={
                "graph": doc,
                "expected_revision": 1,
            },
        )
        assert response.status_code == 400 and "stop named" in response.text
        response = c.post("/api/v1/endpoint-devices/read/captions")
        assert response.json()["packets"][0]["value"]["text"] == private_text
        assert c.post("/api/v1/endpoint-devices/read/captions").json() == {"packets": []}
        assert c.post("/api/v1/endpoint-devices/text/captions/end").status_code == 400
        assert c.post("/api/v1/endpoint-devices/text/text/end").json() == {"accepted": True}
        until(lambda: "captions" in service.manager.active.ended_sinks)
        assert c.post("/api/v1/endpoint-devices/text/text/end").json() == {"accepted": True}
        assert (
            c.post("/api/v1/endpoint-devices/text/text", json={"text": "after end"}).status_code
            == 400
        )
        assert c.get("/api/v1/metrics").json()["endpoint_devices"]["closed_text_inputs"] == ["text"]
        job = c.post("/api/v1/endpoint-devices/stop")
        assert wait(service, job.json())["result"]["state"] == "stopped"
        assert private_text not in json.dumps(service.jobs.list(), ensure_ascii=False)


def test_start_uses_newest_saved_routes_and_rejects_stale_bindings_or_graph(tmp_path):
    from obliviousmic.web.service import WebService
    from tests.web.test_api import client, login, wait

    service = WebService(tmp_path)
    doc = graph(
        [("mic", "core.capture"), ("out", "core.device_sink")], [("mic.audio", "out.audio")]
    )
    tx = service.manager.stage(doc, expected_revision=0)
    service.manager.request_commit(tx.id, idle=True)
    revision = service.manager.revision
    old = {"inputs": {"mic": 1}, "outputs": {"out": 2}}
    new = {"inputs": {"mic": 1}, "outputs": {"out": 3}}
    writes = []
    host = service.endpoint_devices = EndpointDeviceHost(
        service.manager, Backend(), bindings=old, persist_bindings=writes.append
    )
    with client(service) as c:
        login(c)
        saved = c.put(
            "/api/v1/endpoint-devices/routes",
            json={"bindings": new, "expected_bindings": old, "graph_revision": revision},
        )
        assert saved.status_code == 200
        stale_graph = c.post(
            "/api/v1/endpoint-devices/start", json={"graph_revision": revision - 1}
        )
        assert stale_graph.status_code == 409
        stale_workspace = c.post(
            "/api/v1/endpoint-devices/start",
            json={"graph_revision": revision, "workspace_profile_id": "previous-workspace"},
        )
        assert stale_workspace.status_code == 409
        stale_binding = c.post("/api/v1/endpoint-devices/start", json=old)
        assert wait(service, stale_binding.json())["error_code"] == "device_bindings_changed"
        assert not host.outputs
        started = c.post("/api/v1/endpoint-devices/start", json={"graph_revision": revision})
        assert wait(service, started.json())["result"]["state"] == "running"
        assert host.outputs["out"]["stream"].options["device"] == 3
        assert host.bindings == new and writes == [new]


def test_negotiation_persists_each_endpoint_format_and_keeps_global_legacy_defaults(tmp_path):
    class Negotiated(Backend):
        def check_input_settings(self, **options):
            desired = {1: 16000, 2: 48000}[options["device"]]
            if options["samplerate"] != desired:
                raise ValueError("unsupported rate")

        def check_output_settings(self, **options):
            desired = {3: 44100, 4: 48000}[options["device"]]
            if options["samplerate"] != desired:
                raise ValueError("unsupported rate")

    doc = graph(
        [
            ("a", "core.capture"),
            ("b", "core.capture"),
            ("x", "core.device_sink"),
            ("y", "core.device_sink"),
        ],
        [("a.audio", "x.audio"), ("b.audio", "y.audio")],
    )
    control = manager(tmp_path, doc)
    host = EndpointDeviceHost(control, Negotiated())
    try:
        host.start({"inputs": {"a": 1, "b": 2}, "outputs": {"x": 3, "y": 4}})
        assert control.revision == 2
        assert control.compiled.sources["b"]["format"]["sample_rate"] == 48000
        assert control.compiled.sinks["x"]["format"]["sample_rate"] == 44100
        assert control.input_format.sample_rate == control.output_format.sample_rate == 16000
        host.stop()
        control.restore()
        assert control.compiled.sources["b"]["format"]["sample_rate"] == 48000
        assert control.compiled.sinks["x"]["format"]["sample_rate"] == 44100
    finally:
        host.stop()
        control.close()


def test_named_native_probe_timeout_does_not_dispose_the_healthy_prepared_graph(
    tmp_path, monkeypatch
):
    import subprocess

    def timeout(*args, **kwargs):
        assert kwargs["timeout"] == 30
        raise subprocess.TimeoutExpired(
            "owned device probe", 30, output=b'{"stage":"opening_input","elapsed_seconds":1}\n'
        )

    monkeypatch.setattr("obliviousmic.endpoint_devices.subprocess.run", timeout)
    doc = graph([("a", "core.capture"), ("x", "core.device_sink")], [("a.audio", "x.audio")])
    control = manager(tmp_path, doc)
    host = EndpointDeviceHost(control, Backend())
    host.native_backend = True
    # This case isolates the disposable-probe timeout, not identity resolution.
    monkeypatch.setattr(host, "_resolve_device", lambda _value, _direction: 1)
    try:
        active = control.active
        with pytest.raises(ValueError, match="device_open_timeout"):
            host.start(
                {"inputs": {"a": "audio:" + "a" * 64}, "outputs": {"x": "audio:" + "b" * 64}}
            )
        assert host.open_diagnostics["stage"] == "opening_input"
        assert host.state == "error" and not host.worker
        assert control.active is active and active.state == "running"
    finally:
        host.stop()
        control.close()

import json

import numpy as np
import pytest

from obliviousmic import app_audio
from obliviousmic.endpoint_devices import EndpointDeviceHost
from obliviousmic.graph.dag import DAGCompiler
from obliviousmic.sdk import AudioFormat, PublicModuleError
from tests.graph.test_endpoints import graph, registry
from tests.web.test_api import client, login
from tests.web.test_devices import Stream
from tests.web.test_endpoint_devices import Backend, manager, until


def process(pid, ppid, name="music.exe"):
    return {"pid": pid, "ppid": ppid, "name": name, "create_time": float(pid)}


def test_application_identity_and_pid_never_fall_back_to_another_process():
    processes = [process(10, 1), process(11, 10), process(99, 1, "obmic.exe")]
    config = app_audio.settings({"application": "MUSIC.EXE"})
    assert app_audio.resolve_target(config, processes=processes, own_pid=99)["pid"] == 10
    config["process_id"] = 11
    assert app_audio.resolve_target(config, processes=processes, own_pid=99)["pid"] == 11
    config["process_id"] = 30
    with pytest.raises(PublicModuleError, match="app_audio_application_missing"):
        app_audio.resolve_target(config, processes=processes, own_pid=99)
    config["process_id"] = 0
    with pytest.raises(PublicModuleError, match="app_audio_application_ambiguous"):
        app_audio.resolve_target(config, processes=processes + [process(20, 1)], own_pid=99)
    with pytest.raises(PublicModuleError, match="app_audio_feedback_target"):
        app_audio.resolve_target(config, processes=processes, own_pid=11)
    config["application"] = "other.exe"
    with pytest.raises(PublicModuleError, match="app_audio_application_missing"):
        app_audio.resolve_target(config, processes=processes, own_pid=99)


@pytest.mark.parametrize(
    "handshake,error",
    [
        ({"ready": True, "target": {"pid": 10, "create_time": 1.0}}, None),
        ({"error": "app_audio_application_missing"}, "app_audio_application_missing"),
        ({"error": "app_audio_feedback_target"}, "app_audio_feedback_target"),
        ({"ready": True, "target": {"pid": True, "create_time": 1}}, "app_audio_open_failed"),
    ],
)
def test_native_target_lookup_is_isolated_and_handshake_is_validated(monkeypatch, handshake, error):
    import io
    import os
    from threading import Event

    monkeypatch.setattr(app_audio, "supported", lambda: True)
    monkeypatch.setattr(app_audio.subprocess, "CREATE_NO_WINDOW", 0, raising=False)

    def forbidden(*_args, **_kwargs):
        raise AssertionError("process enumeration ran in the audio host")

    monkeypatch.setattr(app_audio, "resolve_target", forbidden)
    commands = []

    class Pipe:
        def __init__(self, ended):
            self.ended = ended

        def readline(self, _limit):
            return json.dumps(handshake).encode() + b"\n"

        def read(self, _size):
            assert self.ended.wait(2)
            return b""

        def close(self):
            pass

    class Process:
        def __init__(self, command, **_kwargs):
            commands.append(command)
            self.ended = Event()
            self.stdout, self.stdin = Pipe(self.ended), io.BytesIO()

        def poll(self):
            return 0 if self.ended.is_set() else None

        def terminate(self):
            self.ended.set()

        def wait(self, **_kwargs):
            return 0

    monkeypatch.setattr(app_audio.subprocess, "Popen", Process)
    options = {"callback": lambda *_: None, "finished_callback": lambda: None}
    if error:
        with pytest.raises(PublicModuleError, match=error):
            app_audio.ProcessCapture({"application": "music.exe"}, **options)
    else:
        capture = app_audio.ProcessCapture({"application": "music.exe"}, **options)
        try:
            assert capture.target == {"pid": 10, "create_time": 1.0}
            capture.start()
        finally:
            capture.close()
        assert not capture.reader.is_alive()
    assert commands[0][-3] == "--capture"
    assert json.loads(commands[0][-2])["application"] == "music.exe"
    assert commands[0][-1] == str(os.getpid())


@pytest.mark.parametrize("values", [{"process_id": -1}, {"process_id": True}, {"secret": "x"}])
def test_application_settings_are_bounded_and_strict(values):
    with pytest.raises(PublicModuleError, match="app_audio_settings_invalid"):
        app_audio.settings(values)


def document():
    doc = graph(
        [("music", "core.app_capture"), ("out", "core.device_sink")],
        [("music.audio", "out.audio")],
    )
    doc["nodes"][0]["settings"] = {"application": "music.exe"}
    doc["nodes"][1]["settings"] = {"sample_rate": 16000, "channels": 1}
    return doc


def test_application_source_compiles_without_opening_devices_and_adapts_audio():
    plan = DAGCompiler(registry()).compile(document(), AudioFormat(16000))
    assert plan.sources["music"]["format"]["sample_rate"] == 48000
    assert plan.sources["music"]["format"]["channels"] == 2
    assert plan.sinks["out"]["format"]["sample_rate"] == 16000


class Application(Stream):
    def __init__(self, config, **kwargs):
        super().__init__(**kwargs)
        self.config = config

    def select(self, config):
        self.config = app_audio.settings(config)
        return self.report()

    def report(self):
        return {"settings": self.config, "state": "waiting", "error": None, "target_pid": None}


def test_application_source_uses_separate_capture_and_retains_levels_and_cleanup(tmp_path):
    control = manager(tmp_path, document())
    host = EndpointDeviceHost(control, Backend(), application_factory=Application)
    try:
        assert host.start({"inputs": {}, "outputs": {"out": 2}})["state"] == "running"
        source = host.inputs["music"]
        capture = source["stream"]
        assert capture.config == {"application": "music.exe", "process_id": 0}
        assert "music" not in host.bindings["inputs"]
        capture.options["callback"](np.full((4800, 2), 0.25, np.float32), 4800, None, False)
        until(lambda: source["processed"] == 4800)
        until(lambda: host.outputs["out"]["enqueued"] > 1000)
        assert (
            next(level for level in host.levels() if level["id"] == "music")["name"] == "music.exe"
        )
        capture.options["error_callback"]("app_audio_disconnected")
        until(lambda: host.state == "error")
        assert host.error == "app_audio_disconnected"
        host.stop()
        assert capture.closed
    finally:
        host.stop()
        control.close()


def test_application_source_rejects_microphone_binding_instead_of_substitution(tmp_path):
    control = manager(tmp_path, document())
    host = EndpointDeviceHost(control, Backend(), application_factory=Application)
    try:
        with pytest.raises(ValueError, match="bind every audio device endpoint exactly"):
            host.start({"inputs": {"music": 1}, "outputs": {"out": 2}})
    finally:
        host.stop()
        control.close()


def test_unsupported_platform_never_starts_capture(monkeypatch):
    monkeypatch.setattr(app_audio, "supported", lambda: False)
    assert app_audio.applications() == {"supported": False, "applications": []}
    with pytest.raises(PublicModuleError, match="app_audio_requires_windows"):
        app_audio.ApplicationStream({}, callback=None, finished_callback=None)


def test_authenticated_audio_app_list_and_applied_application_inventory(tmp_path, monkeypatch):
    from obliviousmic.web.service import WebService

    service = WebService(tmp_path)
    tx = service.manager.stage(document(), expected_revision=0)
    assert tx.state == "READY", tx.error
    service.manager.request_commit(tx.id, idle=True)
    service.endpoint_devices = EndpointDeviceHost(service.manager, Backend())
    service.endpoint_devices.list = lambda: []
    result = {"supported": True, "applications": [{"name": "music.exe", "pid": 10}]}
    monkeypatch.setattr(app_audio, "applications", lambda: result)
    with client(service) as c:
        assert c.get("/api/v1/audio-applications").status_code == 401
        login(c)
        assert c.get("/api/v1/audio-applications").json() == result
        inventory = c.get("/api/v1/endpoint-devices").json()
        assert inventory["application_sources"] == {"music": {"application": "music.exe"}}
        assert inventory["endpoint_types"]["music"] == "core.app_capture"
        assert "music.exe" not in json.dumps(service.jobs.list())


class Captures:
    """Fake disposable capture with real target matching and explicit PCM delivery."""

    def __init__(self):
        self.processes, self.sessions = [], []
        self.block = None

    def __call__(self, config, **options):
        if self.block is not None:
            self.block.set()
            options["cancel"].wait(2)
            raise PublicModuleError("app_audio_open_timeout")
        target = app_audio.resolve_target(config, processes=list(self.processes), own_pid=99)
        session = Application(config, **options)
        session.target = target
        self.sessions.append(session)
        return session


@pytest.mark.parametrize(
    "config",
    [
        {},
        {"application": "not an executable"},
        {"application": "missing.exe"},
        {"application": "music.exe", "process_id": 404},
    ],
)
def test_unavailable_targets_start_silent_without_ending_the_graph(monkeypatch, config):
    monkeypatch.setattr(app_audio, "supported", lambda: True)
    captures, chunks, failures = Captures(), [], []
    stream = app_audio.ApplicationStream(
        config,
        callback=lambda samples, *_: chunks.append(samples.copy()),
        finished_callback=lambda: failures.append("finished"),
        error_callback=failures.append,
        capture_factory=captures,
        retry_seconds=0.02,
    )
    try:
        stream.start()
        until(lambda: len(chunks) >= 5 and stream.report()["error"])
        assert all(chunk.shape == (480, 2) and not chunk.any() for chunk in chunks)
        assert stream.report()["state"] == "waiting"
        assert not failures and not captures.sessions
    finally:
        stream.close()
    assert not stream.renderer.is_alive() and not stream.supervisor.is_alive()


def test_reconnect_switch_and_late_old_audio_keep_the_same_source_clock(monkeypatch):
    monkeypatch.setattr(app_audio, "supported", lambda: True)
    captures, chunks, failures = Captures(), [], []
    stream = app_audio.ApplicationStream(
        {"application": "music.exe"},
        callback=lambda samples, *_: chunks.append(samples.copy()),
        finished_callback=lambda: failures.append("finished"),
        error_callback=failures.append,
        capture_factory=captures,
        retry_seconds=0.02,
    )

    def emit(session, value):
        session.options["callback"](np.full((480, 2), value, np.float32), 480, None, False)

    try:
        stream.start()
        until(lambda: len(chunks) >= 3)
        captures.processes = [process(10, 1)]
        until(lambda: stream.report()["target_pid"] == 10)
        old = captures.sessions[-1]
        emit(old, 0.25)
        until(lambda: any(np.any(chunk == 0.25) for chunk in list(chunks)))
        captures.processes = []
        old.options["error_callback"]("app_audio_disconnected")
        until(lambda: stream.report()["state"] == "waiting" and old.closed)
        before = len(chunks)
        until(lambda: len(chunks) >= before + 3)
        assert not chunks[-1].any()
        captures.processes = [process(11, 1)]
        until(lambda: stream.report()["target_pid"] == 11)
        second = captures.sessions[-1]
        captures.processes += [process(20, 1, "video.exe")]
        for _ in range(10):
            emit(second, 0.5)
        stream.select({"application": "video.exe"})
        boundary = len(chunks)
        emit(second, 0.75)  # A callback already in flight must not leak into the new target.
        until(lambda: stream.report()["target_pid"] == 20)
        emit(captures.sessions[-1], 0.125)
        until(lambda: any(np.any(chunk == 0.125) for chunk in list(chunks)[boundary:]))
        assert all(
            not np.any(chunk == 0.5) and not np.any(chunk == 0.75)
            for chunk in list(chunks)[boundary:]
        )
        assert second.closed and not failures
        stream.select({})
        boundary = len(chunks)
        until(lambda: len(chunks) > boundary + 3)
        assert all(not chunk.any() for chunk in list(chunks)[boundary:])
    finally:
        stream.close()
    assert all(session.closed for session in captures.sessions)


def test_pending_native_open_does_not_block_start_switch_or_stop(monkeypatch):
    from threading import Event
    from time import monotonic

    monkeypatch.setattr(app_audio, "supported", lambda: True)
    captures, chunks = Captures(), []
    captures.block = Event()
    stream = app_audio.ApplicationStream(
        {"application": "music.exe"},
        callback=lambda samples, *_: chunks.append(samples.copy()),
        finished_callback=lambda: None,
        capture_factory=captures,
        retry_seconds=0.02,
    )
    start = monotonic()
    stream.start()
    try:
        assert monotonic() - start < 0.5
        assert captures.block.wait(1)
        until(lambda: len(chunks) >= 4)
        stream.select({})
        until(lambda: stream.report()["settings"]["application"] == "")
    finally:
        stream.close()
    assert not stream.supervisor.is_alive()


def test_application_clock_recovers_pause_and_retries_without_advancing(monkeypatch):
    from time import sleep

    monkeypatch.setattr(app_audio, "supported", lambda: True)
    frames, refused, failures = [], [], []

    def receive(samples, *_):
        if len(refused) < 12:
            refused.append(True)
            return False
        frames.append(len(samples))
        if len(frames) == 1:
            sleep(0.65)
        return True

    stream = app_audio.ApplicationStream(
        {},
        callback=receive,
        finished_callback=lambda: None,
        error_callback=failures.append,
        capture_factory=Captures(),
    )
    try:
        stream.start()
        until(lambda: len(frames) >= 80)
        assert stream.clock.position == len(frames) * 480
        assert stream.report()["clock"]["backpressure_events"] == 12
        assert stream.report()["clock"]["max_schedule_delay_ms"] > 500
        assert not failures and stream.renderer.is_alive()
    finally:
        stream.close()


def test_waiting_application_does_not_stall_a_parallel_microphone(tmp_path, monkeypatch):
    from time import sleep

    monkeypatch.setattr(app_audio, "supported", lambda: True)
    captures = Captures()
    doc = graph(
        [
            ("music", "core.app_capture"),
            ("mic", "core.capture"),
            ("merge", "core.merge"),
            ("out", "core.device_sink"),
        ],
        [("music.audio", "merge.in1"), ("mic.audio", "merge.in2"), ("merge.audio", "out.audio")],
    )
    control = manager(tmp_path, doc)
    host = EndpointDeviceHost(
        control,
        Backend(),
        application_factory=lambda config, **options: app_audio.ApplicationStream(
            config, **options, capture_factory=captures, retry_seconds=0.02
        ),
    )
    try:
        host.start({"inputs": {"mic": 1}, "outputs": {"out": 2}})
        mic = host.inputs["mic"]["stream"]
        for _ in range(30):
            mic.options["callback"](np.full((160, 1), 0.2, np.float32), 160, None, False)
            sleep(0.01)
        until(lambda: host.outputs["out"]["enqueued"] >= 1600)
        output = np.zeros((1600, 1), np.float32)
        host.outputs["out"]["stream"].options["callback"](output, 1600, None, False)
        assert np.max(output) > 0.09
        assert host.report()["applications"]["music"]["state"] == "waiting"
        assert host.state == "running" and not host.error
    finally:
        host.stop()
        control.close()


def test_authenticated_live_switch_does_not_apply_graph_or_create_jobs(tmp_path):
    from obliviousmic.web.service import WebService

    service = WebService(tmp_path)
    tx = service.manager.stage(document(), expected_revision=0)
    service.manager.request_commit(tx.id, idle=True)
    host = service.endpoint_devices = EndpointDeviceHost(
        service.manager, Backend(), application_factory=Application
    )
    host.list = lambda: []
    with client(service) as c:
        payload = {"graph_id": document()["graph_id"], "settings": {"application": "video.exe"}}
        url = "/api/v1/endpoint-devices/applications/music"
        assert c.post(url, json=payload).status_code == 401
        login(c)
        assert c.post(url, json=payload).status_code == 400
        host.start({"inputs": {}, "outputs": {"out": 2}})
        revision = service.manager.revision
        assert c.post(url, json=payload).json()["settings"]["application"] == "video.exe"
        assert host.report()["applications"]["music"]["settings"]["application"] == "video.exe"
        assert c.post(url, json={**payload, "graph_id": "stale"}).status_code == 400
        assert c.post(url, json={**payload, "settings": {"process_id": -1}}).status_code == 400
        assert c.post(url.replace("music", "out"), json=payload).status_code == 400
        assert service.manager.revision == revision and service.jobs.list() == []
        assert (
            service.manager.compiled.definition["nodes"][0]["settings"]["application"]
            == "music.exe"
        )
        assert (
            c.get("/api/v1/endpoint-devices").json()["host"]["applications"]["music"]["settings"][
                "application"
            ]
            == "video.exe"
        )

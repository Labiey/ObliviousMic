import hashlib
import json
import uuid
from collections import deque
from time import sleep
from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

from obliviousmic.endpoint_devices import EndpointDeviceHost
from obliviousmic.sdk import PublicModuleError
from obliviousmic.soundboard import (
    SoundboardLibrary,
    SoundboardStream,
    inspect_audio,
    validate_entries,
)
from obliviousmic.soundboard_hotkeys import STOP_PLAYBACK, ShortcutBank
from tests.graph.test_endpoints import graph
from tests.web.test_api import client, login
from tests.web.test_endpoint_devices import Backend, manager, until


def entry(path="", name="clip", hotkey="Ctrl+1"):
    return {"id": str(uuid.uuid4()), "name": name, "hotkey": hotkey, "path": str(path)}


def audio(tmp_path, name="a.wav", value=0.25, seconds=1, rate=24000):
    path = tmp_path / name
    sf.write(path, np.full((int(rate * seconds), 1), value, np.float32), rate, subtype="PCM_16")
    return path


class Listener:
    def __init__(self, bindings, trigger, *, stop_playback, is_playing):
        self.state = ShortcutBank(bindings, is_playing=is_playing)
        self.trigger = lambda identifier: (
            stop_playback() if identifier == STOP_PLAYBACK else trigger(identifier)
        )
        self.closed, self.error = False, None

    def press(self, digit):
        if self.closed:
            return
        self.state.event(0xA2, True)
        _, fire = self.state.event(ord(digit), True)
        if fire:
            self.trigger(self.state.current)
        self.state.event(ord(digit), False)
        self.state.event(0xA2, False)

    def close(self):
        self.closed = True

    def escape(self):
        consumed, fire = self.state.event(0x1B, True)
        if fire:
            self.trigger(self.state.current)
        self.state.event(0x1B, False)
        return consumed


def test_library_renaming_and_deletion_preserve_original_audio_and_check_revisions(tmp_path):
    path = audio(tmp_path)
    library = SoundboardLibrary(tmp_path)
    first = entry(path)
    saved = library.save([first], 0)
    assert SoundboardLibrary(tmp_path).load() == saved
    assert library.path.parent.name == "core.soundboard"
    with pytest.raises(PublicModuleError, match="soundboard_library_changed"):
        library.save([], 0)
    library.save([{**first, "name": "renamed"}], 1)
    library.save([], 2)
    assert path.is_file()


def test_overlap_setting_is_persistent_and_required_in_saved_libraries(tmp_path):
    library = SoundboardLibrary(tmp_path)
    assert library.load()["overlap"] is False
    saved = library.save([entry()], 0, overlap=True)
    assert SoundboardLibrary(tmp_path).load() == saved
    for invalid in (1, "false", None, []):
        with pytest.raises(PublicModuleError, match="soundboard_entries_invalid"):
            library.save([], 1, overlap=invalid)
    library.path.write_text(json.dumps({"revision": 2, "entries": saved["entries"]}), "utf-8")
    with pytest.raises(PublicModuleError, match="soundboard_entries_invalid"):
        library.load()


def test_fade_setting_is_saved_and_rejects_invalid_values_without_changing_library(tmp_path):
    library = SoundboardLibrary(tmp_path)
    assert library.load()["fade_ms"] == 0
    saved = library.save([entry()], 0, overlap=True, fade_ms=200)
    assert SoundboardLibrary(tmp_path).load() == saved
    for invalid in (-1, 10001, 0.5, True, "200", None, float("nan")):
        with pytest.raises(PublicModuleError, match="soundboard_entries_invalid"):
            library.save([], 1, fade_ms=invalid)
        with pytest.raises(PublicModuleError, match="soundboard_entries_invalid"):
            SoundboardStream(
                [], callback=lambda *_: None, finished_callback=lambda: None, fade_ms=invalid
            )
        assert library.load() == saved


@pytest.mark.parametrize("fade_ms", [0, 1, 200, 10000])
@pytest.mark.parametrize("frames", [125, 48000 + 123])
def test_fade_is_linear_at_actual_audio_boundaries_and_short_clip_regions_do_not_amplify(
    tmp_path, fade_ms, frames
):
    path = tmp_path / "stereo.wav"
    original = np.tile(np.array([0.25, -0.5], np.float32), (frames, 1))
    sf.write(path, original, 48000, subtype="FLOAT")
    clip = entry(path, hotkey="")
    source = SoundboardStream(
        [clip], callback=lambda *_: None, finished_callback=lambda: None, fade_ms=fade_ms
    )
    output = np.concatenate(list(source._blocks(clip)))
    expected = original.copy()
    if fade_ms:
        duration = fade_ms * 48
        indices = np.arange(frames)
        gain = np.minimum(1, np.minimum(indices, frames - 1 - indices) / (duration - 1))
        expected *= gain.astype(np.float32)[:, None]
        assert not output[0].any() and not output[frames - 1].any()
    np.testing.assert_allclose(output[:frames], expected, rtol=1e-6, atol=1e-7)
    assert len(output) == ((frames + 479) // 480) * 480
    assert not output[frames:].any()
    np.testing.assert_array_equal(sf.read(path, dtype="float32")[0], original)


@pytest.mark.parametrize("container", ["WAV", "MP3"])
def test_fade_uses_resampled_decoded_length_instead_of_metadata(tmp_path, container):
    path = tmp_path / ("resampled." + container.lower())
    sf.write(path, np.linspace(-0.6, 0.6, 17321, dtype=np.float32), 44100, format=container)
    clip = entry(path, hotkey="")
    source = SoundboardStream(
        [clip], callback=lambda *_: None, finished_callback=lambda: None, fade_ms=200
    )
    decoded = np.concatenate(list(source._decoded_blocks(clip)))
    output = np.concatenate(list(source._blocks(clip)))
    indices = np.arange(len(decoded))
    gain = np.minimum(1, np.minimum(indices, len(decoded) - 1 - indices) / 9599)
    np.testing.assert_allclose(
        output[: len(decoded)], decoded * gain.astype(np.float32)[:, None], rtol=1e-6, atol=1e-7
    )
    assert not output[len(decoded) :].any()


def test_fade_prefetch_is_bounded_and_cancellation_closes_the_decoder():
    source = SoundboardStream(
        [], callback=lambda *_: None, finished_callback=lambda: None, fade_ms=200
    )
    reads, closed = [], []

    def decode(_entry):
        try:
            for i in range(10000):
                reads.append(i)
                yield np.ones((480, 2), np.float32)
        finally:
            closed.append(True)

    source._decoded_blocks = decode
    blocks = source._blocks({})
    first = next(blocks)
    assert first[0, 0] == 0 and first[-1, 0] > 0
    assert len(reads) == 21  # 200 ms tail plus the first 10 ms block, not the entire file.
    blocks.close()
    assert closed == [True]


@pytest.mark.parametrize("change", ["name", "shortcut", "id"])
def test_library_rejects_ambiguous_entries_and_normalizes_shortcuts(change):
    a, b = entry(name="a"), entry(name="b", hotkey="Ctrl+2")
    if change == "name":
        b["name"] = " A "
    elif change == "shortcut":
        b["hotkey"] = "control+1"
    else:
        b["id"] = a["id"]
    with pytest.raises(PublicModuleError, match="soundboard_duplicate_entry"):
        validate_entries([a, b])


def test_bank_consumes_matching_keys_once_and_keeps_other_keys_and_injected_events():
    state = ShortcutBank({"a": "Ctrl+1", "b": "F8"})
    assert state.event(0xA2, True) == (False, False)
    assert state.event(49, True, injected=True) == (False, False)
    assert state.event(49, True) == (True, True)
    assert state.current == "a"
    assert state.event(49, True) == (True, False)
    assert state.event(49, False) == (True, False)
    state.event(0xA2, False)
    assert state.event(119, True) == (True, True)
    assert state.current == "b"
    assert state.event(65, True) == (False, False)


def test_escape_is_consumed_only_during_playback_and_not_injected_or_modified():
    playing = False
    state = ShortcutBank({"a": "Ctrl+1"}, is_playing=lambda: playing)
    assert state.event(27, True) == (False, False)
    state.event(27, False)
    playing = True
    assert state.event(27, True, injected=True) == (False, False)
    state.event(0xA2, True)
    assert state.event(27, True) == (False, False)
    state.event(27, False)
    state.event(0xA2, False)
    assert state.event(27, True) == (True, True)
    assert state.current == STOP_PLAYBACK
    playing = False
    assert state.event(27, True) == (True, False)
    assert state.event(27, False) == (True, False)
    assert state.event(27, True) == (False, False)


@pytest.mark.parametrize("fade_ms", [0, 50])
def test_overlapping_voices_keep_old_clip_then_escape_stops_all_and_allows_replay(
    tmp_path, fade_ms
):
    a = entry(audio(tmp_path, value=0.2, seconds=2, rate=48000))
    b = entry(audio(tmp_path, "b.wav", value=0.3, seconds=0.18, rate=48000), "b", "Ctrl+2")
    chunks = deque(maxlen=256)
    source = SoundboardStream(
        [a, b],
        callback=lambda data, *_: chunks.append(data.copy()),
        finished_callback=lambda: None,
        listener_factory=Listener,
        overlap=True,
        fade_ms=fade_ms,
    )
    try:
        source.start()
        assert not source.listener.escape()
        source.listener.press("1")
        until(lambda: chunks and 0.19 < chunks[-1].mean() < 0.21)
        source.listener.press("2")
        until(lambda: 0.49 < chunks[-1].mean() < 0.51)
        until(lambda: source.report()["active_voices"] == 1 and chunks[-1].mean() < 0.21)
        # Repeating the same key creates an independent second instance.
        source.listener.press("1")
        until(lambda: 0.39 < chunks[-1].mean() < 0.41)
        assert source.listener.escape()
        until(lambda: not chunks[-1].any())
        assert source.report()["active_voices"] == 0
        count = len(chunks)
        until(lambda: len(chunks) > count + 5)
        assert all(not c.any() for c in list(chunks)[-5:])
        assert source.state == "idle" and not source.listener.escape()
        source.listener.press("2")
        until(lambda: chunks[-1].mean() > 0.29)
        assert source.error is None
    finally:
        source.close()
    assert not source.decoder.is_alive() and not source.renderer.is_alive()


def test_overlap_bound_and_mixed_peak_are_safe_and_one_bad_file_does_not_stop_others(tmp_path):
    clip = entry(audio(tmp_path, value=0.8, seconds=2, rate=48000), hotkey="")
    broken = entry(tmp_path / "missing.wav", "missing", "")
    chunks = deque(maxlen=256)
    source = SoundboardStream(
        [clip, broken],
        overlap=True,
        callback=lambda data, *_: chunks.append(data.copy()),
        finished_callback=lambda: None,
    )
    try:
        source.start()
        for _ in range(8):
            assert source.trigger(clip["id"])
        assert not source.trigger(clip["id"])
        until(lambda: chunks and chunks[-1].max() == 1)
        assert source.report()["active_voices"] == 8
        assert source.report()["queued_blocks"] <= 8 * 32
        assert all(np.isfinite(c).all() and np.max(np.abs(c)) <= 1 for c in chunks)
        source.stop_playback()
        source.trigger(clip["id"])
        source.trigger(broken["id"])
        until(lambda: source.error == "soundboard_audio_unavailable")
        until(lambda: 0.79 < chunks[-1].mean() < 0.81)
        assert source.renderer.is_alive() and source.state == "playing"
    finally:
        source.close()


def test_escape_discards_backpressured_block_and_keeps_silent_clock_running(tmp_path):
    clip = entry(audio(tmp_path, rate=48000))
    refused, accepted = [], []

    def receive(data, *_):
        if data.any():
            refused.append(data.copy())
            return False
        accepted.append(data.copy())

    source = SoundboardStream(
        [clip],
        callback=receive,
        finished_callback=lambda: None,
        listener_factory=Listener,
    )
    try:
        source.start()
        source.listener.press("1")
        until(lambda: len(refused) >= 3)
        assert source.listener.escape()
        until(lambda: source.state == "idle" and len(accepted) >= 5)
        count = len(refused)
        silent = len(accepted)
        until(lambda: len(accepted) > silent + 5)
        assert len(refused) == count
        assert source.renderer.is_alive() and not source.voices
    finally:
        source.close()


def test_paced_playback_resamples_restarts_replaces_and_returns_to_idle_silence(tmp_path):
    a = entry(audio(tmp_path, seconds=2), "positive")
    b = entry(audio(tmp_path, "b.flac", -0.4, seconds=0.15), "negative", "Ctrl+2")
    chunks = deque(maxlen=256)
    source = SoundboardStream(
        [a, b],
        callback=lambda data, *_: chunks.append(data.copy()),
        finished_callback=lambda: None,
        listener_factory=Listener,
    )
    try:
        source.start()
        until(lambda: len(chunks) >= 3)
        assert not np.concatenate(chunks).any()
        source.listener.press("1")
        until(lambda: chunks[-1].mean() > 0.2)
        generation = source.generation
        source.listener.press("1")
        assert source.generation == generation + 1
        source.listener.press("2")
        until(lambda: chunks[-1].mean() < -0.3)
        assert source.report()["current_entry"] == b["id"]
        until(lambda: source.report()["state"] == "idle" and not chunks[-1].any())
        assert source.report()["error"] is None
        assert source.report()["queued_blocks"] <= 32
        assert str(tmp_path) not in json.dumps(source.report())
        listener = source.listener
    finally:
        source.close()
    assert listener.closed
    assert not source.renderer.is_alive() and not source.decoder.is_alive()


def test_missing_audio_does_not_block_other_clips_or_stop_the_silent_clock(tmp_path):
    broken = entry(tmp_path / "missing.mp3")
    good = entry(audio(tmp_path), "good", "Ctrl+2")
    frames = []
    source = SoundboardStream(
        [broken, good],
        callback=lambda data, *_: frames.append(float(data.mean())),
        finished_callback=lambda: None,
        listener_factory=Listener,
    )
    try:
        source.start()
        source.listener.press("1")
        until(lambda: source.report()["error"] == "soundboard_audio_unavailable")
        count = len(frames)
        until(lambda: len(frames) > count + 2)
        source.listener.press("2")
        until(lambda: frames[-1] > 0.2)
        assert source.report()["error"] is None
    finally:
        source.close()


def test_scheduler_pause_over_half_second_recovers_without_stopping_or_rebasing():
    frames, failures = [], []

    def receive(samples, *_):
        frames.append(len(samples))
        if len(frames) == 1:
            sleep(0.65)

    source = SoundboardStream(
        [], callback=receive, finished_callback=lambda: None, error_callback=failures.append
    )
    try:
        source.start()
        until(lambda: len(frames) >= 75)
        clock = source.report()["clock"]
        assert clock["schedule_delays"] >= 1 and clock["max_schedule_delay_ms"] > 500
        assert source.clock.position >= 74 * 480
        assert not failures and source.renderer.is_alive()
    finally:
        source.close()


def test_consumer_backpressure_retries_the_same_clip_block(tmp_path):
    clip = entry(audio(tmp_path, seconds=0.12), hotkey="")
    accepted, refused = [], []

    def receive(samples, *_):
        if samples.max() > 0.1 and len(refused) < 12:
            refused.append(samples.copy())
            return False
        accepted.append(samples.copy())
        return True

    source = SoundboardStream([clip], callback=receive, finished_callback=lambda: None)
    try:
        source.start()
        source.trigger(clip["id"])
        until(lambda: source.played == 12 * 480 and source.state == "idle")
        assert len(refused) == 12
        assert sum(chunk.max() > 0.1 for chunk in list(accepted)) == 12
        assert source.report()["clock"]["backpressure_events"] == 12
    finally:
        source.close()


@pytest.mark.parametrize("hook_failed", [False, True])
def test_real_failures_distinguish_hooks_from_callbacks_without_exposing_messages(hook_failed):
    failures = []

    def receive(*_):
        if not hook_failed:
            raise ValueError("private path or provider response")

    source = SoundboardStream(
        [entry()] if hook_failed else [],
        callback=receive,
        finished_callback=lambda: None,
        error_callback=failures.append,
        listener_factory=Listener,
    )
    try:
        source.start()
        if hook_failed:
            source.listener.error = "soundboard_hotkey_unavailable"
        until(lambda: bool(failures))
        expected = "soundboard_hotkey_unavailable" if hook_failed else "soundboard_callback_failed"
        assert failures == [expected]
        assert "private" not in json.dumps(source.report())
        assert source.report()["failure_type"] in {"ValueError", "PublicModuleError"}
    finally:
        source.close()


def test_source_failure_diagnostics_survive_device_cleanup(tmp_path):
    def source(*args, **options):
        def broken(*_):
            raise RuntimeError("private audio path")

        return SoundboardStream(*args, **{**options, "callback": broken})

    control = manager(tmp_path, sound_graph())
    host = EndpointDeviceHost(control, Backend(), soundboard_factory=source)
    try:
        try:
            host.start({"inputs": {}, "outputs": {"out": 2}})
        except ValueError:
            pass  # The source may fail before start() returns.
        until(lambda: bool(host.error))
        host.stop()
        diagnostics = host.report()["source_diagnostics"]["clips"]
        assert diagnostics["error"] == "soundboard_callback_failed"
        assert diagnostics["failure_type"] == "RuntimeError"
        assert "private" not in json.dumps(host.report())
    finally:
        host.stop()
        control.close()


def test_three_sources_and_two_outputs_survive_a_delayed_soundboard_wakeup(tmp_path, monkeypatch):
    from threading import Event, Thread
    from time import monotonic

    from obliviousmic import app_audio
    from obliviousmic.sdk import AudioFormat
    from obliviousmic.transactions import TransactionManager
    from tests.graph.test_endpoints import registry

    monkeypatch.setattr(app_audio, "supported", lambda: True)
    delayed, resumed = Event(), Event()

    class Device:
        def __init__(self, **options):
            self.options, self.closed = options, Event()
            self.worker = None

        def start(self):
            def run():
                deadline = monotonic()
                frames = self.options["samplerate"] // 100
                samples = np.full((frames, self.options["channels"]), 0.01, np.float32)
                while not self.closed.is_set():
                    deadline += 0.01
                    if self.closed.wait(max(0, deadline - monotonic())):
                        return
                    self.options["callback"](samples, frames, None, False)

            self.worker = Thread(target=run, daemon=True)
            self.worker.start()

        def stop(self):
            self.close()

        def close(self):
            self.closed.set()
            if self.worker:
                self.worker.join(1)

    class Devices(Backend):
        InputStream = OutputStream = Device

    def soundboard(entries, **options):
        callback = options["callback"]

        def deliver(*args):
            if delayed.is_set():
                delayed.clear()
                sleep(0.55)
                resumed.set()
            return callback(*args)

        return SoundboardStream(entries, **{**options, "callback": deliver})

    doc = graph(
        [
            ("mic", "core.capture"),
            ("music", "core.app_capture"),
            ("clips", "core.soundboard"),
            ("merge", "core.merge"),
            ("out", "core.device_sink"),
            ("monitor", "core.device_sink"),
        ],
        [
            ("music.audio", "merge.in1"),
            ("clips.audio", "merge.in2"),
            ("mic.audio", "merge.in3"),
            ("merge.audio", "out.audio"),
            ("clips.audio", "monitor.audio"),
        ],
    )
    control = TransactionManager(registry(), root=tmp_path, input_format=AudioFormat(48000))
    tx = control.stage(
        doc,
        expected_revision=0,
        output_formats={"out": AudioFormat(48000, 2), "monitor": AudioFormat(192000, 2)},
    )
    assert tx.state == "READY", tx.error
    control.request_commit(tx.id, idle=True)
    host = EndpointDeviceHost(control, Devices(), blocks=4, soundboard_factory=soundboard)
    try:
        host.start({"inputs": {"mic": 1}, "outputs": {"out": 2, "monitor": 3}})
        until(lambda: host.outputs["out"]["played"] > 1000)
        delayed.set()
        assert resumed.wait(2)
        before = host.outputs["out"]["played"]
        until(lambda: host.outputs["out"]["played"] > before + 24000 or host.error)
        assert host.state == "running" and not host.error
        assert host.outputs["out"]["format"].sample_rate == 48000
        assert host.outputs["monitor"]["format"].sample_rate == 192000
        assert host.report()["soundboards"]["clips"]["clock"]["schedule_delays"] >= 1
        assert host.report()["soundboards"]["clips"]["clock"]["backpressure_events"] > 0
    finally:
        host.stop()
        control.close()


def sound_graph():
    return graph(
        [("clips", "core.soundboard"), ("out", "core.device_sink")], [("clips.audio", "out.audio")]
    )


def test_graph_session_receives_hotkey_audio_and_does_not_bind_a_microphone(tmp_path):
    clip = entry(audio(tmp_path))
    SoundboardLibrary(tmp_path).save([clip], 0)
    control = manager(tmp_path, sound_graph())
    host = EndpointDeviceHost(
        control,
        Backend(),
        soundboard_factory=lambda *a, **kw: SoundboardStream(*a, **kw, listener_factory=Listener),
    )
    try:
        host.start({"inputs": {}, "outputs": {"out": 2}})
        stream = host.inputs["clips"]["stream"]
        assert host.inputs["clips"]["format"].sample_rate == 48000
        stream.listener.press("1")
        until(lambda: stream.played >= 2400)
        until(lambda: host.outputs["out"]["enqueued"] >= 2400)
        out = np.zeros((480, 2), np.float32)
        found = False
        for _ in range(20):
            host.outputs["out"]["stream"].options["callback"](out, 480, None, False)
            found |= float(out.max()) > 0.15
            if found:
                break
            sleep(0.005)
        assert found
        assert host.report()["soundboards"]["clips"]["played_frames"] > 0
        assert host.bindings["inputs"] == {}
    finally:
        host.stop()
        control.close()


@pytest.mark.parametrize("subtype", ["FLOAT", "PCM_16"])
@pytest.mark.parametrize("overlap", [False, True])
def test_full_scale_clips_and_resampling_overshoot_survive_loudness_and_two_outputs(
    tmp_path, subtype, overlap
):
    import soxr

    from obliviousmic.__main__ import builtin_registry

    rate = 44100
    # FLOAT files can contain above-full-scale samples; PCM files can acquire
    # overshoot only after resampling. Both must be bounded at the source.
    amplitude = 1.2 if subtype == "FLOAT" else 0.999
    wave = amplitude * np.sign(np.sin(2 * np.pi * 1000 * np.arange(rate // 4) / rate))
    path = tmp_path / "overshoot.wav"
    sf.write(path, wave.astype(np.float32), rate, subtype=subtype)
    original = hashlib.sha256(path.read_bytes()).hexdigest()
    decoded, _ = sf.read(path, dtype="float32")
    assert np.max(np.abs(soxr.resample(decoded, rate, 48000))) > 1
    clip = entry(path)
    SoundboardLibrary(tmp_path).save([clip], 0, overlap=overlap)
    doc = graph(
        [
            ("clips", "core.soundboard"),
            ("loudness", "org.obliviousmic.loudness"),
            ("out", "core.device_sink"),
            ("monitor", "core.device_sink"),
        ],
        [
            ("clips.audio", "loudness.audio"),
            ("loudness.audio", "out.audio"),
            ("loudness.audio", "monitor.audio"),
        ],
    )
    control = manager(tmp_path, doc, builtin_registry())
    host = EndpointDeviceHost(
        control,
        Backend(),
        soundboard_factory=lambda *a, **kw: SoundboardStream(*a, **kw, listener_factory=Listener),
    )
    try:
        host.start({"inputs": {}, "outputs": {"out": 2, "monitor": 3}})
        source = host.inputs["clips"]["stream"]
        assert source.overlap is overlap
        peaks = {key: 0.0 for key in host.outputs}
        for _ in range(2):
            played = source.played
            source.listener.press("1")
            if overlap:
                source.listener.press("1")

            def progress(played=played):
                # Fake hardware must consume playback, otherwise software input
                # correctly pauses at the output high-water mark.
                for key, output in host.outputs.items():
                    out = np.zeros((160, output["format"].channels), np.float32)
                    output["stream"].options["callback"](out, len(out), None, False)
                    assert np.isfinite(out).all()
                    peaks[key] = max(peaks[key], float(np.max(np.abs(out))))
                return (source.played >= played + 12000 and source.state == "idle") or host.error

            until(progress)
            assert host.state == "running" and not host.error
            assert not source.error
        assert all(peak > 0 for peak in peaks.values())
        assert hashlib.sha256(path.read_bytes()).hexdigest() == original
        assert host.stop()["state"] == "stopped"
    finally:
        host.stop()
        control.close()


@pytest.mark.parametrize("target", ["core.text_source", "core.text_sink"])
def test_soundboard_conflicts_with_overlay_are_rejected_before_devices_open(tmp_path, target):
    SoundboardLibrary(tmp_path).save([entry(hotkey="Ctrl+Alt+T")], 0)
    doc = sound_graph()
    doc["nodes"] += [
        {"id": "text", "type": "core.text_source", "settings": {"overlay_enabled": True}},
        {"id": "caption", "type": "core.text_sink"},
    ]
    doc["edges"].append({"from": "text.text", "to": "caption.text"})
    if target == "core.text_sink":
        doc["nodes"][-2]["settings"] = {"overlay_hotkey": ""}
        doc["nodes"][-1]["settings"] = {"overlay_enabled": True, "overlay_hotkey": "Ctrl+Alt+T"}
    control = manager(tmp_path, doc)
    host = EndpointDeviceHost(control, Backend())
    try:
        with pytest.raises(PublicModuleError, match="soundboard_shortcut_conflict"):
            host.start({"inputs": {}, "outputs": {"out": 2}})
        assert not host.inputs and not host.outputs
    finally:
        host.stop()
        control.close()


def test_library_api_persists_paths_picker_cancellation_and_runtime_edit_guard(tmp_path):
    from obliviousmic.web.service import WebService

    service = WebService(tmp_path)
    chosen = audio(tmp_path)
    with client(service) as c:
        login(c)
        service.soundboard_picker.pick = lambda: inspect_audio(chosen)
        picked = c.post("/api/v1/soundboard/pick-audio").json()
        assert picked["path"] == str(chosen.resolve())
        a = entry(picked["path"], hotkey="")
        assert (
            c.put(
                "/api/v1/soundboard",
                json={"entries": [a], "revision": 0, "overlap": True, "fade_ms": 200},
            ).status_code
            == 200
        )
        assert c.get("/api/v1/soundboard").json()["entries"] == [a]
        assert c.get("/api/v1/soundboard").json()["overlap"] is True
        assert c.get("/api/v1/soundboard").json()["fade_ms"] == 200
        assert (
            c.put(
                "/api/v1/soundboard", json={"entries": [a], "revision": 1, "fade_ms": -1}
            ).status_code
            == 400
        )
        assert (
            c.put(
                "/api/v1/soundboard", json={"entries": [a], "revision": 1, "overlap": "true"}
            ).status_code
            == 400
        )
        assert c.put("/api/v1/soundboard", json={"entries": [], "revision": 0}).status_code == 400
        service.soundboard_picker.pick = lambda: {"cancelled": True}
        assert c.post("/api/v1/soundboard/pick-audio").json() == {"cancelled": True}
        tx = service.manager.stage(sound_graph(), expected_revision=0)
        service.manager.request_commit(tx.id, idle=True)
        service.endpoint_devices = EndpointDeviceHost(service.manager, Backend())
        service.endpoint_devices.start({"inputs": {}, "outputs": {"out": 2}})
        assert service.endpoint_devices.inputs["clips"]["stream"].overlap is True
        assert service.endpoint_devices.inputs["clips"]["stream"].fade_ms == 200
        assert c.get("/api/v1/soundboard").json()["locked"]
        assert (
            c.put("/api/v1/soundboard", json={"entries": [], "revision": 1}).json()["error"]
            == "soundboard_stop_before_edit"
        )
        assert service.jobs.list() == []


def test_soundboard_source_is_unique_and_audio_validation_is_safe(tmp_path):
    from obliviousmic.graph.dag import DAGCompiler
    from obliviousmic.sdk import AudioFormat
    from tests.graph.test_endpoints import registry

    doc = sound_graph()
    doc["nodes"].append({"id": "another", "type": "core.soundboard"})
    with pytest.raises(ValueError, match="soundboard_duplicate_source"):
        DAGCompiler(registry()).compile(doc, AudioFormat(16000))
    with pytest.raises(PublicModuleError, match="soundboard_audio_unavailable"):
        inspect_audio(tmp_path / "absent")


@pytest.mark.parametrize("container", ["WAV", "FLAC", "OGG", "MP3"])
def test_common_audio_formats_decode_into_stereo_blocks(tmp_path, container):
    path = tmp_path / ("clip." + container.lower())
    samples = (0.2 * np.sin(2 * np.pi * 440 * np.arange(4410) / 44100)).astype(np.float32)
    sf.write(path, samples, 44100, format=container)
    assert inspect_audio(path)["sample_rate"] == 44100
    chunks = deque(maxlen=64)
    clip = entry(path, hotkey="")
    source = SoundboardStream(
        [clip], callback=lambda data, *_: chunks.append(data.copy()), finished_callback=lambda: None
    )
    try:
        source.start()
        source.trigger(clip["id"])
        until(lambda: source.played > 0)
        until(lambda: source.state == "idle")
        assert source.error is None
        snapshot = list(chunks)
        assert max(np.max(np.abs(chunk)) for chunk in snapshot) > 0.1
        assert all(chunk.shape == (480, 2) for chunk in snapshot)
    finally:
        source.close()


def test_soundboard_merge_keeps_microphone_audio_when_idle(tmp_path):
    clip = entry(audio(tmp_path, seconds=0.1), hotkey="")
    SoundboardLibrary(tmp_path).save([clip], 0)
    doc = graph(
        [
            ("mic", "core.capture"),
            ("clips", "core.soundboard"),
            ("merge", "core.merge"),
            ("out", "core.device_sink"),
        ],
        [("mic.audio", "merge.in1"), ("clips.audio", "merge.in2"), ("merge.audio", "out.audio")],
    )
    doc["nodes"][2]["settings"] = {"normalize": False}
    doc["nodes"][3]["settings"] = {"sample_rate": 16000, "channels": 1}
    control = manager(tmp_path, doc)
    host = EndpointDeviceHost(control, Backend())
    heard = []
    try:
        host.start({"inputs": {"mic": 1}, "outputs": {"out": 2}})
        stream = host.inputs["clips"]["stream"]
        for n in range(70):
            if n == 20:
                stream.trigger(clip["id"])
            host.inputs["mic"]["stream"].options["callback"](
                np.full((160, 1), 0.1, np.float32), 160, None, False
            )
            out = np.empty((160, 1), np.float32)
            host.outputs["out"]["stream"].options["callback"](out, 160, None, False)
            heard.append(float(out.mean()))
            sleep(0.01)
        assert host.state == "running", host.error
        assert max(heard) > 0.3
        assert 0.08 < np.mean(heard[-10:]) < 0.12
    finally:
        host.stop()
        control.close()


def test_native_picker_cancellation_and_invalid_audio_have_distinct_errors(tmp_path, monkeypatch):
    from obliviousmic import soundboard_picker

    selected = ""

    class Process:
        returncode = 0

        def communicate(self, timeout):
            return json.dumps(selected).encode(), None

        def poll(self):
            return 0

    picker_sys = SimpleNamespace(
        platform="win32",
        path=soundboard_picker.sys.path,
        executable=soundboard_picker.sys.executable,
    )
    monkeypatch.setattr(soundboard_picker, "sys", picker_sys)
    monkeypatch.setattr(soundboard_picker.subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    monkeypatch.setattr(soundboard_picker.subprocess, "Popen", lambda *a, **kw: Process())
    picker = soundboard_picker.AudioFilePicker()
    assert picker.pick() == {"cancelled": True}
    selected = str(tmp_path / "missing.mp3")
    with pytest.raises(PublicModuleError, match="soundboard_audio_unavailable"):
        picker.pick()
    selected = str(audio(tmp_path))
    assert picker.pick()["path"] == selected
    picker.lock.acquire()
    try:
        with pytest.raises(PublicModuleError, match="soundboard_picker_busy"):
            picker.pick()
    finally:
        picker.lock.release()

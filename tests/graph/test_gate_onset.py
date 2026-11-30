from fractions import Fraction

import numpy as np
import pytest

from obliviousmic.plugins.gate.runtime import Gate, registration
from obliviousmic.sdk import AudioFormat, AudioPacket, ControlEvent, PortBundle, PrepareContext


def make_gate(**config):
    g = Gate()
    fmt = AudioFormat(16000)
    g.prepare(
        PrepareContext("gate", {"audio": fmt}, {"audio": fmt}), registration().settings(config)
    )
    return g


def step(g, ms, value, *, sound=1.0, frames=160, priority=0):
    p = AudioPacket(np.full((frames, 1), sound, np.float32), AudioFormat(16000), Fraction(ms, 1000))
    events = (
        ()
        if value is None
        else (ControlEvent("audio", p.media_start, value, "main", 0, priority=priority),)
    )
    return g.process(PortBundle({"audio": (p,), "control": events})).ports["audio"]


def pcm(packets):
    for a, b in zip(packets, packets[1:], strict=False):
        assert a.media_end == b.media_start
    return np.concatenate([p.samples[:, 0] for p in packets])


@pytest.mark.parametrize("hold,kept", [(0, 0), (200, 1600)])
def test_delayed_open_recovers_raw_onset_with_constant_output_and_bounded_memory(hold, kept):
    g = make_gate(onset_protection_ms=hold)
    output = []
    for ms in range(0, 500, 10):
        emitted = step(g, ms, ms >= 150, sound=1.0 if ms < 100 else 0.0)
        assert sum(p.frames for p in emitted) == 160
        assert g.audio_frames <= hold * 16
        output.extend(emitted)
    output.extend(g.flush().outputs.ports.get("audio", ()))
    samples = pcm(output)
    assert len(samples) == 8000 + hold * 16
    assert np.count_nonzero(samples) == kept
    np.testing.assert_array_equal(samples[: hold * 16], 0)
    assert not g.flush().outputs.ports


def test_default_is_200ms_and_late_open_cannot_resurrect_already_output_audio():
    g = make_gate()
    assert g.config["onset_protection_ms"] == 200
    assert g.report_latency().content_delay_seconds == Fraction(1, 5)
    out = []
    for ms in range(0, 500, 10):
        out.extend(step(g, ms, ms >= 300, sound=1.0 if ms < 200 else 0.0))
    out.extend(g.flush().outputs.ports["audio"])
    samples = pcm(out)
    np.testing.assert_array_equal(samples[:4800], 0)  # priming + first 100ms lost before decision
    np.testing.assert_array_equal(samples[4800:6400], 1)
    assert np.count_nonzero(samples) == 1600


def test_normal_close_keeps_original_time_instead_of_cutting_buffered_tail():
    g = make_gate()
    out = []
    for ms in range(0, 650, 10):
        out.extend(step(g, ms, 150 <= ms < 300))
    out.extend(g.flush().outputs.ports["audio"])
    samples = pcm(out)
    np.testing.assert_array_equal(samples[:3200], 0)
    np.testing.assert_array_equal(samples[3200:8000], 1)  # original 0..300ms
    np.testing.assert_array_equal(samples[8000:], 0)


@pytest.mark.parametrize("frames", [1, 159, 160, 175, 2399, 3200, 3201])
def test_short_and_partial_eos_preserve_all_samples_and_exact_delay(frames):
    g = make_gate()
    out = []
    for start in range(0, frames, 160):
        count = min(160, frames - start)
        p = AudioPacket(
            np.full((count, 1), 0.25, np.float32), AudioFormat(16000), Fraction(start, 16000)
        )
        c = ControlEvent("audio", p.media_start, True, "main", 0)
        out.extend(g.process(PortBundle({"audio": (p,), "control": (c,)})).ports["audio"])
    out.extend(g.flush().outputs.ports["audio"])
    samples = pcm(out)
    assert len(samples) == frames + 3200
    np.testing.assert_array_equal(samples[:3200], 0)
    np.testing.assert_array_equal(samples[3200:], 0.25)
    assert not g.flush().outputs.ports and g.audio_frames == 0


def test_missing_control_keeps_constant_rate_and_watchdog_closes_without_fade(monkeypatch):
    g = make_gate()
    for ms in range(0, 700, 10):
        emitted = step(g, ms, None)
        assert sum(p.frames for p in emitted) == 160
        assert not np.any(pcm(emitted))
    now = [10.0]
    monkeypatch.setattr("obliviousmic.plugins.gate.runtime.monotonic", lambda: now[0])
    fmt = AudioFormat(16000)
    g = Gate()
    g.prepare(
        PrepareContext("gate", {"audio": fmt}, {"audio": fmt}, "realtime"),
        registration().settings({"control_timeout_ms": 50, "release_ms": 100}),
    )
    for ms in range(0, 210, 10):
        now[0] += 0.01
        out = step(g, ms, True)
    assert np.any(pcm(out))
    now[0] += 0.06
    assert not np.any(pcm(step(g, 210, None)))
    assert g.monitor["reason"] == "control_timeout"
    assert np.any(pcm(step(g, 220, True)))


def test_same_time_priority_winner_can_veto_preroll_and_reset_discards_old_voice():
    g = make_gate()
    out = []
    for ms in range(0, 210, 10):
        p = AudioPacket(np.ones((160, 1), np.float32), AudioFormat(16000), Fraction(ms, 1000))
        events = (
            ControlEvent("audio", p.media_start, True, "main", 0),
            ControlEvent("audio", p.media_start, False, "main", 0, priority=1),
        )
        out.extend(g.process(PortBundle({"audio": (p,), "control": events})).ports["audio"])
    assert not np.any(pcm(out))
    g.reset("new_stream")
    assert g.audio_frames == 0 and not g.controls
    assert not g.flush().outputs.ports
    assert not np.any(pcm(step(g, 0, True, sound=0.5)))


def test_rejects_budget_smaller_than_protection_window():
    with pytest.raises(ValueError, match="budget"):
        make_gate(max_hold_frames=3200)


def test_buffer_owns_pcm_and_preserves_nonzero_origin():
    g = make_gate()
    source = np.full((160, 1), 0.25, np.float32)
    packet = AudioPacket(source, AudioFormat(16000), Fraction(1))
    command = ControlEvent("audio", Fraction(1), True, "main", 0)
    out = list(g.process(PortBundle({"audio": (packet,), "control": (command,)})).ports["audio"])
    source[:] = 0.75  # reuse the capture buffer after process returns
    for ms in range(1010, 1210, 10):
        out.extend(step(g, ms, True, sound=0.5))
    out.extend(g.flush().outputs.ports["audio"])
    assert out[0].media_start == Fraction(1)
    samples = pcm(out)
    np.testing.assert_array_equal(samples[3200:3360], 0.25)


def test_late_open_reaches_only_audio_still_resident_in_the_buffer():
    g = make_gate()
    out = []
    for ms in range(0, 300, 10):
        out.extend(step(g, ms, False if ms == 0 else None))
    # At this point original 0..100ms is already emitted; only 100..300ms remains.
    p = AudioPacket(np.ones((160, 1), np.float32), AudioFormat(16000), Fraction(3, 10))
    c = ControlEvent("audio", Fraction(1, 20), True, "main", 0, late_policy="apply_next")
    out.extend(g.process(PortBundle({"audio": (p,), "control": (c,)})).ports["audio"])
    out.extend(g.flush().outputs.ports["audio"])
    samples = pcm(out)
    np.testing.assert_array_equal(samples[:4800], 0)
    np.testing.assert_array_equal(samples[4800:], 1)


def test_stop_discards_pcm_and_unprepared_adapter_can_be_disposed():
    from obliviousmic.adapters import PythonAdapter

    created = PythonAdapter(registration(), "gate")
    created.dispose()
    created.dispose()
    g = make_gate()
    step(g, 0, True)
    assert g.audio_frames == 160
    g.stop()
    assert g.audio_frames == 0 and not g.controls
    assert not g.flush().outputs.ports

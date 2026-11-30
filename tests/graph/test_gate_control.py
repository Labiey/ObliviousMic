from fractions import Fraction

import numpy as np
import pytest

from obliviousmic.plugins.gate.runtime import Gate, registration
from obliviousmic.sdk import AudioFormat, AudioPacket, ControlEvent, PortBundle, PrepareContext


def gate(timeout=0, mode="offline", **config):
    g = Gate()
    fmt = AudioFormat(16000)
    g.prepare(
        PrepareContext("switch", {"audio": fmt}, {"audio": fmt}, mode),
        registration().settings(
            {"control_timeout_ms": timeout, "max_wait_ms": 0, "onset_protection_ms": 0, **config}
        ),
    )
    return g


def audio(ms):
    return AudioPacket(np.ones((160, 1), np.float32), AudioFormat(16000), Fraction(ms, 1000))


def control(ms, value=True, **kwargs):
    return ControlEvent("audio", Fraction(ms, 1000), value, "main", 0, **kwargs)


def run(g, ms, *events):
    return (
        g.process(PortBundle({"audio": (audio(ms),), "control": events})).ports["audio"][0].samples
    )


def test_watchdog_zero_holds_and_repeated_true_renews_nonzero_timeout():
    legacy = gate()
    assert np.all(run(legacy, 0, control(0)))
    assert np.all(run(legacy, 10000))
    g = gate(50, release_ms=100)
    assert np.all(run(g, 0, control(0)))
    for ms in range(40, 441, 40):
        assert np.all(run(g, ms, control(ms)))
    assert np.all(run(g, 480))
    assert not np.any(run(g, 490))
    assert g.report_monitor()["reason"] == "control_timeout"
    assert np.all(run(g, 500, control(500)))
    # Normal false uses configured release; watchdog expiration stays strictly silent.
    assert np.any(run(g, 510, control(510, False)))
    assert not np.any(run(g, 560))


def test_realtime_watchdog_uses_receipt_time_and_does_not_wait_for_audio_clock(monkeypatch):
    now = [10.0]
    monkeypatch.setattr("obliviousmic.plugins.gate.runtime.monotonic", lambda: now[0])
    g = gate(500, "realtime")
    assert np.all(run(g, 0, control(0)))
    now[0] += 0.6
    assert not np.any(run(g, 10))
    assert np.all(run(g, 20, control(20)))
    now[0] += 0.4
    assert np.all(run(g, 30, control(30)))
    now[0] += 0.4
    assert np.all(run(g, 40))


def test_future_event_does_not_refresh_old_permission_and_late_batch_uses_latest_value():
    g = gate(50)
    run(g, 0, control(0), control(200))
    assert not np.any(run(g, 50))
    assert np.all(run(g, 200))
    assert not np.any(
        run(
            g,
            210,
            control(10, True, late_policy="apply_next"),
            control(20, False, late_policy="apply_next"),
        )
    )
    assert np.all(run(g, 220, control(210, True, late_policy="apply_next")))
    g.reset("new_epoch")
    assert not np.any(run(g, 0))


@pytest.mark.parametrize("value", [1, "true", None])
def test_gate_rejects_non_boolean_control(value):
    with pytest.raises(ValueError, match="boolean"):
        run(gate(), 0, control(0, value))

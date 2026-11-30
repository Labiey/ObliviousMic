import numpy as np
import pytest

from obliviousmic.audio_buffers import OutputRing, PlaybackGovernor
from obliviousmic.audio_clock import DeviceClockAdapter


@pytest.mark.parametrize("rate,ppm", [(16000, 500), (48000, -500), (48000, 500)])
def test_ten_minute_positive_and_negative_device_clock_offsets_need_no_silence_or_trim(rate, ppm):
    block = rate // 100
    ring, governor = OutputRing(rate * 2, 2), PlaybackGovernor(rate)
    adapter = DeviceClockAdapter(rate, 2)
    samples = np.ones((block * 5, 2), np.float32)
    samples[:, 1] = -1
    tick = 0
    while ring.count < round(rate * 0.14):
        out = adapter.process(samples[:block], queued_frames=ring.count, now=0, active=False)
        assert ring.push(out)
    callback = np.empty((block, 2), np.float32)
    source_position, published, played, missing = 0.0, 0, 0, 0
    for tick in range(60000):
        now = tick / 100
        source_position += block * (1 + ppm / 1e6)
        if tick % 4 == 3:
            incoming = int(source_position) - published
            published += incoming
            out = adapter.process(samples[:incoming], queued_frames=ring.count, now=now)
            assert ring.push(out)
        assert governor.apply(ring, now)
        copied = ring.pull_into(callback)
        played += copied
        missing += block - copied
    assert missing == 0 and governor.trimmed_frames == 0
    assert adapter.output_frames == played + ring.count
    assert governor.observed_max_frames < rate * 0.2
    assert abs(adapter.report()["correction_ppm"] - ppm) < 100
    assert abs(adapter.report()["correction_ppm"]) <= 2000
    np.testing.assert_allclose(callback[:, 0], -callback[:, 1], atol=1e-6)


def test_device_clock_epoch_reset_does_not_release_previous_graph_audio():
    adapter = DeviceClockAdapter(48000, 1)
    adapter.process(np.ones((10000, 1), np.float32), queued_frames=48000, now=0)
    adapter.process(np.ones((1000, 1), np.float32), queued_frames=48000, now=1)
    assert adapter.report()["correction_ppm"] == pytest.approx(2000)
    adapter.reset()
    assert adapter.report()["correction_ppm"] == 0
    out = adapter.process(np.zeros((10000, 1), np.float32), queued_frames=0, now=2)
    np.testing.assert_array_equal(out, 0)
    assert adapter.resets == 1


def test_device_clock_nominal_ratio_preserves_sine_shape_and_channel_independence():
    adapter = DeviceClockAdapter(48000, 2)
    t = np.arange(24000) / 48000
    source = np.column_stack((0.2 * np.sin(2 * np.pi * 200 * t), np.zeros_like(t))).astype(
        np.float32
    )
    answer = np.concatenate(
        [
            adapter.process(source[i : i + 480], queued_frames=5760, now=i / 48000)
            for i in range(0, len(source), 480)
        ]
    )
    # The VR filter has bounded startup/tail delay, not a per-packet reset.
    assert len(source) - len(answer) < 480
    np.testing.assert_array_equal(answer[:, 1], 0)
    assert np.isfinite(answer).all()
    steady_t = t[480 : len(answer)]
    basis = np.column_stack(
        (np.sin(2 * np.pi * 200 * steady_t), np.cos(2 * np.pi * 200 * steady_t))
    )
    coefficients, *_ = np.linalg.lstsq(basis, answer[480:, 0], rcond=None)
    assert np.linalg.norm(coefficients) == pytest.approx(0.2, abs=2e-4)
    assert abs(np.arctan2(coefficients[1], coefficients[0])) < 0.1
    np.testing.assert_allclose(basis @ coefficients, answer[480:, 0], atol=2e-4)


def test_one_hour_virtual_clock_with_three_output_stalls_recovers_with_exact_frame_accounting():
    """Replay an hour without sleeping; no microphone, model or recording needed."""
    rate, block = 48000, 480
    ring, governor = OutputRing(rate * 2, 1), PlaybackGovernor(rate)
    adapter = DeviceClockAdapter(rate, 1)
    samples = np.full((block * 5, 1), 0.25, np.float32)
    while ring.count < round(rate * 0.14):
        assert ring.push(
            adapter.process(samples[:block], queued_frames=ring.count, now=0, active=False)
        )
    out = np.empty((block, 1), np.float32)
    source_position, published, played, missing = 0.0, 0, 0, 0
    stalls = (60000, 180000, 300000)
    for tick in range(360000):
        now = tick / 100
        source_position += block * 1.0005  # Independent source clock: +500 ppm.
        if tick % 4 == 3:
            incoming = int(source_position) - published
            published += incoming
            assert ring.push(
                adapter.process(
                    samples[:incoming],
                    queued_frames=ring.count,
                    now=now,
                )
            )
        if any(start <= tick < start + 65 for start in stalls):
            continue  # A backend/scheduling pause, not slow speech or a TTS burst.
        count = governor.pull_into(ring, out, now)
        played += count
        missing += len(out) - count
    assert missing == 0
    assert governor.recovery_events == 3
    assert governor.recovery_trimmed_frames > 0
    assert governor.observed_max_frames < rate
    assert adapter.output_frames == played + governor.trimmed_frames + ring.count
    assert np.isfinite(out).all()

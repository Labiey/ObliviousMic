from fractions import Fraction

import numpy as np
import pytest

from obliviousmic.__main__ import builtin_registry
from obliviousmic.adapters import PythonAdapter
from obliviousmic.plugins.loudness.dsp.limiter import LookaheadLimiter
from obliviousmic.plugins.volume import registration
from obliviousmic.sdk import AudioFormat, AudioPacket, PortBundle, PrepareContext, StreamContext


def adapter(config=None, rate=48000, channels=1):
    result = PythonAdapter(registration(), "volume")
    fmt = AudioFormat(rate, channels)
    result.prepare(PrepareContext("volume", {"audio": fmt}, {"audio": fmt}), config or {})
    result.start(StreamContext())
    return result


def process(module, samples, rate=48000, start=0):
    packet = AudioPacket(samples, AudioFormat(rate, samples.shape[1]), Fraction(start, rate))
    return module.process(PortBundle.audio(packet)).ports["audio"][0]


@pytest.mark.parametrize("volume", [0, 0.1, 0.5, 1, 2, 5, 10])
def test_volume_mapping_without_normalization_or_limiter(volume):
    module = adapter({"volume": volume, "limiter_enabled": False})
    samples = np.linspace(-0.03, 0.03, 481, dtype=np.float32)[:, None]
    output = process(module, samples)
    np.testing.assert_allclose(output.samples, samples * volume**1.67, rtol=1e-6, atol=1e-8)
    assert output.media_start == 0 and output.format == AudioFormat(48000)
    if volume == 1:
        np.testing.assert_array_equal(output.samples, samples)
    assert module.report_latency().seconds == 0 and not module.flush().outputs.ports


@pytest.mark.parametrize("rate", [8000, 16000, 44100, 48000, 192000])
@pytest.mark.parametrize("channels", [1, 2, 8])
def test_linked_limiter_preserves_format_matches_existing_dsp_and_flushes_every_sample(
    rate, channels
):
    module = adapter({"volume": 10}, rate, channels)
    count = rate // 10 + 3
    rng = np.random.default_rng(42)
    samples = rng.uniform(-0.9, 0.9, (count, channels)).astype(np.float32)
    samples[-1] = np.linspace(0.8, -0.8, channels)
    if channels == 1:
        samples[-1] = 0.8
    original = samples.copy()
    output, cursor = [], 0
    while cursor < len(samples):
        chunk = samples[cursor : cursor + int(rng.integers(1, 500))]
        output.append(process(module, chunk, rate, cursor))
        cursor += len(chunk)
    tail = module.flush().outputs.ports["audio"][0]
    delay = round(rate * 0.005)
    assert tail.media_start == Fraction(count, rate) and tail.frames == delay
    assert module.report_latency().content_delay_seconds == Fraction(delay, rate)
    assert all(p.format == AudioFormat(rate, channels) for p in [*output, tail])
    pcm = np.concatenate([p.samples for p in [*output, tail]])
    gained = samples * np.float32(10**1.67)
    reference = LookaheadLimiter(rate, 5, -1, 1, 50)
    peak = np.max(np.abs(gained), axis=1)
    limited_peak = reference.process(np.r_[peak, np.zeros(delay, np.float32)])
    delayed = np.concatenate((np.zeros((delay, channels), np.float32), gained))
    denominator = np.max(np.abs(delayed), axis=1)
    gain = np.divide(
        limited_peak, denominator, out=np.ones_like(denominator), where=denominator > 0
    )
    np.testing.assert_allclose(pcm, delayed * gain[:, None], rtol=2e-6, atol=1e-6)
    assert np.max(np.abs(pcm)) <= 10 ** (-1 / 20) + 1e-6
    assert len(pcm) == len(samples) + delay and not module.flush().outputs.ports
    np.testing.assert_array_equal(samples, original)


def test_hot_volume_ramps_for_twenty_ms_across_blocks_and_retargets_without_jumps():
    module = adapter({"limiter_enabled": False}, 16000)
    samples = np.ones((160, 1), np.float32) * 0.1
    process(module, samples, 16000)
    module.update_parameters({"volume": 0}, expected_revision=0)
    first = process(module, samples, 16000, 160).samples[:, 0] / 0.1
    second = process(module, samples, 16000, 320).samples[:, 0] / 0.1
    np.testing.assert_allclose(np.r_[first, second], 1 - np.arange(1, 321) / 320, atol=1e-7)
    assert second[-1] == 0
    module.update_parameters({"volume": 2}, expected_revision=1)
    halfway = process(module, samples, 16000, 480).samples[:, 0] / 0.1
    module.update_parameters({"volume": 1}, expected_revision=2)
    retarget = process(module, np.ones((320, 1), np.float32) * 0.1, 16000, 640).samples[:, 0] / 0.1
    expected = halfway[-1] + (1 - halfway[-1]) * np.arange(1, 321) / 320
    np.testing.assert_allclose(retarget, expected, atol=3e-7)
    assert retarget[-1] == 1
    assert module.settings["volume"] == 1
    assert adapter({"limiter_enabled": False}).settings["volume"] == 1
    with pytest.raises(ValueError, match="reprepare"):
        module.update_parameters({"lookahead_ms": 0}, expected_revision=3)


def test_reset_empty_stream_zero_smoothing_and_zero_lookahead():
    empty = adapter()
    assert not empty.flush().outputs.ports
    module = adapter({"smoothing_ms": 0, "lookahead_ms": 0}, channels=2)
    module.update_parameters({"volume": 0}, expected_revision=0)
    assert not process(module, np.ones((37, 2), np.float32)).samples.any()
    assert module.report_latency().seconds == 0 and not module.flush().outputs.ports
    module.reset("new_stream")
    module.start(StreamContext())
    assert not process(module, np.ones((37, 2), np.float32)).samples.any()


@pytest.mark.parametrize("value", [-0.01, 10.01, True, "2", float("nan"), float("inf")])
def test_invalid_volume_is_rejected_before_processing(value):
    with pytest.raises(ValueError):
        adapter({"volume": value})


def test_native_registry_has_separate_volume_and_loudness_modules():
    registry = builtin_registry()
    assert registry.get("core.volume").settings({})["volume"] == 1
    assert "target_lufs" not in registry.get("core.volume").settings_schema["properties"]
    assert registry.get("org.obliviousmic.loudness").settings({})["target_lufs"] == -18

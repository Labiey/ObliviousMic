from fractions import Fraction

import numpy as np
import pytest

from obliviousmic.adapters import PythonAdapter
from obliviousmic.plugins.loudness import registration
from obliviousmic.plugins.loudness.dsp import LoudnessConfig, LoudnessNormalizer
from obliviousmic.sdk import AudioFormat, AudioPacket, PortBundle, PrepareContext, StreamContext


def adapter(settings=None, rate=16000):
    instance = PythonAdapter(registration(), "loudness")
    fmt = AudioFormat(rate)
    instance.prepare(PrepareContext("loudness", {"audio": fmt}, {"audio": fmt}), settings or {})
    instance.start(StreamContext())
    return instance


@pytest.mark.parametrize("rate", [16000, 48000])
@pytest.mark.parametrize("lookahead", [0, 5])
def test_wrapper_preserves_frozen_dsp_for_irregular_blocks_and_flush(rate, lookahead):
    x = (0.08 * np.sin(2 * np.pi * 240 * np.arange(rate) / rate)).astype(np.float32)
    x[-1] = 0.9
    settings = {"lookahead_ms": lookahead}
    legacy_dsp = LoudnessNormalizer(rate, LoudnessConfig(**settings))
    instance = adapter(settings, rate)
    outputs = []
    refs = []
    pos = 0
    rng = np.random.default_rng(42)
    while pos < len(x):
        size = int(rng.integers(1, 700))
        block = x[pos : pos + size]
        packet = AudioPacket(block[:, None], AudioFormat(rate), Fraction(pos, rate))
        outputs.append(instance.process(PortBundle.audio(packet)).ports["audio"][0].samples[:, 0])
        refs.append(legacy_dsp.process(block))
        pos += len(block)
    np.testing.assert_array_equal(np.concatenate(outputs), np.concatenate(refs))
    assert instance.report_latency().seconds == Fraction(round(rate * lookahead / 1000), rate)
    flush = instance.flush()
    assert flush.drained
    if lookahead:
        tail = flush.outputs.ports["audio"][0]
        assert tail.media_start == Fraction(1)
        assert tail.frames == round(rate * lookahead / 1000)
        np.testing.assert_array_equal(
            tail.samples[:, 0], legacy_dsp.process(np.zeros(tail.frames, np.float32))
        )
    else:
        assert not flush.outputs.ports
    assert not instance.flush().outputs.ports
    assert np.max(np.abs(np.concatenate(outputs))) <= 10 ** (-1 / 20) + 1e-7


def test_reset_independent_instances_hot_update_and_non_hot_rejection():
    a, b = adapter(), adapter()
    packet = AudioPacket(np.full((160, 1), 0.03, np.float32), AudioFormat(16000))
    reference = b.process(PortBundle.audio(packet)).ports["audio"][0]
    a.process(PortBundle.audio(packet))
    a.reset("discontinuity")
    a.start(StreamContext())
    np.testing.assert_array_equal(
        a.process(PortBundle.audio(packet)).ports["audio"][0].samples, reference.samples
    )
    a.update_parameters({"target_lufs": -24}, expected_revision=0)
    a.process(PortBundle.audio(packet))
    assert a.settings["target_lufs"] == -24
    assert b.settings["target_lufs"] == -18
    with pytest.raises(ValueError, match="reprepare"):
        a.update_parameters({"lookahead_ms": 10}, expected_revision=1)
    with pytest.raises(ValueError):
        adapter({"lookahead_ms": 101})


def test_empty_stream_emits_no_invented_limiter_tail():
    a = adapter({"lookahead_ms": 5})
    assert a.flush().drained
    assert not a.flush().outputs.ports

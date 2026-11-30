from fractions import Fraction

import numpy as np
import pytest

from obliviousmic.graph.primitives import Delay
from obliviousmic.sdk import AudioFormat, AudioPacket, PortBundle, PrepareContext


@pytest.mark.parametrize(
    "rate,ms,frames",
    [(16000, 200, 3200), (48000, 200, 9600), (44100, 0.5, 22), (192000, 1000, 192000)],
)
def test_millisecond_delay_preserves_every_sample_tail_and_reset(rate, ms, frames):
    fmt = AudioFormat(rate)
    delay = Delay()
    delay.prepare(PrepareContext("delay", {"audio": fmt}, {"audio": fmt}), {"delay_ms": ms})
    assert delay.delay_frames == frames
    assert delay.report_latency().content_delay_seconds == Fraction(frames, rate)
    samples = np.arange(37, dtype=np.float32)[:, None] / 100
    packet = AudioPacket(samples, fmt, Fraction(0))
    head = delay.process(PortBundle.audio(packet)).ports["audio"]
    tail = delay.flush().outputs.ports["audio"]
    result = np.concatenate([p.samples for p in (*head, *tail)])
    np.testing.assert_array_equal(result[:frames], 0)
    np.testing.assert_array_equal(result[frames:], samples)
    assert tail[0].media_start == packet.media_end
    assert not delay.flush().outputs.ports
    delay.reset("new_stream")
    assert delay.delay_frames == frames and not np.any(delay.buffer)


def test_internal_alignment_preserves_single_sample_at_44100_hz():
    fmt = AudioFormat(44100)
    delay = Delay()
    delay.prepare_frames(PrepareContext("align", {"audio": fmt}, {"audio": fmt}), 1)
    assert delay.delay_frames == 1
    assert delay.report_latency().content_delay_seconds == Fraction(1, 44100)

from dataclasses import replace
from fractions import Fraction

import numpy as np
import pytest

from obliviousmic.adapters.wire import decode, dumps, encode, loads
from obliviousmic.sdk import StreamContext, TextSegment


def segment():
    return TextSegment(
        "segment-1", "你好，world。日本語\n字幕", Fraction(1, 3), Fraction(4, 3), "zh", False, 2
    )


def test_timestamped_text_survives_existing_ipc_transport_without_pcm():
    text = segment()
    packet = text.to_packet("asr", StreamContext("speech", 7), available_at=12)
    slot = np.empty(0, np.float32)
    restored = decode(loads(dumps(encode(packet, slot))), slot)
    assert TextSegment.from_packet(restored) == text
    assert restored.private and restored.stream_id == "speech" and restored.epoch_id == 7
    assert restored.observed_start == Fraction(1, 3)
    final = replace(text, final=True, revision=3)
    assert final.segment_id == text.segment_id and final.revision > text.revision


@pytest.mark.parametrize(
    "change",
    [
        {"segment_id": ""},
        {"text": "x" * 16385},
        {"text": "bad\x00text"},
        {"start": 0},
        {"end": Fraction(0)},
        {"final": 1},
        {"revision": -1},
        {"language": ""},
    ],
)
def test_invalid_text_is_rejected(change):
    with pytest.raises(ValueError):
        replace(segment(), **change)


def test_invalid_or_unrelated_metadata_cannot_be_used_as_text():
    packet = segment().to_packet("asr")
    for bad in (
        None,
        replace(packet, validity="stale"),
        replace(packet, value={"schema": "unrelated"}),
        replace(packet, value={"schema": "org.obliviousmic.text.v1"}),
    ):
        with pytest.raises(ValueError):
            TextSegment.from_packet(bad)

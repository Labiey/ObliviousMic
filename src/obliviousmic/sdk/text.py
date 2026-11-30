"""Versioned timestamped text carried by the existing metadata transport."""

from dataclasses import dataclass
from fractions import Fraction
from time import monotonic

from .contracts import MetadataPacket, StreamContext, positive_int

TEXT_SCHEMA = "org.obliviousmic.text.v1"


@dataclass(frozen=True)
class TextSegment:
    segment_id: str
    text: str
    start: Fraction
    end: Fraction
    language: str = "auto"
    final: bool = True
    revision: int = 0

    def __post_init__(self):
        if not isinstance(self.segment_id, str) or not 0 < len(self.segment_id) <= 128:
            raise ValueError("text segment id must contain 1-128 characters")
        if not isinstance(self.text, str) or len(self.text) > 16384 or "\x00" in self.text:
            raise ValueError("text segment must be at most 16384 characters without NUL")
        if (
            not isinstance(self.start, Fraction)
            or not isinstance(self.end, Fraction)
            or not 0 <= self.start <= self.end
        ):
            raise ValueError("text timestamps must be ordered nonnegative Fractions")
        if not isinstance(self.language, str) or not 0 < len(self.language) <= 64:
            raise ValueError("text language is required")
        if type(self.final) is not bool:
            raise ValueError("text final must be boolean")
        positive_int(self.revision, "revision", allow_zero=True)

    def to_packet(self, source_instance, stream=None, *, available_at=None, private=True):
        stream = stream or StreamContext()
        return MetadataPacket(
            self.start,
            self.end,
            monotonic() if available_at is None else available_at,
            1,
            source_instance,
            {
                "schema": TEXT_SCHEMA,
                "id": self.segment_id,
                "text": self.text,
                "language": self.language,
                "final": self.final,
                "revision": self.revision,
            },
            stream.stream_id,
            stream.epoch_id,
            private=private,
        )

    @classmethod
    def from_packet(cls, packet):
        if (
            not isinstance(packet, MetadataPacket)
            or packet.schema_version != 1
            or packet.value.get("schema") != TEXT_SCHEMA
            or packet.validity != "valid"
        ):
            raise ValueError("expected a valid timestamped text v1 packet")
        try:
            return cls(
                packet.value["id"],
                packet.value["text"],
                packet.observed_start,
                packet.observed_end,
                packet.value["language"],
                packet.value["final"],
                packet.value["revision"],
            )
        except KeyError as exc:
            raise ValueError("timestamped text packet is missing a required field") from exc

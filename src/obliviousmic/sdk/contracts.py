"""Typed ports, rational media positions and module lifecycle contracts."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from fractions import Fraction
from types import MappingProxyType
from typing import Any, Protocol

import numpy as np


def positive_int(value: int, name: str, *, allow_zero: bool = False) -> None:
    if type(value) is not int or value < (0 if allow_zero else 1):
        raise ValueError(f"{name} must be a {'nonnegative' if allow_zero else 'positive'} integer")


@dataclass(frozen=True)
class AudioFormat:
    sample_rate: int
    channels: int = 1
    sample_format: str = "f32_interleaved"

    def __post_init__(self) -> None:
        positive_int(self.sample_rate, "sample_rate")
        positive_int(self.channels, "channels")
        if self.sample_format != "f32_interleaved":
            raise ValueError("only f32_interleaved is supported in API v1")


@dataclass(frozen=True)
class AudioPacket:
    samples: np.ndarray
    format: AudioFormat
    media_start: Fraction = Fraction(0)
    stream_id: str = "main"
    epoch_id: int = 0
    sequence: int = 0
    flags: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        x = self.samples
        if not isinstance(self.format, AudioFormat):
            raise TypeError("format must be a negotiated AudioFormat")
        if not isinstance(x, np.ndarray) or x.dtype != np.float32:
            raise TypeError("PCM must be a float32 NumPy array")
        if x.ndim != 2 or x.shape[1] != self.format.channels or not x.flags.c_contiguous:
            raise ValueError("PCM must be contiguous [frames, negotiated channels]")
        if not isinstance(self.media_start, Fraction) or self.media_start < 0:
            raise ValueError("media_start must be a nonnegative Fraction in seconds")
        if not self.stream_id:
            raise ValueError("stream_id is required")
        positive_int(self.epoch_id, "epoch_id", allow_zero=True)
        positive_int(self.sequence, "sequence", allow_zero=True)
        if not isinstance(self.flags, frozenset) or any(
            not isinstance(flag, str) or not flag for flag in self.flags
        ):
            raise ValueError("flags must be a frozenset of nonempty strings")

    @property
    def frames(self) -> int:
        return self.samples.shape[0]

    @property
    def media_end(self) -> Fraction:
        return self.media_start + Fraction(self.frames, self.format.sample_rate)

    def with_samples(self, samples: np.ndarray, **changes: Any) -> AudioPacket:
        return replace(self, samples=np.ascontiguousarray(samples, dtype=np.float32), **changes)

    def readonly(self) -> AudioPacket:
        # Ownership is explicit. No flags are changed on a caller-owned array.
        view = self.samples.view()
        view.flags.writeable = False
        return replace(self, samples=view)


@dataclass(frozen=True)
class MetadataPacket:
    observed_start: Fraction
    observed_end: Fraction
    available_at: float  # execution monotonic seconds, never used as media PTS
    schema_version: int
    source_instance: str
    value: Mapping[str, Any]
    stream_id: str
    epoch_id: int
    validity: str = "valid"
    private: bool = False

    def __post_init__(self) -> None:
        if (
            not isinstance(self.observed_start, Fraction)
            or not isinstance(self.observed_end, Fraction)
            or not 0 <= self.observed_start <= self.observed_end
        ):
            raise ValueError("metadata observed range must use ordered nonnegative Fractions")
        if (
            isinstance(self.available_at, bool)
            or not isinstance(self.available_at, (int, float))
            or (not math.isfinite(self.available_at) or self.available_at < 0)
        ):
            raise ValueError("available_at must be finite monotonic seconds")
        StreamContext(self.stream_id, self.epoch_id)
        positive_int(self.schema_version, "schema_version")
        if not self.source_instance or self.validity not in {"valid", "invalid", "stale"}:
            raise ValueError("metadata requires a source instance and defined validity")
        if type(self.private) is not bool:
            raise ValueError("private must be boolean")
        object.__setattr__(self, "value", MappingProxyType(dict(self.value)))


@dataclass(frozen=True)
class ControlEvent:
    target_port: str
    effective_from: Fraction
    value: Any
    stream_id: str
    epoch_id: int
    priority: int = 0
    late_policy: str = "mute"

    def __post_init__(self) -> None:
        if (
            not self.target_port
            or not isinstance(self.effective_from, Fraction)
            or (self.effective_from < 0)
        ):
            raise ValueError("control requires a target and nonnegative rational effective time")
        StreamContext(self.stream_id, self.epoch_id)
        if type(self.priority) is not int:
            raise ValueError("priority must be integer")
        if self.late_policy not in {"hold_previous", "mute", "stop_route", "discard", "apply_next"}:
            raise ValueError("unknown control late_policy")


Packet = AudioPacket | MetadataPacket | ControlEvent


@dataclass(frozen=True)
class PortBundle:
    ports: Mapping[str, tuple[Packet, ...]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "ports",
            MappingProxyType({key: tuple(values) for key, values in self.ports.items()}),
        )

    @classmethod
    def audio(cls, packet: AudioPacket, port: str = "audio") -> PortBundle:
        return cls({port: (packet,)})


@dataclass(frozen=True)
class FlushResult:
    outputs: PortBundle = field(default_factory=PortBundle)
    drained: bool = True


@dataclass(frozen=True)
class Latency:
    seconds: Fraction = Fraction(0)
    mode: str = "fixed"
    content_delay_seconds: Fraction = Fraction(0)

    def __post_init__(self) -> None:
        if not isinstance(self.seconds, Fraction) or self.seconds < 0:
            raise ValueError("latency must be a nonnegative Fraction")
        if self.mode not in {"fixed", "variable"}:
            raise ValueError("latency mode must be fixed or variable")
        if not isinstance(self.content_delay_seconds, Fraction) or self.content_delay_seconds < 0:
            raise ValueError("content delay must be a nonnegative Fraction")


@dataclass(frozen=True)
class PrepareContext:
    node_instance_id: str
    inputs: Mapping[str, AudioFormat]
    outputs: Mapping[str, AudioFormat]
    mode: str = "offline"
    capabilities: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.mode not in {"offline", "realtime"}:
            raise ValueError("mode must be offline or realtime")
        for key in ("inputs", "outputs", "capabilities"):
            object.__setattr__(self, key, MappingProxyType(dict(getattr(self, key))))


@dataclass(frozen=True)
class StreamContext:
    stream_id: str = "main"
    epoch_id: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.stream_id, str) or not self.stream_id:
            raise ValueError("stream_id is required")
        positive_int(self.epoch_id, "epoch_id", allow_zero=True)


class ModuleV1(Protocol):
    def describe(self) -> Mapping[str, Any]: ...
    def prepare(self, context: PrepareContext, settings: Mapping[str, Any]) -> None: ...
    def start(self, stream: StreamContext) -> None: ...
    def process(self, bundle: PortBundle) -> PortBundle: ...
    def update_parameters(self, change: Mapping[str, Any]) -> None: ...
    def report_latency(self) -> Latency: ...
    def flush(self) -> FlushResult: ...
    def reset(self, reason: str) -> None: ...
    def stop(self) -> None: ...
    def dispose(self) -> None: ...

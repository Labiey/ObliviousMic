"""Bounded streaming format adapters. No algorithm plugins or device I/O imports."""

from __future__ import annotations

from fractions import Fraction

import numpy as np
import soxr

from obliviousmic.sdk import AudioPacket, Latency

from .compiler import Stage


class Resampler:
    def __init__(self, stage: Stage) -> None:
        self.stage = stage
        self.finite_batch = stage.parameters.get("finite_batch", False)
        self.stream = soxr.ResampleStream(
            stage.input_format.sample_rate,
            stage.output_format.sample_rate,
            stage.input_format.channels,
            dtype="float32",
            quality=stage.parameters["quality"],
        )
        self.reset()

    def process_batch(self, packets):
        if not packets:
            return ()
        if not self.finite_batch:
            return tuple(out for packet in packets for out in self.process(packet))
        # Synthesis delivers the entire result in one call. Drain the filter
        # now so an idle secondary input never holds the last syllable.
        samples = soxr.resample(
            np.concatenate([packet.samples for packet in packets]),
            self.stage.input_format.sample_rate,
            self.stage.output_format.sample_rate,
            quality=self.stage.parameters["quality"],
        )
        return (
            (packets[0].with_samples(samples, format=self.stage.output_format),)
            if len(samples)
            else ()
        )

    def reset(self) -> None:
        self.stream.clear()
        self.template = None
        self.origin = None
        self.input_frames = self.output_frames = self.sequence = 0
        self.finished = False

    def _packet(self, samples) -> tuple[AudioPacket, ...]:
        if not len(samples):
            return ()
        assert self.template is not None and self.origin is not None
        packet = self.template.with_samples(
            samples,
            format=self.stage.output_format,
            media_start=self.origin
            + Fraction(self.output_frames, self.stage.output_format.sample_rate),
            sequence=self.sequence,
            flags=self.template.flags if self.sequence == 0 else frozenset(),
        )
        self.sequence += 1
        self.output_frames += packet.frames
        return (packet,)

    def process(self, packet: AudioPacket) -> tuple[AudioPacket, ...]:
        if self.finished:
            raise RuntimeError("resampler already drained")
        if self.template is None:
            self.template = packet
            self.origin = packet.media_start
        self.input_frames += packet.frames
        return self._packet(self.stream.resample_chunk(packet.samples))

    def flush(self) -> tuple[tuple[AudioPacket, ...], bool]:
        if self.finished:
            return (), True
        self.finished = True
        if self.template is None:
            return (), True
        empty = np.empty((0, self.stage.input_format.channels), np.float32)
        outputs = self._packet(self.stream.resample_chunk(empty, last=True))
        ideal = Fraction(
            self.input_frames * self.stage.output_format.sample_rate,
            self.stage.input_format.sample_rate,
        )
        if abs(self.output_frames - ideal) > 1:
            raise RuntimeError("SoXR final frame count differs from the rational reference")
        return outputs, True

    def latency(self) -> Latency:
        return Latency(
            Fraction(str(self.stream.delay())) / self.stage.output_format.sample_rate, "variable"
        )

    def dispose(self) -> None:
        self.template = None
        self.stream = None


class ChannelMapper:
    def __init__(self, stage: Stage) -> None:
        self.stage = stage

    def process(self, packet: AudioPacket) -> tuple[AudioPacket, ...]:
        target = self.stage.output_format.channels
        if target == 1:
            samples = (
                np.mean(packet.samples, axis=1, dtype=np.float32, keepdims=True)
                if self.stage.parameters["policy"] == "average"
                else packet.samples[:, :1]
            )
        else:
            samples = np.repeat(packet.samples, target, axis=1)
        return (packet.with_samples(samples, format=self.stage.output_format),)

    def flush(self):
        return (), True

    def reset(self):
        pass

    def latency(self):
        return Latency()

    def dispose(self):
        pass


class ChunkAdapter:
    def __init__(self, stage: Stage) -> None:
        self.stage = stage
        self.block = stage.parameters["block_frames"]
        # A preferred size is a residual grid, not an exact-size requirement.
        # Flexible consumers can process ready contiguous audio in one call.
        self.maximum = (
            self.block
            if stage.parameters["exact"]
            else stage.parameters.get("maximum_block_frames", self.block)
        )
        self.batch = max(self.block, self.maximum // self.block * self.block)
        self.reset()

    def reset(self) -> None:
        self.buffer = np.empty((0, self.stage.input_format.channels), np.float32)
        self.template = None
        self.next_media = None
        self.sequence = 0
        self.finished = False

    @property
    def buffered_frames(self) -> int:
        return len(self.buffer)

    def _packet(self, samples, flags=None):
        assert self.template is not None and self.next_media is not None
        packet = self.template.with_samples(
            samples,
            media_start=self.next_media,
            sequence=self.sequence,
            flags=flags
            if flags is not None
            else (self.template.flags if self.sequence == 0 else frozenset()),
        )
        self.next_media = packet.media_end
        self.sequence += 1
        return packet

    def process(self, packet: AudioPacket) -> tuple[AudioPacket, ...]:
        if self.finished:
            raise RuntimeError("chunk adapter already drained")
        if self.template is None:
            self.template = packet
            self.next_media = packet.media_start
        data = np.concatenate((self.buffer, packet.samples))
        complete = len(data) // self.block * self.block
        outputs = tuple(
            self._packet(data[pos : min(pos + self.batch, complete)])
            for pos in range(0, complete, self.batch)
        )
        self.buffer = data[complete:].copy()
        return outputs

    def flush(self) -> tuple[tuple[AudioPacket, ...], bool]:
        if self.finished:
            return (), True
        self.finished = True
        if not len(self.buffer):
            return (), True
        params = self.stage.parameters
        partial = params["exact"] or len(self.buffer) < params["minimum_block_frames"]
        if partial and not params["allow_partial_eos"]:
            raise RuntimeError(
                "EOS residual violates module block contract; no padding/drop allowed"
            )
        flags = frozenset({"eos_partial"}) if partial else frozenset()
        output = self._packet(self.buffer, flags)
        self.buffer = np.empty((0, self.stage.input_format.channels), np.float32)
        return (output,), True

    def latency(self) -> Latency:
        # Worst-case block accumulation. Actual residual is available via buffered_frames.
        return Latency(Fraction(self.block - 1, self.stage.input_format.sample_rate))

    def dispose(self) -> None:
        self.buffer = np.empty((0, self.stage.input_format.channels), np.float32)
        self.template = None

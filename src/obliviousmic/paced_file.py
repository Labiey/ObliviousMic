"""Bounded, wall-clock paced file input owned by a named endpoint worker."""

import numpy as np


class PacedFile:
    def __init__(self, source, release=None):
        self.source = source
        self.iterator = source.packets()
        self.position = 0
        self.ended = self.closed = False
        self.release = release

    def due(self, elapsed):
        return not self.closed and self.position / self.source.format.sample_rate <= elapsed

    def take(self, elapsed, stream):
        if not self.due(elapsed):
            return None
        packet = next(self.iterator, None)
        if packet is None:
            if self.position != self.source.frames:
                raise ValueError("file input length changed")
            self.ended = True
            self.close()
            return None
        if (
            self.position + packet.frames > self.source.frames
            or not np.isfinite(packet.samples).all()
        ):
            raise ValueError("file input changed or contains non-finite PCM")
        self.position += packet.frames
        return packet.with_samples(
            packet.samples, stream_id=stream.stream_id, epoch_id=stream.epoch_id
        )

    def close(self):
        self.iterator.close()
        self.closed = True
        if self.release is not None:
            self.release()
            self.release = None

    def report(self):
        return {
            "state": "ended" if self.ended else "stopped" if self.closed else "feeding",
            "processed_frames": self.position,
            "total_frames": self.source.frames,
            "sample_rate": self.source.format.sample_rate,
        }

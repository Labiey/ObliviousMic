"""Bounded PCM statistics only: no recordings, files, devices or callback locks."""

from collections import deque
from math import log10, sqrt
from time import monotonic

import numpy as np


class LevelMeter:
    def __init__(self, channels):
        self.channels = channels
        self.blocks = deque(maxlen=64)

    def update(self, samples):
        if not len(samples):
            return
        # Never retain or modify PCM owned by the native callback.
        magnitude = np.abs(samples)
        np.nan_to_num(magnitude, copy=False, nan=0, posinf=1, neginf=1)
        peak = magnitude.max(axis=0)
        energy = np.einsum("ij,ij->j", magnitude, magnitude, dtype=np.float64)
        self.blocks.append((monotonic(), len(samples), peak, energy))

    def report(self, running=True, *, now=None):
        now = monotonic() if now is None else now
        # Snapshot the bounded deque before NumPy operations release the GIL.
        blocks = [b for b in list(self.blocks) if 0 <= now - b[0] <= 0.2] if running else []
        frames = sum(b[1] for b in blocks)
        channels = []
        for index in range(self.channels):
            peak = max((float(b[2][index]) for b in blocks), default=0)
            rms = sqrt(sum(float(b[3][index]) for b in blocks) / frames) if frames else 0
            channels.append(
                {
                    "peak_dbfs": 20 * log10(peak) if peak > 0 else None,
                    "rms_dbfs": 20 * log10(rms) if rms > 0 else None,
                    "clipped": peak >= 1,
                }
            )
        return {"active": bool(blocks), "channels": channels}

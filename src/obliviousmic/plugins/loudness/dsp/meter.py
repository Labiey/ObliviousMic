# Vendored from the owner-supplied standalone module (localtool/loudness_normalizer.zip),
# unmodified logic, adapted only by this provenance header.
"""Ungated causal BS.1770-style rolling loudness, for mono speech control."""

import math

import numpy as np
from scipy import signal


def _k_weighting_sos(sample_rate):
    """RBJ biquads matching pyloudnorm's standard K-weighting approximation."""
    if sample_rate < 8000:
        raise ValueError("sample_rate must be >= 8000 Hz")
    q = 1 / math.sqrt(2)
    a = 10 ** (4.0 / 40.0)
    w = 2 * math.pi * 1500.0 / sample_rate
    c, s, alpha = math.cos(w), math.sin(w), math.sin(w) / (2 * q)
    shelf = np.array(
        [
            a * ((a + 1) + (a - 1) * c + 2 * math.sqrt(a) * alpha),
            -2 * a * ((a - 1) + (a + 1) * c),
            a * ((a + 1) + (a - 1) * c - 2 * math.sqrt(a) * alpha),
            (a + 1) - (a - 1) * c + 2 * math.sqrt(a) * alpha,
            2 * ((a - 1) - (a + 1) * c),
            (a + 1) - (a - 1) * c - 2 * math.sqrt(a) * alpha,
        ],
        dtype=np.float64,
    )
    shelf /= shelf[3]
    w = 2 * math.pi * 38.0 / sample_rate
    c, s, alpha = math.cos(w), math.sin(w), math.sin(w) / (2 * 0.5)
    hp = np.array(
        [(1 + c) / 2, -(1 + c), (1 + c) / 2, 1 + alpha, -2 * c, 1 - alpha], dtype=np.float64
    )
    hp /= hp[3]
    return np.vstack((shelf, hp))


class _EnergyWindow:
    def __init__(self, samples):
        self.ring = np.zeros(samples, dtype=np.float64)
        self.position = 0
        self.count = 0
        self.total = 0.0

    def append(self, squared):
        """Replace expired samples in O(chunk length), regardless of window size."""
        size = len(self.ring)
        if len(squared) >= size:
            self.ring[:] = squared[-size:]
            self.position = 0
            self.count = size
            self.total = float(np.sum(self.ring))
            return
        start = 0
        while start < len(squared):
            take = min(len(squared) - start, size - self.position)
            end = self.position + take
            self.total -= float(np.sum(self.ring[self.position : end]))
            self.ring[self.position : end] = squared[start : start + take]
            self.total += float(np.sum(squared[start : start + take]))
            self.position = end % size
            self.count = min(size, self.count + take)
            start += take
        # Avoid negative tiny residues after long periods of subtraction.
        self.total = max(0.0, self.total)

    @property
    def loudness(self):
        if not self.count or self.total <= 0:
            return float("-inf")
        return -0.691 + 10 * math.log10(self.total / self.count)


class RollingLoudnessMeter:
    """Causal rolling K-weighted mean square, no block gating or buffered audio.

    Uses available samples as denominator during startup. Values are -inf for
    digital silence. These measurements are NOT BS.1770 integrated gated LUFS.
    """

    def __init__(self, sample_rate, momentary_window_ms=400.0, short_term_window_ms=3000.0):
        if isinstance(sample_rate, bool) or not isinstance(sample_rate, int) or sample_rate < 8000:
            raise ValueError("sample_rate must be an integer >= 8000")
        if not all(math.isfinite(x) and x > 0 for x in (momentary_window_ms, short_term_window_ms)):
            raise ValueError("window lengths must be finite and positive")
        self.sample_rate = sample_rate
        self.sos = _k_weighting_sos(sample_rate)
        self.momentary_samples = max(1, round(sample_rate * momentary_window_ms / 1000))
        self.short_term_samples = max(1, round(sample_rate * short_term_window_ms / 1000))
        self.reset()

    def reset(self):
        self.zi = np.zeros((2, 2), dtype=np.float64)
        self._momentary = _EnergyWindow(self.momentary_samples)
        self._short_term = _EnergyWindow(self.short_term_samples)
        self.samples_seen = 0

    def process(self, audio_chunk):
        audio = np.asarray(audio_chunk)
        if audio.ndim != 1 or audio.dtype != np.float32 or not np.all(np.isfinite(audio)):
            raise ValueError("expected finite mono float32 audio")
        if not len(audio):
            return self.momentary_lufs, self.short_term_lufs
        filtered, self.zi = signal.sosfilt(self.sos, audio.astype(np.float64), zi=self.zi)
        squared = np.square(filtered)
        self._momentary.append(squared)
        self._short_term.append(squared)
        self.samples_seen += len(audio)
        return self.momentary_lufs, self.short_term_lufs

    @property
    def momentary_lufs(self):
        return self._momentary.loudness

    @property
    def short_term_lufs(self):
        return self._short_term.loudness

    @property
    def warmup(self):
        return self.samples_seen < self.short_term_samples

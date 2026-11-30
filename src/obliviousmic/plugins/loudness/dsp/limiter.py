# Vendored from the owner-supplied standalone module (localtool/loudness_normalizer.zip),
# unmodified logic, adapted only by this provenance header.
"""Bounded sample-peak limiter. No claim of inter-sample true-peak safety."""

import math

import numpy as np
from scipy import ndimage, signal


class LookaheadLimiter:
    def __init__(
        self, sample_rate, lookahead_ms=0.0, peak_ceiling_dbfs=-1.0, attack_ms=1.0, release_ms=50.0
    ):
        if isinstance(sample_rate, bool) or not isinstance(sample_rate, int) or sample_rate < 8000:
            raise ValueError("sample_rate must be an integer >= 8000")
        if not all(math.isfinite(x) and x >= 0 for x in (lookahead_ms, attack_ms, release_ms)):
            raise ValueError("times must be finite and nonnegative")
        if not math.isfinite(peak_ceiling_dbfs) or peak_ceiling_dbfs > 0:
            raise ValueError("peak_ceiling_dbfs must be finite and <= 0")
        self.sample_rate = sample_rate
        self.delay_samples = round(sample_rate * lookahead_ms / 1000)
        self.ceiling = 10 ** (peak_ceiling_dbfs / 20)
        self.attack_samples = sample_rate * attack_ms / 1000
        self.release_samples = sample_rate * release_ms / 1000
        self.reset()

    def reset(self):
        self._delay = np.zeros(self.delay_samples, dtype=np.float64)
        self._detector = np.zeros(self.delay_samples, dtype=np.float64)
        self._attack_state = 0.0
        self._release_state = 0.0
        self.gain_reduction_db = 0.0
        self.peak_reduction_db = 0.0

    def process(self, audio_chunk):
        x = np.asarray(audio_chunk)
        if x.ndim != 1 or x.dtype != np.float32 or not np.all(np.isfinite(x)):
            raise ValueError("expected finite mono float32 audio")
        if not len(x):
            return x.copy()
        n = self.delay_samples
        x64 = x.astype(np.float64)
        if n:
            delayed_all = np.concatenate((self._delay, x64))
            delayed = delayed_all[: len(x64)]
            self._delay = delayed_all[-n:].copy()
            detected = np.concatenate((self._detector, np.abs(x64)))
            peak = ndimage.maximum_filter1d(
                detected, size=n + 1, origin=n // 2, mode="constant", cval=0.0
            )[n:]
            self._detector = detected[-n:].copy()
        else:
            delayed = x64
            peak = np.abs(x64)
        # Parallel one-pole attack and release filters; max gives quick onset
        # with a longer tail. A final hard ceiling guarantees sample peaks even
        # when a zero-lookahead transient outruns the attack envelope.
        demand = np.maximum(0.0, 20 * np.log10(np.maximum(peak, 1e-30) / self.ceiling))
        attack, self._attack_state = self._smooth(demand, self.attack_samples, self._attack_state)
        release, self._release_state = self._smooth(
            demand, self.release_samples, self._release_state
        )
        smooth_gain = np.power(10.0, -np.maximum(attack, release) / 20)
        hard_gain = np.minimum(1.0, self.ceiling / np.maximum(np.abs(delayed), 1e-30))
        gain = np.minimum(smooth_gain, hard_gain)
        out = np.clip(delayed * gain, -self.ceiling, self.ceiling).astype(np.float32)
        self.gain_reduction_db = float(-20 * math.log10(max(gain[-1], 1e-30)))
        self.peak_reduction_db = float(-20 * math.log10(max(float(np.min(gain)), 1e-30)))
        return out

    @staticmethod
    def _smooth(values, samples, state):
        if samples <= 0:
            return values, float(values[-1])
        a = math.exp(-1.0 / samples)
        output, final = signal.lfilter([1 - a], [1, -a], values, zi=[a * state])
        return output, float(final[0] / a) if a else float(output[-1])

    @property
    def lookahead_delay_ms(self):
        return self.delay_samples * 1000 / self.sample_rate

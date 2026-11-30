# Vendored from the owner-supplied standalone module (localtool/loudness_normalizer.zip),
# unmodified logic, adapted only by this provenance header.
"""Streaming facade; preserves output length for every process call."""

import math

import numpy as np

from .config import LoudnessConfig
from .controller import SpeechAwareGainController
from .limiter import LookaheadLimiter
from .meter import RollingLoudnessMeter


class LoudnessNormalizer:
    def __init__(self, sample_rate, config=None):
        if isinstance(sample_rate, bool) or not isinstance(sample_rate, int) or sample_rate < 8000:
            raise ValueError("sample_rate must be an integer >= 8000")
        self.sample_rate = sample_rate
        self.config = config if config is not None else LoudnessConfig()
        if not isinstance(self.config, LoudnessConfig):
            raise TypeError("config must be a LoudnessConfig")
        self.meter = RollingLoudnessMeter(
            sample_rate, self.config.momentary_window_ms, self.config.short_term_window_ms
        )
        self.controller = SpeechAwareGainController(self.config, sample_rate)
        self.limiter = LookaheadLimiter(
            sample_rate,
            self.config.lookahead_ms,
            self.config.peak_ceiling_dbfs,
            self.config.limiter_attack_ms,
            self.config.limiter_release_ms,
        )
        self.hop = max(1, round(sample_rate * self.config.control_hop_ms / 1000))
        self.reset()

    def reset(self):
        self.meter.reset()
        self.controller.reset()
        self.limiter.reset()
        self.samples_seen = 0
        self._last_rms_dbfs = float("-inf")
        self._last_peak_input = float("-inf")
        self._last_peak_output = float("-inf")

    @staticmethod
    def _peak_dbfs(x):
        peak = float(np.max(np.abs(x))) if len(x) else 0.0
        return 20 * math.log10(peak) if peak > 0 else float("-inf")

    def process(self, audio_chunk):
        x = np.asarray(audio_chunk)
        if x.ndim != 1 or x.dtype != np.float32:
            raise ValueError("audio_chunk must be a mono float32 array")
        if not np.all(np.isfinite(x)) or np.any(np.abs(x) > 1):
            raise ValueError("audio_chunk must contain finite PCM in [-1, 1]")
        if not len(x):
            return x.copy()
        output = np.empty_like(x)
        self._last_peak_input = self._peak_dbfs(x)
        pos = 0
        while pos < len(x):
            offset = self.samples_seen % self.hop
            if offset == 0:
                self.controller.update(
                    self.meter.momentary_lufs,
                    self.meter.short_term_lufs,
                    self._last_rms_dbfs,
                    self.hop,
                )
            count = min(len(x) - pos, self.hop - offset)
            part = x[pos : pos + count]
            decay = (
                not self.controller.speech_active
                and self.config.silence_gain_decay_enabled
                and self.controller.silence_samples
                > round(self.config.silence_hold_ms * self.sample_rate / 1000)
            )
            amplified = self.controller.apply(part, silence_decay=decay)
            output[pos : pos + count] = (
                self.limiter.process(amplified) if self.config.limiter_enabled else amplified
            )
            self.meter.process(part)
            # RMS is accumulated over the control period, even across chunk boundaries.
            energy = float(np.dot(part.astype(np.float64), part.astype(np.float64)))
            if offset == 0:
                self._period_energy = 0.0
            self._period_energy += energy
            self.samples_seen += count
            if self.samples_seen % self.hop == 0:
                rms = math.sqrt(self._period_energy / self.hop)
                self._last_rms_dbfs = 20 * math.log10(rms) if rms > 0 else float("-inf")
            pos += count
        self._last_peak_output = self._peak_dbfs(output)
        return output

    def get_stats(self):
        return {
            "momentary_lufs": self.meter.momentary_lufs,
            "short_term_lufs": self.meter.short_term_lufs,
            "speech_active": self.controller.speech_active,
            "current_gain_db": self.controller.current_gain_db,
            "target_gain_db": self.controller.target_gain_db,
            "input_peak_dbfs": self._last_peak_input,
            "output_peak_dbfs": self._last_peak_output,
            "limiter_gain_reduction_db": (
                self.limiter.gain_reduction_db if self.config.limiter_enabled else 0.0
            ),
            "lookahead_delay_ms": (
                self.limiter.lookahead_delay_ms if self.config.limiter_enabled else 0.0
            ),
            "samples_seen": self.samples_seen,
            "warmup": self.meter.warmup,
            "noise_floor_lufs": self.controller.noise_floor_lufs,
            "peak_mode": "sample_peak",
        }

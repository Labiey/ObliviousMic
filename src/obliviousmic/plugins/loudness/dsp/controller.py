# Vendored from the owner-supplied standalone module (localtool/loudness_normalizer.zip),
# unmodified logic, adapted only by this provenance header.
"""Time-based, speech-gated automatic gain for a fixed internal control grid."""

import math

import numpy as np


class SpeechAwareGainController:
    def __init__(self, config, sample_rate):
        self.config = config
        self.sample_rate = sample_rate
        self.reset()

    def reset(self):
        self.current_gain_db = 0.0
        self.target_gain_db = 0.0
        self.speech_active = False
        self.silence_samples = 0
        self.noise_floor_lufs = -90.0

    def update(self, momentary_lufs, short_term_lufs, input_rms_dbfs, elapsed_samples):
        """Update the target from preceding audio, not from future samples."""
        c = self.config
        threshold = max(c.gate_absolute_lufs, self.noise_floor_lufs + c.gate_margin_lu)
        self.speech_active = not c.gate_enabled or (
            momentary_lufs > threshold and input_rms_dbfs > c.gate_input_dbfs
        )
        if not self.speech_active:
            self.silence_samples += elapsed_samples
            # Track only low-level portions: don't raise floor to the speech level.
            if math.isfinite(momentary_lufs) and momentary_lufs < c.gate_absolute_lufs:
                self.noise_floor_lufs = min(
                    c.gate_absolute_lufs, 0.995 * self.noise_floor_lufs + 0.005 * momentary_lufs
                )
            if c.silence_gain_decay_enabled and self.silence_samples > round(
                c.silence_hold_ms * self.sample_rate / 1000
            ):
                self.target_gain_db = 0.0
            else:
                self.target_gain_db = self.current_gain_db
            return
        self.silence_samples = 0
        if not math.isfinite(short_term_lufs):
            self.target_gain_db = self.current_gain_db
            return
        # The 3 s window determines the normal target; 400 ms can only demand
        # faster reduction for an unexpectedly loud moment.
        reference = max(short_term_lufs, momentary_lufs)
        error = c.target_lufs - reference
        if abs(error - self.current_gain_db) <= c.dead_zone_lu:
            self.target_gain_db = self.current_gain_db
        else:
            self.target_gain_db = float(np.clip(error, c.min_gain_db, c.max_gain_db))

    def apply(self, audio, *, silence_decay=False):
        """Vectorized per-sample dB ramp; handles partial control periods."""
        n = len(audio)
        if n == 0:
            return audio.copy()
        c = self.config
        if silence_decay:
            rate = c.silence_gain_decay_rate_db_per_sec
        else:
            rate = (
                c.gain_up_rate_db_per_sec
                if self.target_gain_db > self.current_gain_db
                else c.gain_down_rate_db_per_sec
            )
        step = rate / self.sample_rate
        end = self.current_gain_db
        if step:
            end = self.current_gain_db + math.copysign(
                min(abs(self.target_gain_db - self.current_gain_db), n * step),
                self.target_gain_db - self.current_gain_db,
            )
        # Use n equal increments; the ramp's endpoint is independent of chunk edges.
        ramp = self.current_gain_db + (end - self.current_gain_db) * (
            np.arange(1, n + 1, dtype=np.float64) / n
        )
        self.current_gain_db = end
        return (audio.astype(np.float64) * np.power(10.0, ramp / 20.0)).astype(np.float32)

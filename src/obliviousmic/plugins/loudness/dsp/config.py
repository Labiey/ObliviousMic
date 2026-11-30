# Vendored from the owner-supplied standalone module (localtool/loudness_normalizer.zip),
# unmodified logic, adapted only by this provenance header.
"""Validated public configuration; all time values are milliseconds."""

import math
from dataclasses import dataclass, fields


@dataclass(frozen=True)
class LoudnessConfig:
    target_lufs: float = -18.0
    momentary_window_ms: float = 400.0
    short_term_window_ms: float = 3000.0
    min_gain_db: float = -6.0
    max_gain_db: float = 12.0
    dead_zone_lu: float = 1.0
    gate_enabled: bool = True
    gate_absolute_lufs: float = -50.0
    gate_margin_lu: float = 10.0
    # Additional instantaneous gate prevents old rolling energy amplifying silence.
    gate_input_dbfs: float = -55.0
    gain_up_rate_db_per_sec: float = 3.0
    gain_down_rate_db_per_sec: float = 15.0
    silence_hold_ms: float = 1000.0
    silence_gain_decay_enabled: bool = True
    silence_gain_decay_rate_db_per_sec: float = 0.5
    limiter_enabled: bool = True
    lookahead_ms: float = 0.0
    peak_ceiling_dbfs: float = -1.0
    limiter_attack_ms: float = 1.0
    limiter_release_ms: float = 50.0
    control_hop_ms: float = 10.0

    def __post_init__(self):
        for field in fields(self):
            value = getattr(self, field.name)
            if field.name in ("gate_enabled", "silence_gain_decay_enabled", "limiter_enabled"):
                if not isinstance(value, bool):
                    raise TypeError(f"{field.name} must be bool")
            elif (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
            ):
                raise ValueError(f"{field.name} must be a finite number")
        positive = ("momentary_window_ms", "short_term_window_ms", "control_hop_ms")
        nonnegative = (
            "dead_zone_lu",
            "gate_margin_lu",
            "gain_up_rate_db_per_sec",
            "gain_down_rate_db_per_sec",
            "silence_hold_ms",
            "silence_gain_decay_rate_db_per_sec",
            "lookahead_ms",
            "limiter_attack_ms",
            "limiter_release_ms",
        )
        for name in positive:
            if getattr(self, name) <= 0:
                raise ValueError(f"{name} must be positive")
        for name in nonnegative:
            if getattr(self, name) < 0:
                raise ValueError(f"{name} must be nonnegative")
        if self.min_gain_db > self.max_gain_db or not self.min_gain_db <= 0 <= self.max_gain_db:
            raise ValueError("gain limits must contain 0 dB")
        if self.peak_ceiling_dbfs > 0:
            raise ValueError("peak ceiling must be <= 0 dBFS")

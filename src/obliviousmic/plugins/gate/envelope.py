"""Frozen gain envelope; no device or old engine dependency."""

from __future__ import annotations

import math

import numpy as np
from numpy.typing import NDArray

ENERGY_EPSILON = 1e-12
FADE_MAX_MS = 1000.0
GAIN_PASS = "pass"
GAIN_SILENCE = "silence"
GAIN_RAMP = "ramp"


class PresenceSwitchError(RuntimeError):
    pass


def frame_energy_db(samples: NDArray[np.float32], *, sample_rate: int) -> float:
    """Per-frame energy in dB, defined exactly as the offline experiments define it.

    ``20 * log10(sqrt(mean(x^2)) + EPSILON)`` computed in float64, identical to
    ``evaluation.presence_identity_stream.frame_energy_db`` for a single frame.  The
    formula is reproduced here rather than imported because ``backend`` must not
    depend on ``evaluation`` (which is not an importable package, only a test path),
    and :mod:`tests.test_presence_switch` pins the two against each other.
    """
    del sample_rate  # frame length is the caller's slice; kept for API symmetry
    values = np.asarray(samples, dtype=np.float64)
    if values.size == 0:
        return float(20.0 * math.log10(ENERGY_EPSILON + ENERGY_EPSILON))
    rms = math.sqrt(float(np.mean(np.square(values))) + ENERGY_EPSILON)
    return float(20.0 * math.log10(rms + ENERGY_EPSILON))


def _fade_samples(duration_ms: float, sample_rate: int) -> int:
    """Whole samples for one fade ramp; ``0`` means "jump straight to the target".

    Rounded, not truncated: a caller who asks for 0.02 ms at 16 kHz (0.32 samples)
    must not silently get the hard switch back, and a caller who asks for 0 ms must
    get exactly zero ramp samples.
    """
    if duration_ms <= 0.0:
        return 0
    return max(1, int(round(duration_ms * sample_rate / 1_000.0)))


def _screen_fade_ms(name: str, value: object) -> float:
    """Validate one fade length; a bad value is a construction error, never a mute.

    Fades are the only place where this stage shapes *how much* of the owner's audio
    survives, so a non-finite, negative, non-numeric or absurd value must not be
    guessed at on the audio thread: it is rejected where the operator can see it.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PresenceSwitchError(
            f"{name} must be a number of milliseconds, got {type(value).__name__}"
        )
    number = float(value)
    if not math.isfinite(number):
        raise PresenceSwitchError(f"{name} must be finite, got {number}")
    if number < 0.0:
        raise PresenceSwitchError(f"{name} must not be negative, got {number}")
    if number > FADE_MAX_MS:
        raise PresenceSwitchError(f"{name} must not exceed {FADE_MAX_MS:g} ms, got {number}")
    return number


class _GainEnvelope:
    """Causal, zero-look-ahead gain schedule driven by the switch's own decisions.

    The envelope owns *no* decision authority: :meth:`plan` is called once per gate
    frame with the decision the gate already made, and returns the per-sample gains to
    apply to that frame.  State is a single current gain plus one linear ramp, so:

    * **no look-ahead** - the ramp starts on the first sample of the frame whose
      decision changed and only consumes that frame and later ones.  Nothing here can
      shorten or lengthen the switch's existing ``hop`` alignment, so the stage's
      algorithmic latency is exactly what it was without a fade.
    * **block-size invariance** - the ramp is advanced by exactly one hop per
      decision, and hop boundaries are fixed by ``frame_hz``, so the emitted sample
      sequence is identical for any input block the engine delivers.
    * **exact steady state** - a completed ramp leaves the gain at *exactly* ``0.0`` or
      ``1.0`` (the interpolation is clamped by construction and the endpoint is
      re-stated), so a long closed stretch emits strict zeros and a long open stretch
      is passed through without a single multiply.
    * **monotone, no overshoot, finite** - one linear segment per decision, always
      between the previous gain and the new target, both in ``[0, 1]``.

    A decision that flips *while a ramp is running* restarts the ramp from the current
    gain towards the new target (the gain cannot teleport, and ignoring the new
    decision would contradict the switch).  The ramp therefore trails the decision, and
    only ever trails it.

    Leak accounting is deliberately conservative and literal: a sample counts as
    *leaked* when the switch decision for its frame was **closed** and the applied gain
    was **strictly above zero**; a sample counts as *attenuated speech* when the
    decision was open and the gain was strictly below one.  The sample that lands
    exactly on the target is not counted (it is at full silence / full level), which
    makes a single clean close leak exactly ``release_ms`` worth of samples.
    """

    __slots__ = (
        "_hop",
        "_sample_rate",
        "_attack_samples",
        "_release_samples",
        "_gain",
        "_ramp_from",
        "_ramp_to",
        "_ramp_total",
        "_ramp_left",
        "_last_open",
        "_transitions",
        "_ramp_events",
        "_leaked_samples",
        "_leak_run",
        "_closed_leak_run",
        "_attenuated_samples",
    )

    def __init__(
        self,
        *,
        hop_samples: int,
        sample_rate: int,
        attack_ms: float,
        release_ms: float,
    ) -> None:
        self._hop = int(hop_samples)
        self._sample_rate = int(sample_rate)
        self._attack_samples = _fade_samples(attack_ms, self._sample_rate)
        self._release_samples = _fade_samples(release_ms, self._sample_rate)
        self.reset()

    # -- configuration -----------------------------------------------------

    @property
    def attack_samples(self) -> int:
        return self._attack_samples

    @property
    def release_samples(self) -> int:
        return self._release_samples

    @property
    def enabled(self) -> bool:
        return self._attack_samples > 0 or self._release_samples > 0

    @property
    def gain(self) -> float:
        """Gain applied to the most recent emitted sample."""
        return self._gain

    # -- counters ----------------------------------------------------------

    @property
    def transitions(self) -> int:
        """Emitted switch-state flips (open<->closed) seen by the envelope."""
        return self._transitions

    @property
    def ramp_events(self) -> int:
        """Number of fades actually started; ``0`` whenever the fade is disabled."""
        return self._ramp_events

    @property
    def leaked_samples(self) -> int:
        """Samples emitted above zero gain while the gate decision was closed."""
        return self._leaked_samples

    @property
    def attenuated_samples(self) -> int:
        """Open-decision samples emitted below unity gain (the fade-in fidelity cost)."""
        return self._attenuated_samples

    @property
    def max_leak_run_samples(self) -> int:
        """Longest single uninterrupted leak, including one still in progress."""
        return max(self._closed_leak_run, self._leak_run)

    # -- lifecycle ---------------------------------------------------------

    def reset(self) -> None:
        # The switch fails open before any evidence exists, so the envelope starts
        # fully open; a fresh stream must never lose its first attack_ms of speech.
        self._gain = 1.0
        self._ramp_from = 1.0
        self._ramp_to = 1.0
        self._ramp_total = 0
        self._ramp_left = 0
        self._last_open: bool | None = None
        self._transitions = 0
        self._ramp_events = 0
        self._leaked_samples = 0
        self._attenuated_samples = 0
        self._leak_run = 0
        self._closed_leak_run = 0

    # -- per-frame planning ------------------------------------------------

    def plan(
        self, gate_open: bool, *, frames: int | None = None
    ) -> tuple[str, NDArray[np.float32] | None]:
        """Return ``(kind, per-sample gains)`` for one hop decided ``gate_open``.

        ``GAIN_PASS``/``GAIN_SILENCE`` carry ``None`` gains and mean "do not touch
        these samples": the caller passes the hop through or substitutes its own zero
        buffer, which is what makes the ``fade_ms == 0`` path sample-identical to the
        historical hard switch.  ``GAIN_RAMP`` returns exactly ``hop_samples`` float32
        gains in ``[0, 1]``. ``frames`` advances only the actual samples in a
        partial packet, so fades also retain their duration at EOS.
        """
        count = self._hop if frames is None else frames
        target = 1.0 if gate_open else 0.0
        if self._last_open is not None and gate_open != self._last_open:
            self._transitions += 1
        self._last_open = gate_open

        if self._ramp_left <= 0:
            if target == self._gain:
                # Steady state: no ramp, no multiply, no allocation on the audio thread.
                if gate_open:
                    return GAIN_PASS, None
                self._end_leak_run()
                return GAIN_SILENCE, None
            total = self._attack_samples if target > self._gain else self._release_samples
            if total <= 0:
                # Fade disabled in this direction: the hard switch, exactly as before.
                self._gain = target
                self._ramp_to = target
                self._end_leak_run()
                return (GAIN_PASS if gate_open else GAIN_SILENCE), None
            self._ramp_from = self._gain
            self._ramp_to = target
            self._ramp_total = total
            self._ramp_left = total
            self._ramp_events += 1

        start = self._ramp_total - self._ramp_left
        positions = np.minimum(
            np.arange(start, start + count, dtype=np.float64), float(self._ramp_total)
        )
        gains = (
            self._ramp_from + (self._ramp_to - self._ramp_from) * (positions / self._ramp_total)
        ).astype(np.float32)
        self._ramp_left -= count
        self._gain = float(gains[-1])
        if self._ramp_left <= 0:
            self._gain = self._ramp_to
        self._account(gains, gate_open=gate_open)
        return GAIN_RAMP, gains

    # -- internals ---------------------------------------------------------

    def _account(self, gains: NDArray[np.float32], *, gate_open: bool) -> None:
        if gate_open:
            self._attenuated_samples += int(np.count_nonzero(gains < 1.0))
            self._end_leak_run()
            return
        leaked = int(np.count_nonzero(gains > 0.0))
        self._leaked_samples += leaked
        if leaked:
            self._leak_run += leaked
        else:
            self._end_leak_run()

    def _end_leak_run(self) -> None:
        if self._leak_run:
            self._closed_leak_run = max(self._closed_leak_run, self._leak_run)
            self._leak_run = 0

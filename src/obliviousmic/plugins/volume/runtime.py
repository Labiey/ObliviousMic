"""Perceptual volume mapping and stereo-linked reuse of the existing limiter."""

from fractions import Fraction
from math import isfinite

import numpy as np

from obliviousmic.graph.primitives import Primitive
from obliviousmic.plugins.declaration import audio, manifest, parameter, settings
from obliviousmic.sdk import FlushResult, Latency, Manifest, ModuleRegistration, PortBundle


class Volume(Primitive):
    MANIFEST = manifest(
        "core.volume", [audio()], [audio()], max_tail_frames=19200, max_flush_calls=1
    )
    MANIFEST["runtime"]["entrypoint"] = "obliviousmic.plugins.volume.runtime:Volume"
    MANIFEST["dependencies"] = ["scipy>=1.10,<2"]
    MANIFEST["installation"] = {"direct": False}
    SCHEMA = settings(
        {
            "volume": parameter(
                "number",
                1.0,
                "hot",
                minimum=0,
                maximum=10,
                format="perceived_volume",
                ui_step=0.01,
                workbench_control="fader",
            ),
            "smoothing_ms": parameter("number", 20, minimum=0, maximum=1000, unit="ms"),
            "limiter_enabled": parameter("boolean", True),
            "lookahead_ms": parameter(
                "number",
                5,
                minimum=0,
                maximum=100,
                unit="ms",
                visible_when={"limiter_enabled": [True]},
            ),
            "peak_ceiling_dbfs": parameter(
                "number",
                -1,
                minimum=-60,
                maximum=0,
                unit="dBFS",
                visible_when={"limiter_enabled": [True]},
            ),
            "limiter_attack_ms": parameter(
                "number",
                1,
                minimum=0,
                maximum=100,
                unit="ms",
                advanced=True,
                visible_when={"limiter_enabled": [True]},
            ),
            "limiter_release_ms": parameter(
                "number",
                50,
                minimum=0,
                maximum=2000,
                unit="ms",
                advanced=True,
                visible_when={"limiter_enabled": [True]},
            ),
        }
    )

    def prepare(self, context, config):
        self.format = context.inputs["audio"]
        if context.outputs["audio"] != self.format:
            raise ValueError("Volume must preserve its input audio format")
        self.limiter = None
        if config["limiter_enabled"]:
            from obliviousmic.plugins.loudness.dsp.limiter import LookaheadLimiter

            self.limiter = LookaheadLimiter(
                self.format.sample_rate,
                config["lookahead_ms"],
                config["peak_ceiling_dbfs"],
                config["limiter_attack_ms"],
                config["limiter_release_ms"],
            )
        self.delay_frames = self.limiter.delay_samples if self.limiter else 0
        self.smoothing_frames = round(self.format.sample_rate * config["smoothing_ms"] / 1000)
        super().prepare(context, config)

    def reset(self, reason):
        if not hasattr(self, "config"):
            return
        self.gain = self.target_gain = self.config["volume"] ** 1.67
        self.ramp_left, self.ramp_step = 0, 0.0
        if self.limiter:
            self.limiter.reset()
        self.delay = np.zeros((self.delay_frames, self.format.channels), np.float32)
        self.last, self.flushed = None, False

    def update_parameters(self, change):
        super().update_parameters(change)
        if "volume" in change:
            self.target_gain = self.config["volume"] ** 1.67
            self.ramp_left = self.smoothing_frames
            self.ramp_step = (self.target_gain - self.gain) / max(1, self.ramp_left)
            if not self.ramp_left:
                self.gain = self.target_gain

    def _gain(self, frames):
        gains = np.full(frames, self.target_gain, np.float64)
        count = min(frames, self.ramp_left)
        if count:
            gains[:count] = self.gain + self.ramp_step * np.arange(1, count + 1)
            self.ramp_left -= count
            self.gain = float(gains[count - 1]) if self.ramp_left else self.target_gain
        return gains.astype(np.float32)[:, None]

    def _limit(self, samples):
        if self.limiter is None:
            return samples
        # Limit the maximum channel peak ONCE and apply its gain to every channel.
        # This preserves channel balance instead of running independent limiters.
        peak = np.max(np.abs(samples), axis=1)
        limited_peak = self.limiter.process(peak)
        if self.delay_frames:
            combined = np.concatenate((self.delay, samples))
            delayed = combined[: len(samples)]
            self.delay = combined[len(samples) :].copy()
        else:
            delayed = samples
        delayed_peak = np.max(np.abs(delayed), axis=1)
        gain = np.divide(
            limited_peak, delayed_peak, out=np.ones_like(limited_peak), where=delayed_peak > 0
        )
        return delayed * gain[:, None]

    def process(self, bundle):
        packets = []
        for packet in bundle.ports.get("audio", ()):
            samples = self._limit(packet.samples * self._gain(packet.frames))
            packets.append(packet.with_samples(samples))
            self.last = packet
        return PortBundle({"audio": tuple(packets)})

    def report_latency(self):
        delay = Fraction(self.delay_frames, self.format.sample_rate)
        return Latency(delay, content_delay_seconds=delay)

    def flush(self):
        if self.flushed:
            return FlushResult()
        self.flushed = True
        if self.last is None or not self.delay_frames:
            return FlushResult()
        tail = self._limit(np.zeros((self.delay_frames, self.format.channels), np.float32))
        packet = self.last.with_samples(
            tail,
            media_start=self.last.media_end,
            sequence=self.last.sequence + 1,
            flags=frozenset({"tail"}),
        )
        return FlushResult(PortBundle.audio(packet))


def registration():
    def validate_settings(config):
        if any(not isfinite(value) for value in config.values()):
            raise ValueError("Volume parameters must be finite")

    return ModuleRegistration(
        Manifest(Volume.MANIFEST), Volume.SCHEMA, Volume, settings_validator=validate_settings
    )

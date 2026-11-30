"""Module API wrapper around the frozen, independently reusable Loudness DSP."""

from __future__ import annotations

import json
from dataclasses import replace
from fractions import Fraction
from importlib.resources import files
from typing import TYPE_CHECKING

import numpy as np

from obliviousmic.sdk import (
    FlushResult,
    Latency,
    Manifest,
    ModuleRegistration,
    PortBundle,
)

if TYPE_CHECKING:
    from .dsp import LoudnessNormalizer


def document(name: str) -> dict:
    return json.loads(files(__package__).joinpath(name).read_text("utf-8"))


def registration() -> ModuleRegistration:
    return ModuleRegistration(
        Manifest(document("obliviousmic.module.json")),
        document("settings.schema.json"),
        LoudnessModule,
    )


class LoudnessModule:
    def __init__(self) -> None:
        self.normalizer: LoudnessNormalizer | None = None
        self._last = None
        self._flushed = False

    def describe(self):
        return document("obliviousmic.module.json")

    def prepare(self, context, settings):
        from .dsp import LoudnessConfig, LoudnessNormalizer

        input_format = context.inputs["audio"]
        if input_format != context.outputs["audio"] or input_format.channels != 1:
            raise ValueError("Loudness preserves its negotiated mono format")
        config = LoudnessConfig(**settings)
        self.normalizer = LoudnessNormalizer(input_format.sample_rate, config)
        self.reset("prepare")

    def start(self, stream):
        self.reset("start")

    def process(self, bundle):
        assert self.normalizer is not None
        packets = []
        for packet in bundle.ports.get("audio", ()):
            samples = self.normalizer.process(packet.samples[:, 0])
            packets.append(packet.with_samples(samples[:, None]))
            self._last = packet
        return PortBundle({"audio": tuple(packets)})

    def update_parameters(self, change):
        assert self.normalizer is not None
        config = replace(self.normalizer.config, **change)
        self.normalizer.config = config
        self.normalizer.controller.config = config

    def report_latency(self):
        assert self.normalizer is not None
        delay = (
            self.normalizer.limiter.delay_samples if self.normalizer.config.limiter_enabled else 0
        )
        value = Fraction(delay, self.normalizer.sample_rate)
        return Latency(value, content_delay_seconds=value)

    def flush(self):
        assert self.normalizer is not None
        if self._flushed:
            return FlushResult()
        self._flushed = True
        delay = (
            self.normalizer.limiter.delay_samples if self.normalizer.config.limiter_enabled else 0
        )
        if delay == 0 or self._last is None:
            return FlushResult()
        # Feed only the declared lookahead, once. The normalizer's DSP stays untouched.
        tail = self.normalizer.process(np.zeros(delay, np.float32))
        packet = self._last.with_samples(
            tail[:, None],
            media_start=self._last.media_end,
            sequence=self._last.sequence + 1,
            flags=frozenset({"tail"}),
        )
        return FlushResult(PortBundle.audio(packet))

    def reset(self, reason):
        if self.normalizer is not None:
            self.normalizer.reset()
        self._last = None
        self._flushed = False

    def stop(self):
        pass

    def dispose(self):
        self.normalizer = None
        self._last = None

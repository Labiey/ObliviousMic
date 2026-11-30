"""SPDX-License-Identifier: Apache-2.0. Minimal process-worker gain DSP."""

import json
from pathlib import Path

from obliviousmic.sdk import FlushResult, Latency, PortBundle


class Gain:
    def __init__(self):
        self.gain = 1

    def describe(self):
        return json.loads(Path(__file__).with_name("obliviousmic.module.json").read_text("utf-8"))

    def prepare(self, context, settings):
        self.gain = settings["gain"]

    def start(self, stream):
        pass

    def process(self, bundle):
        return PortBundle(
            {
                "audio": tuple(
                    p.with_samples(p.samples * self.gain) for p in bundle.ports.get("audio", ())
                )
            }
        )

    def update_parameters(self, change):
        self.gain = change.get("gain", self.gain)

    def report_latency(self):
        return Latency()

    def flush(self):
        return FlushResult()

    def reset(self, reason):
        pass

    def stop(self):
        pass

    def dispose(self):
        pass

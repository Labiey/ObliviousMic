"""Minimal trusted SDK module used for independent graph/adapter contract tests."""

from obliviousmic.package_declaration import package_metadata
from obliviousmic.sdk import FlushResult, Latency, Manifest, ModuleRegistration, PortBundle


def declaration(module_id="test.identity", rates=(16000, 48000), channels=(1, 2), **processing):
    port = {
        "id": "audio",
        "kind": "audio",
        "sample_rates": list(rates),
        "channels": list(channels),
        "sample_format": "f32_interleaved",
    }
    return {
        **package_metadata("module"),
        "module_id": module_id,
        "module_version": "1.0.0",
        "api": {"min": "1.0", "max_exclusive": "2.0"},
        "runtime": {"kind": "python", "entrypoint": "tests.helpers:Identity"},
        "ports": {"inputs": [dict(port)], "outputs": [dict(port)]},
        "processing": {
            "minimum_block_frames": 1,
            "preferred_block_frames": 160,
            "maximum_block_frames": 4096,
            "realtime_capable": True,
            "offline_capable": True,
            "stateful": True,
            "concurrent_process_calls": False,
            "max_tail_frames": 0,
            "max_flush_calls": 2,
            "latency_mode": "fixed",
            **processing,
        },
        "settings_schema": "settings.schema.json",
        "actions_schema": "actions.schema.json",
        "permissions": [],
        "resources": {"model_assets": []},
    }


SETTINGS = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "gain": {"type": "number", "minimum": 0, "maximum": 2, "default": 1, "apply_policy": "hot"},
        "block": {"type": "integer", "minimum": 1, "default": 160, "apply_policy": "reprepare"},
    },
}


class Identity:
    def __init__(self, manifest=None):
        self.manifest = manifest or declaration()
        self.gain = 1
        self.calls = []

    def describe(self):
        return self.manifest

    def prepare(self, context, settings):
        self.gain = settings["gain"]

    def start(self, stream):
        pass

    def process(self, bundle):
        result = []
        for packet in bundle.ports.get("audio", ()):
            self.calls.append(packet.frames)
            result.append(packet.with_samples(packet.samples * self.gain))
        return PortBundle({"audio": tuple(result)})

    def update_parameters(self, change):
        self.gain = change.get("gain", self.gain)

    def report_latency(self):
        return Latency()

    def flush(self):
        return FlushResult()

    def reset(self, reason):
        self.calls.clear()

    def stop(self):
        pass

    def dispose(self):
        pass


def registration(manifest=None, factory=None):
    manifest = manifest or declaration()
    return ModuleRegistration(Manifest(manifest), SETTINGS, factory or (lambda: Identity(manifest)))

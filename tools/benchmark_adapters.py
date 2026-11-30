"""Opt-in, bounded synthetic adapter/DAG probe. No microphone or neural models."""

import argparse
import cProfile
import json
import pstats
import tempfile
from fractions import Fraction
from pathlib import Path
from time import perf_counter

import numpy as np

from obliviousmic.adapters import create_adapter
from obliviousmic.graph.execution import compile_graph, create_runtime
from obliviousmic.plugin_manager import PluginManager
from obliviousmic.sdk import (
    AudioFormat,
    AudioPacket,
    FlushResult,
    Latency,
    Manifest,
    ModuleRegistration,
    ModuleRegistry,
    PortBundle,
    PrepareContext,
    StreamContext,
)


class Gain:
    def __init__(self, manifest):
        self.manifest = manifest

    def describe(self):
        return self.manifest

    def prepare(self, context, settings):
        self.gain = settings["gain"]

    def start(self, stream):
        pass

    def process(self, bundle):
        return PortBundle(
            {"audio": tuple(p.with_samples(p.samples * self.gain) for p in bundle.ports["audio"])}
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


def summary(times):
    return {
        "blocks": len(times),
        "service_ms": dict(
            zip(
                ("p50", "p95", "p99", "max"),
                map(float, [*np.percentile(times, [50, 95, 99]) * 1000, max(times) * 1000]),
                strict=True,
            )
        ),
        "rtf_p95": float(np.percentile(times, 95) / 0.01),
    }


def probe(registry, reg, blocks):
    fmt = AudioFormat(16000)
    p = AudioPacket(np.linspace(-0.2, 0.2, 160, dtype=np.float32).reshape(-1, 1), fmt)
    adapter = create_adapter(reg, "gain")
    try:
        adapter.prepare(PrepareContext("gain", {"audio": fmt}, {"audio": fmt}), {"gain": 0.5})
        adapter.start(StreamContext())
        for _ in range(50):
            adapter.process(PortBundle.audio(p))
        times = []
        for _ in range(blocks):
            start = perf_counter()
            out = adapter.process(PortBundle.audio(p))
            times.append(perf_counter() - start)
        np.testing.assert_array_equal(out.ports["audio"][0].samples, p.samples * 0.5)
        direct = summary(times)
    finally:
        adapter.dispose()
    graph = {
        "graph_schema": 1,
        "graph_id": "probe",
        "revision": 1,
        "execution": "dag",
        "nodes": [
            {"id": "source", "type": "core.source"},
            {"id": "gain", "type": reg.manifest.module_id, "settings": {"gain": 0.5}},
            {"id": "sink", "type": "core.sink"},
        ],
        "edges": [
            {"from": "source.audio", "to": "gain.audio"},
            {"from": "gain.audio", "to": "sink.audio"},
        ],
        "failure_policy": "stop_route",
    }
    with create_runtime(compile_graph(graph, registry, fmt)) as runtime:
        times = []
        profiler = cProfile.Profile()
        for i in range(50):
            runtime.process(p.with_samples(p.samples, media_start=Fraction(i, 100)))
        profiler.enable()
        for i in range(50, blocks + 50):
            start = perf_counter()
            runtime.process(p.with_samples(p.samples, media_start=Fraction(i, 100)))
            times.append(perf_counter() - start)
        profiler.disable()
        runtime.flush()
        stats = pstats.Stats(profiler)
        hotspots = [
            {"function": f"{Path(k[0]).name}:{k[1]}:{k[2]}", "calls": v[1], "cumulative_s": v[3]}
            for k, v in sorted(stats.stats.items(), key=lambda item: item[1][3], reverse=True)[:12]
        ]
        dag = summary(times)
    return {"adapter": direct, "dag": dag, "dag_profile": hotspots}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundles", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--blocks", type=int, default=1000)
    args = parser.parse_args()
    if not 100 <= args.blocks <= 10000:
        parser.error("blocks must be 100..10000")
    with tempfile.TemporaryDirectory(prefix="obmic-benchmark-") as root:
        registry = ModuleRegistry()
        plugins = PluginManager(root, registry)
        for kind in ("native", "process"):
            plugins.install(args.bundles / f"gain-{kind}-1.0.0.zip", trusted=True)
        doc = registry.get("example.gain_process").manifest.document
        doc["module_id"] = "example.gain_python"
        doc["runtime"] = {"kind": "python", "entrypoint": "benchmark:Gain"}
        reg = ModuleRegistration(
            Manifest(doc), registry.get("example.gain_process").settings_schema, lambda: Gain(doc)
        )
        registry.register(reg)
        result = {
            kind: probe(registry, registry.get("example.gain_" + kind), args.blocks)
            for kind in ("python", "native", "process")
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + "\n", "utf-8")
        print(
            json.dumps(
                {k: {"adapter": v["adapter"], "dag": v["dag"]} for k, v in result.items()}, indent=2
            )
        )


if __name__ == "__main__":
    main()

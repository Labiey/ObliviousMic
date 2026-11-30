"""Opt-in bounded realtime-paced stress of Native -> Process -> Loudness + EOS."""

import argparse
import json
import tempfile
import threading
from fractions import Fraction
from pathlib import Path
from time import monotonic, sleep

import numpy as np
import psutil

from obliviousmic.__main__ import builtin_registry
from obliviousmic.graph.execution import compile_graph, create_runtime
from obliviousmic.plugin_manager import PluginManager
from obliviousmic.sdk import AudioFormat, AudioPacket


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bundles", required=True, type=Path)
    parser.add_argument("--seconds", type=int, default=600)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if not 10 <= args.seconds <= 3600:
        parser.error("seconds must be 10..3600")
    process = psutil.Process()
    before_threads = threading.active_count()
    with tempfile.TemporaryDirectory(prefix="obmic-soak-") as root:
        registry = builtin_registry()
        plugins = PluginManager(root, registry)
        for kind in ("native", "process"):
            plugins.install(args.bundles / f"gain-{kind}-1.0.0.zip", trusted=True)
        graph = {
            "graph_schema": 1,
            "graph_id": "soak",
            "revision": 1,
            "execution": "dag",
            "nodes": [
                {"id": "source", "type": "core.source"},
                {"id": "native", "type": "example.gain_native"},
                {"id": "ipc", "type": "example.gain_process"},
                {"id": "loudness", "type": "org.obliviousmic.loudness"},
                {"id": "sink", "type": "core.sink"},
            ],
            "edges": [
                {"from": "source.audio", "to": "native.audio"},
                {"from": "native.audio", "to": "ipc.audio"},
                {"from": "ipc.audio", "to": "loudness.audio"},
                {"from": "loudness.audio", "to": "sink.audio"},
            ],
            "failure_policy": "mute_for_private_route",
        }
        measurements = []
        # Preallocate timing storage before measuring RSS. The harness itself
        # must not grow a Python float list throughout the stability probe.
        elapsed = np.empty(args.seconds * 100, np.float64)
        elapsed.fill(0)
        count = 0
        fmt = AudioFormat(16000)
        pcm = (0.03 * np.sin(np.arange(160, dtype=np.float32) * 0.07)).reshape(-1, 1)
        with create_runtime(compile_graph(graph, registry, fmt), mode="realtime") as runtime:
            started = monotonic()
            deadline = started
            for i in range(args.seconds * 100):
                packet = AudioPacket(pcm, fmt, Fraction(i, 100), sequence=i)
                begin = monotonic()
                outputs = runtime.process(packet)
                elapsed[i] = monotonic() - begin
                for out in outputs:
                    assert out.media_start == Fraction(count, 16000)
                    assert np.isfinite(out.samples).all()
                    count += out.frames
                if i % 6000 == 0:
                    measurements.append(
                        {
                            "seconds": round(monotonic() - started, 2),
                            "rss_bytes": process.memory_info().rss,
                            "threads": threading.active_count(),
                            "worker_rss": sum(
                                p.memory_info().rss for p in process.children(recursive=True)
                            ),
                            "pending_frames": sum(
                                m["pending_frames"] for m in runtime.report()["nodes"]
                            ),
                        }
                    )
                    if i:
                        print(json.dumps(measurements[-1]), flush=True)
                if i and i % 3000 == 0:
                    a = runtime.adapters["native"]
                    runtime.update_parameters(
                        "native",
                        {"gain": 0.8 if a.settings["gain"] == 1 else 1},
                        expected_revision=a.parameter_revision,
                    )
                deadline += 0.01
                sleep(max(0, deadline - monotonic()))
            for out in runtime.flush():
                assert out.media_start == Fraction(count, 16000) and np.isfinite(out.samples).all()
                count += out.frames
            assert count == args.seconds * 16000
            report = runtime.report()
        until = monotonic() + 3
        while threading.active_count() > before_threads and monotonic() < until:
            sleep(0.1)
        result = {
            "duration_seconds": monotonic() - started,
            "frames": count,
            "finite": True,
            "service_ms": dict(
                zip(
                    ("p50", "p95", "p99", "max"),
                    map(float, [*np.percentile(elapsed, [50, 95, 99]) * 1000, max(elapsed) * 1000]),
                    strict=True,
                )
            ),
            "measurements": measurements,
            "threads_before": before_threads,
            "threads_after": threading.active_count(),
            "children_after": len(process.children(recursive=True)),
            "runtime": report,
        }
        assert result["threads_after"] == before_threads and result["children_after"] == 0
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + "\n", "utf-8")
        print("PASS: bounded soak, HOT, ordered EOS and cleanup", flush=True)


if __name__ == "__main__":
    main()

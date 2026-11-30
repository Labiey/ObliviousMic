from fractions import Fraction

import numpy as np

from obliviousmic.__main__ import builtin_registry
from obliviousmic.graph.dag import DAGCompiler
from obliviousmic.graph.dag_runtime import DAGRuntime
from obliviousmic.sdk import AudioFormat, AudioPacket, PortBundle
from tests.graph.test_endpoints import graph


def test_volume_lookahead_is_declared_and_merge_aligns_the_other_branch():
    fmt = AudioFormat(48000, 2)
    definition = graph(
        [
            ("mic", "core.capture"),
            ("volume", "core.volume"),
            ("merge", "core.merge"),
            ("out", "core.device_sink"),
        ],
        [
            ("mic.audio", "volume.audio"),
            ("volume.audio", "merge.in1"),
            ("mic.audio", "merge.in2"),
            ("merge.audio", "out.audio"),
        ],
    )
    plan = DAGCompiler(builtin_registry()).compile(definition, {"mic": fmt})
    assert all(
        f == fmt
        for node in plan.nodes
        for f in [*node.formats("inputs").values(), *node.formats("outputs").values()]
    )
    samples = np.tile(np.array([0.1, -0.2], np.float32), (5001, 1))
    output = []
    with DAGRuntime(plan) as runtime:
        for start in range(0, len(samples), 257):
            packet = AudioPacket(samples[start : start + 257], fmt, Fraction(start, 48000))
            for bundle in runtime.process_endpoints({"mic": PortBundle.audio(packet)}).values():
                output.extend(bundle.ports.get("audio", ()))
        for bundle in runtime.flush_endpoints().values():
            output.extend(bundle.ports.get("audio", ()))
    pcm = np.concatenate([p.samples for p in output])
    assert len(pcm) == len(samples) + 240
    np.testing.assert_allclose(pcm[:240], 0, atol=1e-7)
    np.testing.assert_allclose(pcm[240:], samples, atol=1e-7)

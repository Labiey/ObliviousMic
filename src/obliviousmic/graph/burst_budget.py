"""Keep declared burst durations invariant across sample-rate conversions."""

import json
from fractions import Fraction
from math import ceil

from obliviousmic.sdk import PublicModuleError

MAX_AUDIO_QUEUE_BYTES = 128 * 1024 * 1024


def timeline_edges(edges):
    """Use generated inputs as timing sources only when no continuous input exists."""
    return [edge for edge in edges if not edge.overlay] or edges


def burst_durations(plan):
    durations = dict.fromkeys(plan.sources, Fraction(0))
    for node in plan.nodes:
        inputs = [e for e in plan.edges if e.target == node.node_id]
        upstream = max(
            (durations[e.source] for e in timeline_edges(inputs)),
            default=Fraction(0),
        )
        if inputs and all(e.overlay for e in inputs):
            rate = node.formats("outputs")["audio"].sample_rate
            frames = json.loads(node.settings_json)["max_hold_frames"]
            upstream = max(upstream, Fraction(frames, rate))
        declared = max(
            (
                Fraction(
                    node.registration.manifest.processing.get("maximum_output_frames", 0),
                    fmt.sample_rate,
                )
                for fmt in node.formats("outputs").values()
            ),
            default=Fraction(0),
        )
        durations[node.node_id] = max(upstream, declared)
    for key in plan.sinks:
        durations[key] = max(
            (durations[e.source] for e in plan.edges if e.target == key), default=Fraction(0)
        )
    return durations


def frame_budget(duration, fmt, minimum):
    frames = max(minimum, ceil(duration * fmt.sample_rate))
    if frames * fmt.channels * 4 > MAX_AUDIO_QUEUE_BYTES:
        raise PublicModuleError("audio_burst_memory_budget_exceeded")
    return frames

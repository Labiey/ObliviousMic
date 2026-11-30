"""Replay physical sample clocks through the named-endpoint host and measure PCM markers."""

import argparse
import csv
import hashlib
import json
import platform
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass
from heapq import merge
from itertools import groupby
from pathlib import Path
from threading import Condition
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import soxr

from obliviousmic.endpoint_devices import EndpointDeviceHost
from obliviousmic.sdk import AudioFormat
from obliviousmic.transactions import TransactionManager
from tests.graph.test_endpoints import graph, registry
from tests.web.test_endpoint_devices import Backend

SEED = 20261126
RATE = 48_000
NANOSECONDS = 1_000_000_000
CHIRP_SECONDS = 0.004
CHIRP_AMPLITUDE = 0.7
CHIRP_START_HZ, CHIRP_END_HZ = 900, 4200
DELIVERY_SECONDS = 0.004
DROP_MARKER = 8.005
STARTUP_SECONDS = 0.4
SEARCH_RADIUS = 0.065
PLAYBACK_SEARCH_DELAY = 0.15
MIN_MATCH_GAIN = 0.15
MIN_MATCH_CORRELATION = 0.85
MAX_ALIGNMENT_MS = 1.0
MAX_DRIFT_PPM = 5.0
RECOVERY_MARKERS = 3
STAGES = ("input", "pre_merge", "mixed", "playback")


@dataclass(frozen=True)
class Source:
    rate: int = RATE
    start_s: float = 0.0
    ppm: float = 0.0
    jitter_ms: float = 0.0

    @property
    def scale(self):
        return 1 + self.ppm / 1_000_000

    @property
    def actual_rate(self):
        return self.rate * self.scale

    @property
    def block(self):
        return self.rate // 100

    def physical_time(self, frame):
        return self.start_s + frame / self.actual_rate


@dataclass(frozen=True)
class Scenario:
    name: str
    b: Source = Source()
    seconds: int = 16
    drop: bool = False


SCENARIOS = (
    Scenario("baseline"),
    Scenario("offset", Source(start_s=0.012)),
    Scenario("rates", Source(rate=44_100)),
    Scenario("drift_plus", Source(ppm=100), seconds=192),
    Scenario("drift_minus", Source(ppm=-100), seconds=192),
    Scenario("jitter", Source(jitter_ms=3)),
    Scenario("drop", drop=True),
    Scenario(
        "combined", Source(rate=44_100, start_s=0.012, ppm=100, jitter_ms=3), seconds=192, drop=True
    ),
)


def truth_events(seconds):
    rng = np.random.default_rng(SEED)
    events = [0.080, 0.260, DROP_MARKER]
    timestamp = 0.55
    while timestamp < seconds - 0.45:
        if abs(timestamp - DROP_MARKER) >= 0.24:
            events.append(timestamp)
        timestamp += rng.uniform(0.42, 0.82)
    return np.array(sorted(events))


def chirp(relative_seconds):
    offset = relative_seconds + CHIRP_SECONDS / 2
    edge = (CHIRP_END_HZ - CHIRP_START_HZ) / CHIRP_SECONDS
    envelope = np.sin(np.pi * offset / CHIRP_SECONDS) ** 2
    phase = 2 * np.pi * (CHIRP_START_HZ * offset + edge * offset**2 / 2)
    return CHIRP_AMPLITUDE * np.where(
        (0 <= offset) & (offset <= CHIRP_SECONDS), envelope * np.sin(phase), 0
    )


def synthesize(source, seconds, truth):
    # Sample a common continuous-time signal on the *physical* device grid.
    blocks = int((seconds - source.start_s) * source.actual_rate / source.block)
    waveform = np.zeros(blocks * source.block, dtype=np.float32)
    for timestamp in truth:
        center = (timestamp - source.start_s) * source.actual_rate
        radius = CHIRP_SECONDS * source.actual_rate / 2
        frames = np.arange(
            max(0, int(center - radius)), min(len(waveform), int(center + radius) + 2)
        )
        waveform[frames] = chirp((frames - center) / source.actual_rate)
    return waveform


def locate(pcm, rate, truth, *, search_delay=0.0, missing_block=None):
    """Matched-filter marker centers, with sub-frame interpolation and no time correction."""
    half = round(CHIRP_SECONDS * rate / 2)
    template = chirp(np.arange(-half, half + 1) / rate).astype(np.float32)
    energy = float(np.dot(template, template))
    positions = np.full(len(truth), np.nan)
    for index, timestamp in enumerate(truth):
        origin = (timestamp + search_delay) * rate
        left = max(half, int(origin - SEARCH_RADIUS * rate))
        right = min(len(pcm) - half - 1, int(origin + SEARCH_RADIUS * rate))
        if left > right:
            continue
        scores = np.correlate(pcm[left - half : right + half + 1], template, mode="valid")
        if missing_block is not None:
            start, end = missing_block
            # A dropped callback supplied no waveform. Exclude matching windows
            # that would read any samples of that interval in the reference array.
            centers = np.arange(left, right + 1)
            scores[(centers + half >= start) & (centers - half < end)] = -np.inf
        peak = int(np.argmax(scores))
        if scores[peak] < MIN_MATCH_GAIN * energy:
            continue
        center = left + peak
        window = pcm[center - half : center + half + 1]
        correlation = scores[peak] / np.sqrt(energy * np.dot(window, window))
        if correlation < MIN_MATCH_CORRELATION:
            continue
        fraction = 0.0
        if 0 < peak < len(scores) - 1 and np.isfinite(scores[peak - 1 : peak + 2]).all():
            previous, value, following = scores[peak - 1 : peak + 2]
            curvature = 2 * (previous - 2 * value + following)
            if curvature:
                fraction = float((previous - following) / curvature)
        positions[index] = (center + fraction) / rate
    return positions


def fit_difference(truth, difference):
    if len(truth) < 3:
        return None, None
    slope, intercept = np.polyfit(truth, difference, 1)
    return round(float(slope) * 1e6, 6), round(float(intercept) * 1000, 6)


def fixture_self_check():
    """Recover intentional start offsets and frequency error before importing any graph data."""
    truth = truth_events(192)
    a = Source()
    observed_a = locate(synthesize(a, 192, truth), a.rate, truth)
    results, rows = [], []
    for injected_ppm in (100, -100):
        b = Source(rate=44_100, start_s=0.012, ppm=injected_ppm)
        observed_b = locate(synthesize(b, 192, truth), b.rate, truth)
        difference = observed_b - observed_a
        drift, intercept = fit_difference(truth, difference)
        expected = (truth - b.start_s) * b.scale - truth
        max_fit_error_ms = float(np.max(np.abs(difference - expected))) * 1000
        name = f"fixture_{injected_ppm:+d}ppm"
        passed = (
            np.isfinite(difference).all()
            and abs(drift - injected_ppm) <= 0.5
            and abs(intercept + b.start_s * b.scale * 1000) <= 0.05
            and max_fit_error_ms <= 0.05
        )
        results.append(
            {
                "name": name,
                "status": "pass" if passed else "fail",
                "seconds": 192,
                "source_b": asdict(b),
                "pairs": int(np.isfinite(difference).sum()),
                "events": len(truth),
                "drift_ppm": drift,
                "intercept_ms": intercept,
                "max_error_vs_injected_ms": round(max_fit_error_ms, 6)
                if np.isfinite(max_fit_error_ms)
                else None,
            }
        )
        rows.extend(event_rows(name, truth, (a, b), {"input": (observed_a, observed_b)}, None))
    return results, rows


class VirtualWake:
    """Advance a waiting production worker on a virtual Event signal or timeout."""

    def __init__(self, stop):
        self.stop = stop
        self.now_ns = 0
        self.deadline = 0
        self.entered = self.released = 0
        self.pending = False
        self.condition = Condition()

    def monotonic(self):
        return self.now_ns / NANOSECONDS

    def set(self):
        with self.condition:
            self.pending = True
            self.condition.notify_all()

    def clear(self):
        with self.condition:
            self.pending = False

    def wait(self, timeout):
        with self.condition:
            self.deadline = self.now_ns + round(timeout * NANOSECONDS)
            self.entered += 1
            self.condition.notify_all()
            self.condition.wait_for(lambda: self.released == self.entered or self.stop.is_set())
            return self.pending

    def wait_for_worker(self):
        if not self.condition.wait_for(
            lambda: self.entered > self.released or self.stop.is_set(), timeout=10
        ):
            raise TimeoutError(
                "endpoint worker did not return to wait within 10 wall-clock seconds"
            )

    def step(self):
        with self.condition:
            self.released = self.entered
            self.condition.notify_all()
            self.wait_for_worker()


class Trace:
    def __init__(self, frames, channels):
        self.pcm = np.empty((frames, channels), dtype=np.float32)
        self.frames = 0

    def record(self, start, samples):
        end = start + len(samples)
        if start != self.frames or end > len(self.pcm):
            raise ValueError(f"trace cannot append frames {start}:{end} after {self.frames}")
        self.pcm[start:end] = samples
        self.frames = end

    def packet(self, packet, samples):
        position = packet.media_start * RATE
        if position.denominator != 1 or packet.format.sample_rate != RATE:
            raise ValueError("expected a packet on the negotiated 48 kHz frame grid")
        self.record(int(position), samples)

    def channel(self, index):
        return self.pcm[: self.frames, index]


def arrivals(source, pcm, lane):
    frames = np.arange(0, len(pcm), source.block)
    rng = np.random.default_rng(SEED + 1 + lane)
    jitter = rng.uniform(-source.jitter_ms / 1000, source.jitter_ms / 1000, len(frames))
    times = source.physical_time(frames + source.block) + DELIVERY_SECONDS + jitter
    ticks = np.round(times * NANOSECONDS).astype(np.int64)
    if np.any(np.diff(ticks) <= 0):
        raise ValueError("arrival jitter reordered callbacks on one device")
    return list(zip(ticks.tolist(), [lane] * len(frames), frames.tolist(), strict=True)), jitter


def injected_times(source, frame, now_s):
    # A device clock has units of nominal seconds, but it advances by `scale`
    # per physical second. Both simulated clocks happen to read zero at t=0.
    return SimpleNamespace(
        inputBufferAdcTime=source.physical_time(frame) * source.scale,
        currentTime=now_s * source.scale,
    )


def make_session(root, scenario):
    document = graph(
        [
            ("a", "core.capture"),
            ("b", "core.capture"),
            ("mix", "core.merge"),
            ("out", "core.device_sink"),
        ],
        [("a.audio", "mix.in1"), ("b.audio", "mix.in2"), ("mix.audio", "out.audio")],
    )
    manager = TransactionManager(registry(), root=root, probe_frames=480)
    try:
        tx = manager.stage(
            document,
            expected_revision=0,
            input_formats={"a": AudioFormat(RATE, 2), "b": AudioFormat(scenario.b.rate, 2)},
            output_formats={"out": AudioFormat(RATE, 2)},
        )
        if tx.state != "READY":
            raise RuntimeError(f"graph stage: {tx.state}, {tx.error}")
        manager.request_commit(tx.id, idle=True)
        if tx.state != "COMMITTED":
            raise RuntimeError(f"graph commit: {tx.state}, {tx.error}")
        host = EndpointDeviceHost(manager, backend=Backend())
        host.wake = VirtualWake(host.stop_event)
        return host, manager
    except Exception:
        manager.close()
        raise


def observe_packets(host, pre_merge, mixed, drop):
    runtime = host.manager.active
    deliver = runtime._deliver
    accept = host._accept_results

    def traced_deliver(edge, packets):
        if edge.target == "mix":
            lane = ("in1", "in2").index(edge.target_port)
            for packet in packets:
                pre_merge[lane].packet(packet, packet.samples[:, lane : lane + 1])
        deliver(edge, packets)

    def traced_accept(result):
        if (bundle := result.get("out")) is not None:
            for packet in bundle.ports["audio"]:
                mixed.packet(packet, packet.samples)
            if drop is not None and "flow_resume_s" not in drop:
                now = host.wake.monotonic()
                if now >= drop["next_callback"]["arrival_s"]:
                    drop["flow_resume_s"] = now
        accept(result)

    return (
        patch.object(runtime, "_deliver", new=traced_deliver),
        patch.object(host, "_accept_results", new=traced_accept),
    )


def replay(host, sources, waveforms, schedules, playback_trace, omitted_frame, seconds):
    wake = host.wake
    capture = [host.inputs[name]["stream"].options["callback"] for name in ("a", "b")]
    playback = host.outputs["out"]["stream"].options["callback"]
    capture_buffers = [np.zeros((source.block, 2), np.float32) for source in sources]
    out = np.empty((RATE // 100, 2), np.float32)
    playback_events = ((tick * 10_000_000, 2, tick * len(out)) for tick in range(seconds * 100))
    for moment, callbacks in groupby(merge(*schedules, playback_events), key=lambda item: item[0]):
        while wake.deadline < moment and not host.stop_event.is_set():
            wake.now_ns = wake.deadline
            wake.step()
        if host.stop_event.is_set():
            break
        wake.now_ns = moment
        play_frame = None
        for _, lane, frame in callbacks:
            if lane == 2:
                play_frame = frame
                continue
            if lane == 1 and frame == omitted_frame:
                continue
            source, target = sources[lane], capture_buffers[lane]
            target[:, lane] = waveforms[lane][frame : frame + source.block]
            flagged = (
                lane == 1 and omitted_frame is not None and frame == omitted_frame + source.block
            )
            capture[lane](
                target, source.block, injected_times(source, frame, wake.monotonic()), flagged
            )
        if not host.stop_event.is_set() and (wake.pending or wake.deadline <= moment):
            wake.step()
            while wake.pending and not host.stop_event.is_set():
                wake.step()
        if play_frame is not None:
            now = wake.monotonic()
            playback(
                out, len(out), SimpleNamespace(outputBufferDacTime=now, currentTime=now), False
            )
            playback_trace.record(play_frame, out)


def callback_record(source, event):
    tick, _, frame = event
    now = tick / NANOSECONDS
    stamp = injected_times(source, frame, now)
    return {
        "hardware_frame": frame,
        "physical_first_frame_s": source.physical_time(frame),
        "adc_s": stamp.inputBufferAdcTime,
        "arrival_s": now,
        "device_current_s": stamp.currentTime,
    }


def run_scenario(scenario):
    truth = truth_events(scenario.seconds)
    sources = Source(), scenario.b
    waveforms = [synthesize(source, scenario.seconds, truth) for source in sources]
    plans = [
        arrivals(source, pcm, lane)
        for lane, (source, pcm) in enumerate(zip(sources, waveforms, strict=True))
    ]
    schedules, jitters = zip(*plans, strict=True)
    omitted_frame = None
    drop = None
    if scenario.drop:
        source = scenario.b
        block_index = int((DROP_MARKER - source.start_s) * source.actual_rate / source.block)
        omitted = schedules[1][block_index]
        omitted_frame = omitted[2]
        start, end = (
            source.physical_time(omitted_frame),
            source.physical_time(omitted_frame + source.block),
        )
        if start > DROP_MARKER - CHIRP_SECONDS / 2 or end < DROP_MARKER + CHIRP_SECONDS / 2:
            raise ValueError("loss fixture must omit an entire marker waveform")
        drop = {
            "frames": source.block,
            "physical_start_s": start,
            "physical_end_s": end,
            "previous_callback": callback_record(source, schedules[1][block_index - 1]),
            "omitted_callback": callback_record(source, omitted),
            "next_callback": callback_record(source, schedules[1][block_index + 1]),
        }
    # Only two channels of analytically generated PCM. It stays in memory.
    capacity = (scenario.seconds + 1) * RATE
    pre_merge = [Trace(capacity, 1) for _ in sources]
    mixed, played = Trace(capacity, 2), Trace(capacity, 2)
    with tempfile.TemporaryDirectory(prefix="obmic-timing-") as temporary:
        host, manager = make_session(Path(temporary), scenario)
        try:
            with patch("obliviousmic.endpoint_devices.monotonic", new=host.wake.monotonic):
                host.start({"inputs": {"a": 1, "b": 2}, "outputs": {"out": 3}})
                edge_stages = {
                    f"{edge.source}.{edge.source_port}->{edge.target}.{edge.target_port}": [
                        stage.kind for stage in edge.stages
                    ]
                    for edge in manager.compiled.edges
                }
                with host.wake.condition:
                    host.wake.wait_for_worker()
                trace_delivery, trace_output = observe_packets(host, pre_merge, mixed, drop)
                with trace_delivery, trace_output:
                    replay(
                        host, sources, waveforms, schedules, played, omitted_frame, scenario.seconds
                    )
                report = host.report()
        finally:
            host.stop()
            manager.close()

    missing_block = None if drop is None else (omitted_frame, omitted_frame + drop["frames"])
    times = {
        "input": (
            locate(waveforms[0], RATE, truth),
            locate(waveforms[1], scenario.b.rate, truth, missing_block=missing_block),
        ),
        "pre_merge": tuple(locate(trace.channel(0), RATE, truth) for trace in pre_merge),
        "mixed": tuple(locate(mixed.channel(lane), RATE, truth) for lane in range(2)),
        "playback": tuple(
            locate(played.channel(lane), RATE, truth, search_delay=PLAYBACK_SEARCH_DELAY)
            for lane in range(2)
        ),
    }
    result = summarize(scenario, truth, times, drop, report)
    result["edge_stages"] = edge_stages
    result["clock_inputs"] = {
        label: {
            **asdict(source),
            "block_frames": source.block,
            "generated_frames": len(pcm),
            "jitter_min_ms": float(jitter.min()) * 1000,
            "jitter_max_ms": float(jitter.max()) * 1000,
            "first": callback_record(source, schedule[0]),
            "last": callback_record(source, schedule[-1]),
        }
        for label, source, pcm, schedule, jitter in zip(
            ("a", "b"), sources, waveforms, schedules, jitters, strict=True
        )
    }
    return result, event_rows(scenario.name, truth, sources, times, drop)


def metric_slice(truth, a, b, expected_missing, *, fit_after_s):
    valid = np.isfinite(a) & np.isfinite(b)
    difference = b - a
    errors_ms = difference[valid] * 1000
    fitting = valid & (truth >= fit_after_s)
    fitting_times = truth[fitting]
    drift, _ = fit_difference(fitting_times, difference[fitting])
    return {
        "markers": len(truth),
        "pairs": int(valid.sum()),
        "missing_a": int(np.isnan(a).sum()),
        "missing_b": int(np.isnan(b).sum()),
        "unexpected_missing_b": int((np.isnan(b) & ~expected_missing).sum()),
        "detected_omitted_b": int((np.isfinite(b) & expected_missing).sum()),
        "first_signed_ms": round(float(errors_ms[0]), 6) if len(errors_ms) else None,
        "median_signed_ms": round(float(np.median(errors_ms)), 6) if len(errors_ms) else None,
        "last_signed_ms": round(float(errors_ms[-1]), 6) if len(errors_ms) else None,
        "p95_abs_ms": round(float(np.percentile(np.abs(errors_ms), 95)), 6)
        if len(errors_ms)
        else None,
        "max_abs_ms": round(float(np.max(np.abs(errors_ms))), 6) if len(errors_ms) else None,
        "residual_drift_ppm": drift,
        "fit_pairs": len(fitting_times),
        "fit_span_s": round(float(fitting_times[-1] - fitting_times[0]), 6)
        if len(fitting_times) >= 3
        else None,
    }


def measure_recovery(drop, truth, times):
    end = drop["physical_end_s"]
    eligible = truth >= end
    for stage in ("pre_merge", "mixed", "playback"):
        a, b = times[stage]
        eligible &= np.abs(b - a) * 1000 <= MAX_ALIGNMENT_MS
    consecutive = 0
    for timestamp, within_limit in zip(truth, eligible, strict=True):
        consecutive = consecutive + 1 if within_limit else 0
        if consecutive == RECOVERY_MARKERS:
            return float(timestamp - end)
    return None


def summarize(scenario, truth, times, drop, host_report):
    is_startup = truth < STARTUP_SECONDS
    expected_missing = (truth == DROP_MARKER) & scenario.drop
    fit_after = drop["physical_end_s"] if drop is not None else STARTUP_SECONDS
    metrics = {}
    for stage, (a, b) in times.items():
        metrics[stage] = {
            "startup": metric_slice(
                truth[is_startup],
                a[is_startup],
                b[is_startup],
                expected_missing[is_startup],
                fit_after_s=fit_after,
            ),
            "steady": metric_slice(
                truth[~is_startup],
                a[~is_startup],
                b[~is_startup],
                expected_missing[~is_startup],
                fit_after_s=fit_after,
            ),
        }
    failures = []
    if host_report["state"] != "running":
        failures.append(f"host_error: {host_report['error']}")
    for stage, phases in metrics.items():
        for label, values in phases.items():
            if (
                values["missing_a"]
                or values["unexpected_missing_b"]
                or values["detected_omitted_b"]
            ):
                failures.append(f"{stage}.{label}: marker mismatch")
            if stage == "input":
                continue
            maximum = values["max_abs_ms"]
            if maximum is None or maximum > MAX_ALIGNMENT_MS:
                failures.append(f"{stage}.{label}: absolute offset exceeds {MAX_ALIGNMENT_MS} ms")
        drift = phases["steady"]["residual_drift_ppm"]
        if stage != "input" and (drift is None or abs(drift) > MAX_DRIFT_PPM):
            failures.append(f"{stage}.steady: drift exceeds {MAX_DRIFT_PPM} ppm")
    if drop is not None:
        resumed = drop.get("flow_resume_s")
        missed = drop["omitted_callback"]["arrival_s"]
        drop["flow_resume_after_missed_callback_ms"] = (
            (resumed - missed) * 1000 if resumed else None
        )
        drop["alignment_recovery_s"] = measure_recovery(drop, truth, times)
        playback_pairs = np.isfinite(times["playback"][0]) & np.isfinite(times["playback"][1])
        post_loss = truth[playback_pairs & (truth >= drop["physical_end_s"])]
        drop["observed_after_loss_s"] = (
            float(post_loss[-1] - drop["physical_end_s"]) if len(post_loss) else None
        )
        if drop["alignment_recovery_s"] is None:
            failures.append("alignment did not recover within the observed post-loss markers")
    return {
        **asdict(scenario),
        "status": "fail" if failures else "pass",
        "failures": failures,
        "metrics": metrics,
        "drop_event": drop,
        "host": {
            "state": host_report["state"],
            "failure": host_report["failure"],
            "iterations": host_report["worker"]["iterations"],
            "inputs": host_report["inputs"],
            "output": host_report["outputs"]["out"],
        },
    }


def seconds_cell(value):
    return f"{value:.9f}" if np.isfinite(value) else ""


def event_rows(name, truth, sources, times, drop):
    for index, timestamp in enumerate(truth):
        row = {
            "case": name,
            "event": index + 1,
            "physical_s": seconds_cell(timestamp),
            "phase": "startup" if timestamp < STARTUP_SECONDS else "steady",
            "omitted_b": int(drop is not None and timestamp == DROP_MARKER),
        }
        for label, source in zip(("a", "b"), sources, strict=True):
            row[f"expected_input_{label}_s"] = seconds_cell(
                (timestamp - source.start_s) * source.scale
            )
        for stage in STAGES:
            if stage in times:
                a, b = times[stage]
                row[f"{stage}_a_s"] = seconds_cell(a[index])
                row[f"{stage}_b_s"] = seconds_cell(b[index])
        yield row


def git(*arguments):
    return subprocess.check_output(["git", *arguments], text=True).strip()


def write_results(folder, fixtures, results, rows):
    fields = [
        "case",
        "event",
        "physical_s",
        "phase",
        "omitted_b",
        "expected_input_a_s",
        "expected_input_b_s",
    ]
    fields += [f"{stage}_{lane}_s" for stage in STAGES for lane in ("a", "b")]
    with (folder / "events.csv").open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    summary = {
        "source_branch": git("rev-parse", "--abbrev-ref", "HEAD"),
        "source_commit": git("rev-parse", "HEAD"),
        "source_tags": git("tag", "--points-at", "HEAD").splitlines(),
        "source_tree": git("rev-parse", "HEAD:src"),
        "source_dirty": subprocess.run(
            ["git", "diff", "--quiet", "HEAD", "--", "src"], check=False
        ).returncode
        != 0,
        "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "event_csv_sha256": hashlib.sha256((folder / "events.csv").read_bytes()).hexdigest(),
        "environment": {
            "platform": platform.platform(),
            "machine": platform.machine(),
            "python": platform.python_version(),
            "numpy": np.__version__,
            "soxr": soxr.__version__,
        },
        "configuration": {
            "seed": SEED,
            "chirp_seconds": CHIRP_SECONDS,
            "chirp_amplitude": CHIRP_AMPLITUDE,
            "chirp_start_hz": CHIRP_START_HZ,
            "chirp_end_hz": CHIRP_END_HZ,
            "drop_marker_s": DROP_MARKER,
            "callback_transport_base_s": DELIVERY_SECONDS,
            "playback_rate": RATE,
            "playback_block_frames": RATE // 100,
            "startup_s": STARTUP_SECONDS,
            "search_radius_s": SEARCH_RADIUS,
            "playback_search_center_delay_s": PLAYBACK_SEARCH_DELAY,
            "min_match_gain": MIN_MATCH_GAIN,
            "min_match_correlation": MIN_MATCH_CORRELATION,
            "max_alignment_ms": MAX_ALIGNMENT_MS,
            "max_drift_ppm": MAX_DRIFT_PPM,
            "recovery_consecutive_markers": RECOVERY_MARKERS,
        },
        "fixtures": fixtures,
        "scenarios": results,
    }
    (folder / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="new directory for CSV and JSON")
    parser.add_argument("--case", choices=[s.name for s in SCENARIOS], action="append")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    fixtures, rows = fixture_self_check()
    for item in fixtures:
        print(f"{item['name']}: {item['status']}", flush=True)
    results = []
    for scenario in SCENARIOS:
        if args.case is not None and scenario.name not in args.case:
            continue
        if any(item["status"] != "pass" for item in fixtures):
            results.append(
                {**asdict(scenario), "status": "blocked", "error": "fixture self-check failed"}
            )
            continue
        print(f"{scenario.name}: replaying {scenario.seconds} virtual seconds", flush=True)
        try:
            result, observations = run_scenario(scenario)
        except Exception as error:
            result = {
                **asdict(scenario),
                "status": "blocked",
                "error": f"{type(error).__name__}: {error}",
            }
        else:
            rows.extend(observations)
        print(f"{scenario.name}: {result['status']} {result.get('error', '')}", flush=True)
        results.append(result)
    write_results(args.output, fixtures, results, rows)
    # Report-only criteria may fail by design. Nonzero means a measurement was blocked.
    return int(any(item["status"] == "blocked" for item in results))


if __name__ == "__main__":
    sys.exit(main())

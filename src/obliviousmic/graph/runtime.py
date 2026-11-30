"""A synchronous graph worker with ordered, bounded EOS draining.

This API is shared by offline and realtime workers. It must not run inside a
device callback. P2 deliberately has no parallel branch scheduler or graph swaps.
"""

from __future__ import annotations

from collections import deque
from fractions import Fraction
from threading import RLock
from time import perf_counter

import numpy as np

from obliviousmic.adapters import State, create_adapter
from obliviousmic.diagnostics import RuntimeFault
from obliviousmic.sdk import AudioPacket, PortBundle, PrepareContext, StreamContext

from .compiler import CompiledGraph
from .system_nodes import ChannelMapper, ChunkAdapter, Resampler


class GraphRuntimeError(RuntimeError):
    pass


class ModuleStage:
    def __init__(self, stage, mode, capabilities=None):
        assert stage.registration is not None
        self.stage = stage
        self.adapter = create_adapter(stage.registration, stage.node_id)
        try:
            self.adapter.prepare(
                PrepareContext(
                    stage.node_id,
                    {stage.input_port: stage.input_format},
                    {stage.output_port: stage.output_format},
                    mode,
                    capabilities or {},
                ),
                stage.parameters,
            )
        except Exception:
            self.adapter.dispose()
            raise

    def process(self, packet):
        try:
            bundle = self.adapter.process(PortBundle.audio(packet, self.stage.input_port))
        except Exception as exc:
            manifest = self.stage.registration.manifest
            raise RuntimeFault(
                phase="module_process",
                node_id=self.stage.node_id,
                module_id=manifest.module_id,
                module_version=manifest.document["module_version"],
            ) from exc
        return bundle.ports.get(self.stage.output_port, ())

    def flush(self):
        result = self.adapter.flush()
        return result.outputs.ports.get(self.stage.output_port, ()), result.drained

    def start(self, stream):
        self.adapter.start(stream)

    def reset(self):
        self.adapter.reset("graph epoch change")

    def latency(self):
        return self.adapter.report_latency()

    def stop(self):
        self.adapter.stop()

    def dispose(self):
        self.adapter.dispose()


class GraphRuntime:
    def __init__(
        self,
        graph: CompiledGraph,
        *,
        mode="offline",
        max_transfer_frames=1048576,
        capabilities=None,
    ):
        if mode not in {"offline", "realtime"}:
            raise ValueError("mode must be offline or realtime")
        if type(max_transfer_frames) is not int or max_transfer_frames < graph.max_input_frames:
            raise ValueError("max_transfer_frames must cover the source packet bound")
        self.graph = graph
        self.mode = mode
        self.capabilities = capabilities or (lambda _: {})
        self.max_transfer_frames = max_transfer_frames
        self.state = "created"
        self._lock = RLock()
        self.nodes = []
        self._stream = None
        self._input_next = None
        self._output_next = None
        self.input_frames = self.output_frames = 0
        self._service = {stage.node_id: deque(maxlen=512) for stage in graph.stages}
        self._rtfs = {stage.node_id: deque(maxlen=512) for stage in graph.stages}
        self._stage_next = [None] * len(graph.stages)
        self._latencies = {}

    def prepare(self):
        with self._lock:
            if self.state != "created":
                raise GraphRuntimeError(f"prepare requires created, got {self.state}")
            try:
                for stage in self.graph.stages:
                    params = stage.parameters
                    if params.get("block_frames", 0) > self.max_transfer_frames:
                        raise ValueError(f"{stage.node_id}: block buffer exceeds resource limit")
                    # Bound a single converter's expansion before allocating its stream.
                    if stage.kind == "core.resampler" and (
                        self.graph.max_input_frames * stage.output_format.sample_rate
                        > self.max_transfer_frames * stage.input_format.sample_rate
                    ):
                        raise ValueError(f"{stage.node_id}: rate expansion exceeds resource limit")
                    if stage.registration is not None:
                        node = ModuleStage(stage, self.mode, self.capabilities(stage))
                    else:
                        factory = {
                            "core.resampler": Resampler,
                            "core.channel_mapper": ChannelMapper,
                            "core.chunk_adapter": ChunkAdapter,
                        }[stage.kind]
                        node = factory(stage)
                    self.nodes.append(node)
                    self._latencies[stage.node_id] = node.latency()
                self.state = "ready"
            except Exception as exc:
                self.state = "failed"
                self._dispose_nodes()
                raise GraphRuntimeError("graph prepare failed") from exc

    def start(self, stream: StreamContext | None = None):
        with self._lock:
            if self.state != "ready":
                raise GraphRuntimeError(f"start requires ready, got {self.state}")
            self._stream = stream or StreamContext()
            try:
                for node in self.nodes:
                    if isinstance(node, ModuleStage):
                        node.start(self._stream)
                self.state = "running"
            except Exception as exc:
                self.state = "failed"
                raise GraphRuntimeError("graph start failed") from exc

    def _bounded(self, packets):
        if (
            len(packets) > 65536
            or sum(packet.frames for packet in packets) > self.max_transfer_frames
        ):
            raise GraphRuntimeError("stage output exceeds bounded transfer limit")
        return tuple(packet for packet in packets if packet.frames)

    def _forward(self, packets, start=0):
        packets = self._bounded(packets)
        for index in range(start, len(self.nodes)):
            outputs = []
            frames = 0
            node = self.nodes[index]
            for packet in packets:
                if self._stage_next[index] is None:
                    self._stage_next[index] = packet.media_start
                t0 = perf_counter()
                produced = self._bounded(node.process(packet))
                elapsed = perf_counter() - t0
                key = self.graph.stages[index].node_id
                self._service[key].append(elapsed)
                self._rtfs[key].append(elapsed / (packet.frames / packet.format.sample_rate))
                self._check_stage_outputs(index, produced)
                outputs.extend(produced)
                frames += sum(p.frames for p in produced)
                if frames > self.max_transfer_frames or len(outputs) > 65536:
                    raise GraphRuntimeError("graph intermediate output exceeds transfer limit")
            packets = tuple(outputs)
        for packet in packets:
            if packet.format != self.graph.output_format or (
                packet.stream_id != self._stream.stream_id
                or packet.epoch_id != self._stream.epoch_id
            ):
                raise GraphRuntimeError("sink received invalid format/epoch")
            if self._output_next is not None and packet.media_start != self._output_next:
                raise GraphRuntimeError("non-contiguous output media timeline")
            self._output_next = packet.media_end
            self.output_frames += packet.frames
        return packets

    def _check_stage_outputs(self, index, packets):
        for packet in packets:
            if packet.format != self.graph.stages[index].output_format or (
                packet.stream_id != self._stream.stream_id
                or packet.epoch_id != self._stream.epoch_id
                or packet.media_start != self._stage_next[index]
            ):
                raise GraphRuntimeError(
                    f"{self.graph.stages[index].node_id}: invalid output timeline"
                )
            self._stage_next[index] = packet.media_end

    def process(self, packet: AudioPacket):
        with self._lock:
            if self.state != "running":
                raise GraphRuntimeError(f"process requires running, got {self.state}")
            try:
                if (
                    packet.format != self.graph.input_format
                    or packet.frames > self.graph.max_input_frames
                ):
                    raise ValueError("source format/packet size differs from compiled plan")
                if packet.frames == 0:
                    raise ValueError("empty packets are not EOS; call flush")
                changed = (
                    packet.stream_id != self._stream.stream_id
                    or packet.epoch_id != self._stream.epoch_id
                )
                if changed:
                    if "discontinuity" not in packet.flags:
                        raise ValueError("epoch change requires discontinuity/reset")
                    if packet.stream_id == self._stream.stream_id and (
                        packet.epoch_id <= self._stream.epoch_id
                    ):
                        raise ValueError("epochs must advance; stale epoch rejected")
                    self.reset(StreamContext(packet.stream_id, packet.epoch_id))
                elif "discontinuity" in packet.flags:
                    raise ValueError("discontinuity requires a new epoch")
                if self._input_next is not None and packet.media_start != self._input_next:
                    raise ValueError("non-contiguous input media timeline")
                self._input_next = packet.media_end
                self.input_frames += packet.frames
                return self._forward((packet.readonly(),))
            except Exception as exc:
                self.state = "failed"
                raise GraphRuntimeError("graph process failed; route stopped") from exc

    def flush(self):
        with self._lock:
            if self.state == "stopped":
                return ()
            if self.state != "running":
                raise GraphRuntimeError(f"flush requires running, got {self.state}")
            self.state = "draining"
            outputs = []
            try:
                for index, node in enumerate(self.nodes):
                    drained = False
                    while not drained:
                        packets, drained = node.flush()
                        self._check_stage_outputs(index, packets)
                        # Upstream tail traverses downstream process BEFORE downstream EOS.
                        outputs.extend(self._forward(packets, index + 1))
                        self._bounded(outputs)
                for node in self.nodes:
                    if isinstance(node, ModuleStage):
                        node.stop()
                self.state = "stopped"
                return tuple(outputs)
            except Exception as exc:
                self.state = "failed"
                raise GraphRuntimeError("graph EOS failed; route stopped") from exc

    def reset(self, stream: StreamContext):
        with self._lock:
            if self.state not in {"running", "stopped"}:
                raise GraphRuntimeError(f"cannot reset graph in state {self.state}")
            try:
                for node in self.nodes:
                    node.reset()
                    if isinstance(node, ModuleStage):
                        node.start(stream)
                self._stream = stream
                self._input_next = self._output_next = None
                self._stage_next = [None] * len(self.nodes)
                self.state = "running"
            except Exception as exc:
                self.state = "failed"
                raise GraphRuntimeError("graph reset failed") from exc

    def update_parameters(self, node_id, change, *, expected_revision):
        with self._lock:
            if self.state != "running":
                raise GraphRuntimeError("hot updates require a running graph")
            for spec, node in zip(self.graph.stages, self.nodes, strict=True):
                if spec.node_id == node_id and isinstance(node, ModuleStage):
                    node.adapter.update_parameters(change, expected_revision=expected_revision)
                    return
            raise ValueError(f"unknown module instance: {node_id}")

    def report(self):
        with self._lock:
            report = self.graph.report()
            latency = Fraction(0)
            statuses = []
            for spec, node in zip(self.graph.stages, self.nodes, strict=True):
                delay = (
                    node.latency()
                    if self.state in {"ready", "running", "draining"}
                    else self._latencies.get(spec.node_id)
                )
                if delay:
                    latency += delay.seconds
                samples = self._service[spec.node_id]
                quantiles = np.quantile(samples, [0.5, 0.95, 0.99]) if samples else [0, 0, 0]
                statuses.append(
                    {
                        "id": spec.node_id,
                        "latency_seconds": float(delay.seconds) if delay else None,
                        "latency_mode": delay.mode if delay else None,
                        "buffered_frames": getattr(node, "buffered_frames", 0),
                        "service_time_seconds": dict(
                            zip(("p50", "p95", "p99"), map(float, quantiles), strict=True)
                        ),
                        "service_rtf": dict(
                            zip(
                                ("p50", "p95", "p99"),
                                map(
                                    float,
                                    np.quantile(list(self._rtfs[spec.node_id]), [0.5, 0.95, 0.99]),
                                )
                                if self._rtfs[spec.node_id]
                                else (0, 0, 0),
                                strict=True,
                            )
                        ),
                    }
                )
            report.update(
                state=self.state,
                mode=self.mode,
                nodes=statuses,
                latency_budget_seconds=float(latency),
                input_frames=self.input_frames,
                output_frames=self.output_frames,
            )
            return report

    def _dispose_nodes(self):
        errors = []
        for node in reversed(self.nodes):
            try:
                if isinstance(node, ModuleStage) and node.adapter.state in {
                    State.READY,
                    State.RUNNING,
                    State.DRAINING,
                    State.FAILED,
                }:
                    try:
                        node.stop()
                    finally:
                        node.dispose()
                else:
                    node.dispose()
            except Exception as exc:
                errors.append(exc)
        self.nodes.clear()
        return errors

    def close(self):
        with self._lock:
            if self.state == "disposed":
                return
            errors = self._dispose_nodes()
            self.state = "disposed"
            if errors:
                raise GraphRuntimeError("one or more modules failed during disposal") from errors[0]

    def __enter__(self):
        self.prepare()
        try:
            self.start()
        except Exception:
            self.close()
            raise
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            self.close()
        except GraphRuntimeError:
            if exc is None:
                raise

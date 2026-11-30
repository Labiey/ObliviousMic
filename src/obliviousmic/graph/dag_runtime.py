"""Bounded parallel DAG worker. Async analysis never orders audio by completion time."""

import json
import uuid
from collections import defaultdict, deque
from concurrent.futures import FIRST_COMPLETED, Future, InvalidStateError, ThreadPoolExecutor, wait
from dataclasses import dataclass
from fractions import Fraction
from threading import RLock
from time import monotonic, perf_counter

import numpy as np

from obliviousmic.adapters import create_adapter
from obliviousmic.diagnostics import RuntimeFault, record, timestamp
from obliviousmic.sdk import (
    TEXT_SCHEMA,
    AudioFormat,
    AudioPacket,
    ControlEvent,
    FlushResult,
    MetadataPacket,
    PortBundle,
    PrepareContext,
    StreamContext,
    TextSegment,
)

from .burst_budget import MAX_AUDIO_QUEUE_BYTES, burst_durations, frame_budget
from .primitives import Delay, MergePrepareContext, MergeTiming
from .runtime import GraphRuntimeError
from .system_nodes import ChannelMapper, ChunkAdapter, Resampler

MERGE_JITTER_ALLOWANCE = Fraction(1, 10)


@dataclass
class _CallTiming:
    enqueued: float
    started: float | None = None
    finished: float | None = None


class _StopRequested(Exception):
    pass


class EdgeChain:
    def __init__(self, stages):
        constructors = {
            "core.resampler": Resampler,
            "core.channel_mapper": ChannelMapper,
            "core.chunk_adapter": ChunkAdapter,
        }
        self.nodes = [constructors[s.kind](s) for s in stages]

    def forward(self, packets, start=0):
        for node in self.nodes[start:]:
            if isinstance(node, Resampler):
                packets = node.process_batch(packets)
            else:
                packets = tuple(out for p in packets for out in node.process(p))
        return packets

    def flush(self):
        result = []
        for i, node in enumerate(self.nodes):
            packets, _ = node.flush()
            result.extend(self.forward(packets, i + 1))
        return tuple(result)

    def reset(self):
        for node in self.nodes:
            node.reset()

    def dispose(self):
        for node in self.nodes:
            node.dispose()


class DAGRuntime:
    def __init__(
        self,
        graph,
        *,
        mode="offline",
        workers=4,
        queue_limit_frames=65536,
        deadline_seconds=10,
        capabilities=None,
        auto_burst_queues=False,
    ):
        if mode not in {"offline", "realtime"} or not 1 <= workers <= 32:
            raise ValueError("invalid mode/worker count")
        if not 0 < deadline_seconds <= 30 or not 1 <= queue_limit_frames <= 1048576:
            raise ValueError("invalid bounded deadline/queue limit")
        self.graph, self.mode = graph, mode
        self.sources, self.sinks = graph.sources, graph.sinks
        self.limit, self.deadline = queue_limit_frames, deadline_seconds
        self.auto_burst_queues = auto_burst_queues
        self.capabilities = capabilities or (lambda _: {})
        self.pool = ThreadPoolExecutor(workers, thread_name_prefix="obmic-dag")
        self.async_pool = ThreadPoolExecutor(workers, thread_name_prefix="obmic-async")
        self.async_workers = workers
        self.lock = RLock()
        self._stop_signal = Future()
        self.state = "created"
        self.adapters = {}
        self.chains, self.edge_keys, self.aligners = {}, {}, {}
        self.inbox = defaultdict(lambda: defaultdict(list))
        self.async_jobs, self.pending = {}, defaultdict(deque)
        self.in_flight = {}
        self.ended = set()
        self.ending_jobs = {}
        self.service = defaultdict(lambda: deque(maxlen=512))
        self.waits = defaultdict(lambda: deque(maxlen=512))
        self.rtfs = defaultdict(lambda: deque(maxlen=512))
        self.queued_at = {}
        self.call_timings = {}
        self.output_progress = defaultdict(dict)
        self.output_next = {}
        self.input_next, self.sink_next = {}, {}
        self.stream = None
        self.input_frames = self.output_frames = 0
        self.completed = defaultdict(list)
        self.generation = 0
        self.plan_nodes = {n.node_id: n for n in graph.nodes}
        self.async_nodes = {
            n.node_id
            for n in graph.nodes
            if mode == "realtime" and n.registration.manifest.processing.get("async_process")
        }
        self.bursts = burst_durations(graph)
        self.producers = {key: set() for key in (*self.plan_nodes, *self.sinks)}
        self.overlay_ports = defaultdict(set)
        continuous_merge_inputs = defaultdict(dict)
        for edge in graph.edges:
            self.producers[edge.target].add(edge.source)
            if edge.overlay:
                self.overlay_ports[edge.target].add(edge.target_port)
            elif (
                mode == "realtime"
                and edge.kind == "audio"
                and edge.target in self.plan_nodes
                and self.plan_nodes[edge.target].registration.manifest.module_id == "core.merge"
            ):
                continuous_merge_inputs[edge.target][edge.target_port] = edge.source
        self.merge_inputs = {
            key: ports for key, ports in continuous_merge_inputs.items() if len(ports) > 1
        }
        self.merge_timings = {
            key: MergeTiming() for key in self.merge_inputs.keys() | self.overlay_ports.keys()
        }
        self.merge_waits = {}
        self.merge_incidents = {}
        self.merge_warnings = deque(maxlen=32)
        self.playout_time = None
        self.node_deadlines = {
            n.node_id: n.registration.manifest.processing.get("deadline_seconds", self.deadline)
            for n in graph.nodes
        }
        depth = dict.fromkeys(graph.sources, 0)
        for node in graph.nodes:
            depth[node.node_id] = 1 + max(
                depth[e.source] for e in graph.edges if e.target == node.node_id
            )
        self.levels = [
            tuple(n.node_id for n in graph.nodes if depth[n.node_id] == level)
            for level in range(1, max(depth.values(), default=0) + 1)
        ]
        self.latencies = {}
        self.observations, self.module_monitors = {}, {}

    def prepare(self):
        with self.lock:
            if self.state != "created":
                raise GraphRuntimeError("DAG prepare requires created")
            try:
                for n in self.graph.nodes:
                    try:
                        adapter = create_adapter(n.registration, n.node_id)
                        self.adapters[n.node_id] = adapter
                        ports = self.overlay_ports.get(n.node_id)
                        timing = self.merge_timings.get(n.node_id)
                        context_type = MergePrepareContext if ports or timing else PrepareContext
                        extra = (
                            {"on_demand_audio_inputs": frozenset(ports or ()), "timing": timing}
                            if context_type is MergePrepareContext
                            else {}
                        )
                        adapter.prepare(
                            context_type(
                                n.node_id,
                                n.formats("inputs"),
                                n.formats("outputs"),
                                self.mode,
                                self.capabilities(n),
                                **extra,
                            ),
                            json.loads(n.settings_json),
                        )
                        self.latencies[n.node_id] = adapter.report_latency()
                    except Exception as exc:
                        raise self._node_fault(n.node_id, "module_prepare") from exc
                for e in self.graph.edges:
                    if e.kind == "audio":
                        key = (
                            e.source,
                            e.source_port,
                            tuple(
                                (s.kind, s.input_format, s.output_format, s.parameters_json)
                                for s in e.stages
                            ),
                        )
                        self.edge_keys[e] = key
                        if key not in self.chains:
                            for s in e.stages:
                                if s.parameters.get("block_frames", 0) > self.limit:
                                    raise ValueError("edge block exceeds queue resource budget")
                                if self.graph.max_input_frames * s.output_format.sample_rate > (
                                    1048576 * s.input_format.sample_rate
                                ):
                                    raise ValueError("resampler expansion exceeds resource budget")
                            self.chains[key] = EdgeChain(e.stages)
                # Availability latency and physical content delay are different contracts.
                content = dict.fromkeys(self.sources, Fraction(0))
                availability = dict.fromkeys(self.sources, Fraction(0))
                for n in self.graph.nodes:
                    edges = [
                        e
                        for e in self.graph.edges
                        if e.target == n.node_id and e.kind == "audio" and not e.overlay
                    ]
                    longest = max((content[e.source] for e in edges), default=Fraction(0))
                    upstream_wait = max(
                        (
                            max(availability[e.source], self.bursts[e.source])
                            + sum(
                                Fraction(
                                    s.parameters["block_frames"] - 1, s.output_format.sample_rate
                                )
                                for s in e.stages
                                if s.kind == "core.chunk_adapter"
                            )
                            for e in edges
                        ),
                        default=Fraction(0),
                    )
                    availability[n.node_id] = upstream_wait + self.latencies[n.node_id].seconds
                    if n.node_id in self.merge_inputs:
                        self.merge_waits[n.node_id] = upstream_wait + MERGE_JITTER_ALLOWANCE
                    if n.registration.manifest.module_id == "core.merge":
                        for e in edges:
                            fmt = n.formats("inputs")[e.target_port]
                            frames = (longest - content[e.source]) * fmt.sample_rate
                            if frames.denominator != 1 or frames > self.limit:
                                raise ValueError(
                                    "Merge content delay cannot be compensated within budget"
                                )
                            if frames:
                                delay = Delay()
                                delay.prepare_frames(
                                    PrepareContext("align", {"audio": fmt}, {"audio": fmt}),
                                    int(frames),
                                )
                                self.aligners[e] = delay
                    content[n.node_id] = longest + self.latencies[n.node_id].content_delay_seconds
                self.state = "ready"
            except Exception as exc:
                self.close()
                self.state = "failed"
                raise GraphRuntimeError("DAG prepare failed") from exc

    def start(self, stream=None):
        with self.lock:
            if self.state != "ready":
                raise GraphRuntimeError("DAG start requires ready")
            self.stream = stream or StreamContext()
            for key, adapter in self.adapters.items():
                try:
                    adapter.start(self.stream)
                except Exception as exc:
                    raise self._node_fault(key, "module_start") from exc
            self.state = "running"

    def _route(self, source, bundle):
        converted = {}
        for e in self.graph.edges:
            if e.source != source:
                continue
            packets = bundle.ports.get(e.source_port, ())
            if not packets:
                continue
            if e.kind == "audio":
                key = self.edge_keys[e]
                if key not in converted:
                    converted[key] = self.chains[key].forward(packets)
                packets = converted[key]
                if e in self.aligners:
                    packets = (
                        self.aligners[e].process(PortBundle.audio(packets[0])).ports["audio"]
                        if (len(packets) == 1)
                        else self.aligners[e].process(PortBundle({"audio": packets})).ports["audio"]
                    )
            self._deliver(e, packets)

    def _deliver(self, edge, packets):
        if edge.kind == "metadata" and (edge.metadata_schema or edge.schema_version):
            for packet in packets:
                try:
                    if (
                        not isinstance(packet, MetadataPacket)
                        or edge.schema_version is not None
                        and edge.schema_version != packet.schema_version
                        or edge.metadata_schema
                        and packet.value.get("schema") != edge.metadata_schema
                    ):
                        raise ValueError("metadata packet does not match the port declaration")
                    if edge.metadata_schema == TEXT_SCHEMA:
                        TextSegment.from_packet(packet)
                except ValueError as exc:
                    raise RuntimeFault(
                        "metadata_schema_mismatch",
                        phase="routing",
                        node_id=edge.target,
                        port=edge.target_port,
                        source_node=edge.source,
                        source_port=edge.source_port,
                    ) from exc
        if edge.target in self.sinks:
            endpoint = self.sinks[edge.target]
            for p in packets:
                if endpoint["kind"] == "audio":
                    expected = self.sink_next.get(edge.target)
                    if p.format != AudioFormat(**endpoint["format"]) or (
                        expected is not None and p.media_start != expected
                    ):
                        raise RuntimeFault(
                            "sink_format_or_timeline", phase="routing", endpoint=edge.target
                        )
                    self.sink_next[edge.target] = p.media_end
                    self.output_frames += p.frames
                self.completed[edge.target].append(p)
            # A transfer bound belongs to an endpoint, just like its timeline and
            # format. Summing independent sinks rejects valid fan-out bursts.
            # The graph schema separately bounds the number of endpoints/nodes.
            completed = self.completed[edge.target]
            limit = (
                frame_budget(self.bursts[edge.target], AudioFormat(**endpoint["format"]), 1048576)
                if endpoint["kind"] == "audio"
                else 1048576
            )
            queued = sum(getattr(p, "frames", 0) for p in completed)
            if queued > limit or len(completed) > 4096:
                raise RuntimeFault(
                    "sink_transfer_limit",
                    phase="routing",
                    endpoint=edge.target,
                    queued_frames=queued,
                    limit_frames=limit,
                )
        else:
            queue = self.inbox[edge.target][edge.target_port]
            queue.extend(packets)
            fmt = self.plan_nodes[edge.target].formats("inputs").get(edge.target_port)
            limit = self.limit
            if fmt:
                if edge.overlay:
                    limit = frame_budget(self.bursts[edge.source], fmt, self.limit)
                elif self.auto_burst_queues:
                    limit = frame_budget(self.bursts[edge.target], fmt, self.limit)
            queued = sum(getattr(p, "frames", 0) for p in queue)
            if len(queue) > 4096 or queued > limit:
                raise self._node_fault(
                    edge.target,
                    "routing",
                    "node_inbox_overflow",
                    port=edge.target_port,
                    queued_frames=queued,
                    limit_frames=limit,
                )
        self._check_audio_memory()

    def _check_audio_memory(self):
        queues = [*self.completed.values()]
        queues.extend(values for ports in self.inbox.values() for values in ports.values())
        queues.extend(
            values
            for bundles in self.pending.values()
            for bundle in bundles
            for values in bundle.ports.values()
        )
        if (
            sum(p.samples.nbytes for values in queues for p in values if isinstance(p, AudioPacket))
            > MAX_AUDIO_QUEUE_BYTES
        ):
            from obliviousmic.sdk import PublicModuleError

            raise PublicModuleError("audio_burst_memory_budget_exceeded")

    def _node_fault(self, key, phase, code=None, **details):
        manifest = self.plan_nodes[key].registration.manifest
        return RuntimeFault(
            code,
            phase=phase,
            node_id=key,
            module_id=manifest.module_id,
            module_version=manifest.document["module_version"],
            **details,
        )

    def _deadline_fault(self, key, phase, elapsed=None):
        return self._node_fault(
            key,
            phase,
            "module_deadline_exceeded",
            deadline_ms=round(self.node_deadlines[key] * 1000, 3),
            **({"elapsed_ms": round(elapsed * 1000, 3)} if elapsed is not None else {}),
        )

    def _call(self, key, bundle, enqueued, dispatched=None):
        started = perf_counter()
        timing = self.call_timings.get(key)
        if timing is not None:
            timing.started = started
        duration = max(
            (
                sum(p.frames / p.format.sample_rate for p in values if isinstance(p, AudioPacket))
                for values in bundle.ports.values()
            ),
            default=0,
        )
        try:
            output = self.adapters[key].process(bundle)
        except Exception as exc:
            raise self._node_fault(key, "module_process") from exc
        finished = perf_counter()
        if timing is not None:
            timing.finished = finished
        monitor = getattr(self.adapters[key], "report_monitor", None)
        observation = monitor() if monitor else {}
        return (
            output,
            finished - started,
            started - enqueued,
            duration,
            perf_counter() - (started if dispatched is None else dispatched),
            observation,
        )

    def _consume(self, key, result):
        bundle, elapsed, waited, duration, _execution_time, monitor = result
        self.call_timings.pop(key, None)
        self.service[key].append(elapsed)
        self.waits[key].append(waited)
        if duration:
            self.rtfs[key].append(elapsed / duration)
        formats = self.plan_nodes[key].formats("outputs")
        for port, values in bundle.ports.items():
            fmt = formats.get(port)
            limit = frame_budget(self.bursts[key], fmt, 1048576) if fmt else 1048576
            if sum(getattr(p, "frames", 0) for p in values) > limit or len(values) > 4096:
                raise self._node_fault(
                    key, "module_output", "module_output_limit", port=port, limit_frames=limit
                )
        for port, values in bundle.ports.items():
            for p in values:
                if isinstance(p, AudioPacket):
                    expected = self.output_next.get((key, port))
                    if expected is not None and p.media_start != expected:
                        raise self._node_fault(
                            key, "module_output", "module_output_timeline", port=port
                        )
                    end = p.media_end
                    self.output_next[(key, port)] = end
                    if self.merge_inputs:
                        self.output_progress[key][port] = end
                elif self.merge_inputs and isinstance(p, ControlEvent):
                    self.output_progress[key][port] = p.effective_from
                elif self.merge_inputs and isinstance(p, MetadataPacket):
                    self.output_progress[key][port] = p.observed_end
        self._route(key, bundle)
        self._record_merge_transitions(key)
        if monitor:
            self.module_monitors[key] = {**monitor, "received_at": monotonic()}
            signals = {
                field: value
                for field in ("score", "veto", "mixture_energy_db")
                if type(value := monitor.get(field)) in (int, float) and np.isfinite(value)
            }
            if "score" in signals:
                self.observations[key] = {**signals, "received_at": monotonic()}
        for values in bundle.ports.values():
            for packet in reversed(values):
                if not isinstance(packet, MetadataPacket) or packet.validity != "valid":
                    continue
                # Keep only known numeric identity signals, never arbitrary
                # private metadata, text, recordings or parameter credentials.
                signals = {
                    field: value
                    for field in ("score", "veto", "mixture_energy_db")
                    if type(value := packet.value.get(field)) in (int, float) and np.isfinite(value)
                }
                if "score" in signals:
                    self.observations[key] = {**signals, "received_at": monotonic()}
                    break

    def _merge_upstream_snapshot(self, key, port):
        upstream = set()
        pending = [self.merge_inputs[key][port]]
        while pending:
            node = pending.pop()
            if node not in upstream:
                upstream.add(node)
                pending.extend(self.producers.get(node, ()))
        now = perf_counter()
        snapshot = {}
        for node in sorted(upstream):
            if node in self.sources:
                position = self.input_next.get(node)
                snapshot[node] = {
                    "submitted_media_ms": round(float(position * 1000), 3)
                    if position is not None
                    else None
                }
                continue
            backlog = self.pending.get(node, ())
            durations = self.service.get(node)
            waits = self.waits.get(node)
            rtfs = self.rtfs.get(node)
            details = {
                "output_media_ms": {
                    port: round(float(media * 1000), 3)
                    for port, media in self.output_progress.get(node, {}).items()
                },
                "pending_frames": sum(
                    p.frames
                    for bundle in backlog
                    for packets in bundle.ports.values()
                    for p in packets
                    if isinstance(p, AudioPacket)
                ),
                "oldest_pending_ms": round(1000 * (now - self.queued_at[id(backlog[0])]), 3)
                if backlog
                else None,
                "last_execution_ms": round(1000 * durations[-1], 3) if durations else None,
                "last_wait_ms": round(1000 * waits[-1], 3) if waits else None,
                "last_realtime_factor": round(rtfs[-1], 3) if rtfs else None,
            }
            if (call := self.call_timings.get(node)) is not None:
                started, finished = call.started, call.finished
                state = "queued" if started is None else "running"
                details["current_call"] = {
                    "state": "done" if finished is not None else state,
                    "queue_ms": round(1000 * ((started or now) - call.enqueued), 3),
                    "execution_ms": round(1000 * (max(started, finished or now) - started), 3)
                    if started is not None
                    else None,
                }
            snapshot[node] = details
        return snapshot

    def _record_merge_transitions(self, key):
        timing = self.merge_timings.get(key)
        if timing is None or not timing.transitions:
            return
        rate = self.plan_nodes[key].formats("outputs")["audio"].sample_rate
        for transition in timing.transitions:
            port, phase = transition["port"], transition["phase"]
            location = (key, port)
            at = timestamp()
            context = {"graph_id": self.graph.graph_id, "epoch": self.stream.epoch_id}
            if phase == "overlay_full":
                warning = {
                    "id": uuid.uuid4().hex,
                    "at": at,
                    "node_id": key,
                    "code": "merge_overlay_queue_full",
                    "dropped_ms": round(transition["dropped_frames"] * 1000 / rate, 3),
                    **{k: v for k, v in transition.items() if k != "phase"},
                }
                self.merge_warnings.append(warning)
                record("merge_overlay_queue_full", **warning, **context)
            elif phase == "late":
                warning = {"id": uuid.uuid4().hex, "at": at, "node_id": key, "port": port}
                self.merge_incidents[location] = warning
                self.merge_warnings.append(warning)
                record(
                    "merge_input_late",
                    **warning,
                    **context,
                    media_ms=round(float(transition["media"] * 1000), 3),
                    wait_budget_ms=round(float(self.merge_waits[key] * 1000), 3),
                    inputs=transition["inputs"],
                    upstream=self._merge_upstream_snapshot(key, port),
                )
            else:
                warning = self.merge_incidents.pop(location)
                outcome = {
                    "finished_at": at,
                    "outcome": phase,
                    "silence_ms": round(transition["silence_frames"] * 1000 / rate, 3),
                    "discarded_frames": transition["discarded_frames"],
                }
                warning.update(outcome)
                record(
                    "merge_input_recovered" if phase == "recovered" else "merge_input_ended",
                    **{**warning, "started_at": warning["at"], "at": at},
                    **context,
                )
        timing.transitions.clear()

    def _collect(self, blocking=False, deadline=None):
        for key in list(self.async_jobs):
            future, generation, _job_id, submitted = self.async_jobs[key]
            elapsed = monotonic() - submitted
            remaining = self.node_deadlines[key] - elapsed
            if not future.done() and remaining <= 0:
                raise self._deadline_fault(key, "async_scheduler", elapsed)
            if not future.done() and not blocking:
                continue
            timeout = min(remaining, max(0.001, deadline - monotonic())) if deadline else remaining
            try:
                result = future.result(timeout=max(0.001, timeout))
            except TimeoutError as exc:
                raise self._deadline_fault(key, "async_scheduler", monotonic() - submitted) from exc
            del self.async_jobs[key]
            if generation == self.generation:
                # A request waiting for a free slot remains in the pending queue.
                if result[4] > self.node_deadlines[key]:
                    raise self._deadline_fault(key, "async_scheduler", result[4])
                self._consume(key, result)
            self.in_flight.pop(key, None)

    def _next_async_bundle(self, key):
        limit = self.plan_nodes[key].registration.manifest.processing.get("maximum_batch_packets")
        grouped = defaultdict(list)
        enqueued = perf_counter()
        while self.pending[key]:
            bundle = self.pending[key].popleft()
            queued_at = self.queued_at.pop(id(bundle))
            residual = {}
            for port, values in bundle.ports.items():
                take = len(values) if limit is None else max(0, limit - len(grouped[port]))
                grouped[port].extend(values[:take])
                if len(values) > take:
                    residual[port] = values[take:]
            enqueued = min(enqueued, queued_at)
            if residual:
                rest = PortBundle(residual)
                self.pending[key].appendleft(rest)
                self.queued_at[id(rest)] = queued_at
                break
        return PortBundle(grouped), enqueued

    def _free_async_workers(self):
        flushing = sum(key in self.async_nodes for key in self.ending_jobs)
        return self.async_workers - len(self.async_jobs) - flushing

    def _submit_call(self, key, bundle, enqueued, *, asynchronous=False):
        pool = self.async_pool if asynchronous else self.pool
        if self.merge_inputs:
            self.call_timings[key] = _CallTiming(enqueued)
        dispatched = perf_counter() if asynchronous else None
        future = pool.submit(self._call, key, bundle, enqueued, dispatched)
        self.in_flight[key] = future
        return future

    def _dispatch_async(self):
        slots = self._free_async_workers()
        if slots <= 0:
            return
        waiting = sorted(
            (
                key
                for key in self.async_nodes
                if self.pending.get(key) and key not in self.async_jobs
            ),
            key=lambda key: (self.queued_at[id(self.pending[key][0])], key),
        )
        for key in waiting[:slots]:
            bundle, enqueued = self._next_async_bundle(key)
            submitted = monotonic()
            future = self._submit_call(key, bundle, enqueued, asynchronous=True)
            self.async_jobs[key] = (future, self.generation, uuid.uuid4().hex, submitted)

    def _merge_due(self, key):
        timing = self.merge_timings.get(key)
        if key not in self.merge_inputs or self.playout_time is None:
            return False
        due = self.playout_time - self.merge_waits[key]
        ended = frozenset(
            port for port, node in self.merge_inputs[key].items() if node in self.ended
        )
        wake = timing.next_due is not None and (
            timing.next_due <= due or ended != timing.ended_inputs
        )
        timing.due, timing.ended_inputs = due, ended
        return wake

    def _pump(self, blocking_async=False, deadline=None):
        self._check_stop_requested()
        self._collect(blocking_async, deadline)
        for level in self.levels:
            self._check_stop_requested()
            futures = {}
            for key in level:
                data = self.inbox.pop(key, None)
                merge_due = self._merge_due(key)
                if data or merge_due:
                    data = data or {}
                    bundle = PortBundle(data)
                    for port, values in data.items():
                        if port in self.overlay_ports.get(key, ()):
                            continue
                        for p in values:
                            if isinstance(p, AudioPacket):
                                for output in self.plan_nodes[key].formats("outputs"):
                                    self.output_next.setdefault((key, output), p.media_start)
                                break
                    if key in self.async_nodes:
                        # Async consumers own PCM after process returns; capture buffers
                        # may be reused by the caller. A readonly view alone is insufficient.
                        owned = PortBundle(
                            {
                                port: tuple(
                                    p.with_samples(p.samples.copy()).readonly()
                                    if isinstance(p, AudioPacket)
                                    else p
                                    for p in values
                                )
                                for port, values in bundle.ports.items()
                            }
                        )
                        self.pending[key].append(owned)
                        self.queued_at[id(owned)] = perf_counter()
                    else:
                        futures[key] = self._submit_call(key, bundle, perf_counter())
                if self.pending[key]:
                    queued = sum(
                        getattr(p, "frames", 0)
                        for bundle in self.pending[key]
                        for values in bundle.ports.values()
                        for p in values
                    )
                    limits = (
                        [
                            frame_budget(self.bursts[key], fmt, self.limit)
                            for fmt in self.plan_nodes[key].formats("inputs").values()
                        ]
                        if self.auto_burst_queues
                        else [self.limit]
                    )
                    if queued > sum(limits or [self.limit]) or len(self.pending[key]) > 4096:
                        raise self._node_fault(
                            key,
                            "async_scheduler",
                            "async_backpressure",
                            queued_frames=queued,
                            queued_bundles=len(self.pending[key]),
                            limit_frames=sum(limits or [self.limit]),
                        )
            if self.async_nodes and futures and not self.ended:
                # Let ready async work use its own workers while this level waits for DSP.
                self._dispatch_async()
            for key, future in futures.items():
                timeout = self.node_deadlines[key]
                if self.mode == "realtime" and not future.done():
                    wait((future, self._stop_signal), timeout=timeout, return_when=FIRST_COMPLETED)
                    timeout = 0
                self._check_stop_requested()
                try:
                    result = future.result(timeout=timeout)
                except TimeoutError as exc:
                    raise self._deadline_fault(key, "sync_scheduler") from exc
                self._consume(key, result)
                self.in_flight.pop(key, None)
            self._collect(blocking_async, deadline)
        self._check_stop_requested()
        self._advance_endings()
        self._dispatch_async()

    def request_stop(self):
        """Wake the scheduler without acquiring the lock held by a running graph."""
        try:
            self._stop_signal.set_result(None)
        except InvalidStateError:
            pass  # The host or a device fault already requested shutdown.

    def _check_stop_requested(self):
        if self._stop_signal.done():
            raise _StopRequested

    def _legacy_endpoints(self):
        if (
            len(self.sources) != 1
            or len(self.sinks) != 1
            or any(e["kind"] != "audio" for e in (*self.sources.values(), *self.sinks.values()))
        ):
            raise GraphRuntimeError(
                "multi/typed endpoints require process_endpoints/flush_endpoints"
            )

    def process(self, packet):
        self._legacy_endpoints()
        result = self.process_endpoints({self.graph.source_id: PortBundle.audio(packet)})
        return result.get(self.graph.sink_id, PortBundle()).ports.get("audio", ())

    def process_endpoints(self, inputs, *, playout_time: Fraction | None = None):
        """Inject any ready named endpoints; an empty mapping polls asynchronous work.

        Audio source timelines are independent. A graph epoch is shared across endpoints;
        multi-input hosts must explicitly reset all endpoints together on discontinuity.
        Named live devices can also supply their shared session elapsed time for Merge.
        """
        with self.lock:
            if self.state != "running":
                raise GraphRuntimeError("DAG process requires running")
            try:
                checked = {}
                next_positions = dict(self.input_next)
                frames = count = 0
                for key, bundle in inputs.items():
                    if key in self.ended:
                        raise ValueError("source endpoint has already ended")
                    endpoint = self.sources.get(key)
                    if (
                        endpoint is None
                        or not isinstance(bundle, PortBundle)
                        or set(bundle.ports) != {endpoint["port"]}
                    ):
                        raise ValueError("unknown source or source port")
                    values = bundle.ports[endpoint["port"]]
                    for packet in values:
                        expected_type = (
                            AudioPacket if endpoint["kind"] == "audio" else MetadataPacket
                        )
                        if not isinstance(packet, expected_type):
                            raise ValueError("source packet type mismatch")
                        if endpoint["port"] == "text":
                            TextSegment.from_packet(packet)
                        if (packet.stream_id, packet.epoch_id) != (
                            self.stream.stream_id,
                            self.stream.epoch_id,
                        ):
                            if (
                                len(self.sources) != 1
                                or not isinstance(packet, AudioPacket)
                                or "discontinuity" not in packet.flags
                                or (
                                    packet.stream_id == self.stream.stream_id
                                    and packet.epoch_id <= self.stream.epoch_id
                                )
                            ):
                                raise ValueError(
                                    "stale/unmarked epoch; multi-input discontinuity requires reset"
                                )
                            self.reset(StreamContext(packet.stream_id, packet.epoch_id))
                            next_positions.clear()
                        elif isinstance(packet, AudioPacket) and "discontinuity" in packet.flags:
                            raise ValueError("discontinuity requires a new epoch")
                        if isinstance(packet, AudioPacket):
                            if (
                                packet.format != AudioFormat(**endpoint["format"])
                                or not 0 < packet.frames <= self.graph.max_input_frames
                            ):
                                raise ValueError("source format/size mismatch")
                            if key in next_positions and packet.media_start != next_positions[key]:
                                raise RuntimeFault(
                                    "source_timeline_gap", phase="routing", endpoint=key
                                )
                            next_positions[key] = packet.media_end
                            frames += packet.frames
                        count += 1
                    checked[key] = PortBundle(
                        {
                            endpoint["port"]: tuple(
                                p.readonly() if isinstance(p, AudioPacket) else p for p in values
                            )
                        }
                    )
                if frames > 1048576 or count > 4096:
                    raise ValueError("source transfer limit exceeded")
                self.input_next = next_positions
                self.input_frames += frames
                if self.merge_inputs and playout_time is not None:
                    self.playout_time = max(self.playout_time or Fraction(0), playout_time)
                for key, bundle in checked.items():
                    self._route(key, bundle)
                self._pump()
                return self._take()
            except _StopRequested:
                self.completed.clear()
                return {}
            except Exception as exc:
                self.state = "failed"
                self.completed.clear()
                raise GraphRuntimeError(
                    "DAG failed; route stopped without raw passthrough"
                ) from exc

    def _take(self):
        result = {
            key: PortBundle({self.sinks[key]["port"]: tuple(values)})
            for key, values in self.completed.items()
            if values
        }
        self.completed.clear()
        return result

    def flush(self):
        self._legacy_endpoints()
        result = self.flush_endpoints()
        return result.get(self.graph.sink_id, PortBundle()).ports.get("audio", ())

    def _flush_edges(self, key):
        drained = {}
        for e in self.graph.edges:
            if e.source != key or e.kind != "audio":
                continue
            cache = self.edge_keys[e]
            if cache not in drained:
                drained[cache] = self.chains[cache].flush()
            packets = drained[cache]
            if e in self.aligners:
                packets = self.aligners[e].process(PortBundle({"audio": packets})).ports["audio"]
                packets += self.aligners[e].flush().outputs.ports.get("audio", ())
            self._deliver(e, packets)

    @property
    def ended_sinks(self):
        return {key for key in self.sinks if self.producers[key] <= self.ended}

    def _begin_endings(self, sources):
        if not isinstance(sources, (list, tuple, set, frozenset)) or any(
            key not in self.sources for key in sources
        ):
            raise ValueError("EOS requires known source endpoint IDs")
        for key in sources:
            if key not in self.ended:
                self._flush_edges(key)
                self.ended.add(key)

    def _flush_node(self, key):
        try:
            result = self.adapters[key].flush()
        except Exception as exc:
            raise self._node_fault(key, "module_flush") from exc
        result = FlushResult(
            PortBundle(
                {
                    port: tuple(
                        p.with_samples(p.samples.copy()).readonly()
                        if isinstance(p, AudioPacket)
                        else p
                        for p in packets
                    )
                    for port, packets in result.outputs.ports.items()
                }
            ),
            result.drained,
        )
        return result, monotonic()

    def _advance_endings(self):
        # A finite branch must not wait for a still-live microphone. Flush calls
        # can perform ASR/inference/IPC, so they use the worker pool too.
        if not self.ended:
            return
        for node in self.graph.nodes:
            key = node.node_id
            if key in self.ended:
                continue
            if key in self.ending_jobs:
                future, submitted = self.ending_jobs[key]
                if not future.done():
                    if monotonic() - submitted > self.node_deadlines[key]:
                        raise self._deadline_fault(key, "module_flush", monotonic() - submitted)
                    continue
                result, finished = future.result()
                if finished - submitted > self.node_deadlines[key]:
                    raise self._deadline_fault(key, "module_flush", finished - submitted)
                del self.ending_jobs[key]
                self.in_flight.pop(key, None)
                self._route(key, result.outputs)
                if result.drained:
                    self._flush_edges(key)
                    self.ended.add(key)
                    continue
            if (
                self.producers[key] <= self.ended
                and key not in self.inbox
                and not self.pending[key]
                and key not in self.async_jobs
                and (key not in self.merge_timings or self.merge_timings[key].next_due is None)
                and (key not in self.async_nodes or self._free_async_workers() > 0)
            ):
                submitted = monotonic()
                pool = self.async_pool if key in self.async_nodes else self.pool
                future = pool.submit(self._flush_node, key)
                self.ending_jobs[key] = (future, submitted)
                self.in_flight[key] = future

    def end_sources(self, sources):
        """End only these sources and poll their tails without blocking other branches."""
        with self.lock:
            if self.state != "running":
                raise GraphRuntimeError("endpoint EOS requires running")
            try:
                self._begin_endings(sources)
                self._pump()
                return self._take()
            except _StopRequested:
                self.completed.clear()
                return {}
            except Exception as exc:
                self.state = "failed"
                self.completed.clear()
                raise GraphRuntimeError("DAG endpoint EOS failed") from exc

    def flush_endpoints(self):
        with self.lock:
            if self.state == "stopped":
                return {}
            if self.state != "running":
                raise GraphRuntimeError("DAG flush requires running")
            self.state = "draining"
            deadline = monotonic() + max((self.deadline, *self.node_deadlines.values()))
            try:
                self._begin_endings(tuple(self.sources))
                while not set(self.plan_nodes) <= self.ended:
                    if monotonic() > deadline:
                        raise GraphRuntimeError("bounded EOS analysis deadline exceeded")
                    self._pump(True, deadline)
                    if self.ending_jobs:
                        # Wait for one known live flush, rather than busy-polling.
                        future, _ = next(iter(self.ending_jobs.values()))
                        future.result(timeout=max(0.001, deadline - monotonic()))
                for adapter in self.adapters.values():
                    adapter.stop()
                self.state = "stopped"
                return self._take()
            except Exception as exc:
                self.state = "failed"
                self.completed.clear()
                raise GraphRuntimeError("DAG EOS failed") from exc

    def reset(self, stream):
        with self.lock:
            self._collect(True, monotonic() + self.deadline)
            deadline = monotonic() + max((self.deadline, *self.node_deadlines.values()))
            for future, _ in self.ending_jobs.values():
                future.result(timeout=max(0.001, deadline - monotonic()))
            self.ending_jobs.clear()
            self.ended.clear()
            self.generation += 1
            self.pending.clear()
            self.queued_at.clear()
            self.call_timings.clear()
            self.output_progress.clear()
            self.inbox.clear()
            self.completed.clear()
            for chain in self.chains.values():
                chain.reset()
            for aligner in self.aligners.values():
                aligner.reset("epoch")
            for a in self.adapters.values():
                a.reset("epoch")
                a.start(stream)
            self.stream = stream
            self.input_next, self.sink_next = {}, {}
            self.output_next.clear()
            self.playout_time = None
            self.merge_incidents.clear()
            self.merge_warnings.clear()
            self.observations.clear()
            self.module_monitors.clear()
            self.state = "running"

    def monitor_report(self):
        with self.lock:
            now = monotonic()
            return {
                "nodes": [
                    {
                        "id": key,
                        "module_id": node.registration.manifest.module_id,
                        "observation": {
                            **{
                                k: v
                                for k, v in self.observations.get(key, {}).items()
                                if k != "received_at"
                            },
                            "age_seconds": now - self.observations[key]["received_at"]
                            if key in self.observations
                            else None,
                        },
                        "gate": {
                            **{
                                k: v
                                for k, v in self.module_monitors.get(key, {}).items()
                                if k != "received_at"
                            },
                            "age_seconds": now - self.module_monitors[key]["received_at"]
                            if key in self.module_monitors
                            else None,
                        },
                    }
                    for key, node in self.plan_nodes.items()
                ],
                "edges": [
                    {"from": e.source, "to": e.target}
                    for e in self.graph.edges
                    if e.kind in {"metadata", "control"}
                ],
            }

    def update_parameters(self, node_id, change, *, expected_revision):
        with self.lock:
            self.adapters[node_id].update_parameters(change, expected_revision=expected_revision)

    def report(self):
        with self.lock:
            report = self.graph.report()
            report.update(
                state=self.state,
                mode=self.mode,
                input_frames=self.input_frames,
                output_frames=self.output_frames,
                ended_sources=sorted(set(self.sources) & self.ended),
                ended_sinks=sorted(self.ended_sinks),
                ending_nodes=sorted(self.ending_jobs),
                merge_warnings=[warning.copy() for warning in self.merge_warnings],
                nodes=[
                    {
                        "id": key,
                        "parameter_revision": a.parameter_revision,
                        "latency_seconds": float(self.latencies[key].seconds),
                        "service_time_seconds": dict(
                            zip(
                                ("p50", "p95", "p99"),
                                map(float, np.quantile(list(self.service[key]), [0.5, 0.95, 0.99]))
                                if self.service[key]
                                else (0.0, 0.0, 0.0),
                                strict=True,
                            )
                        ),
                        "async_job_id": self.async_jobs.get(key, (None, None, None))[2],
                        "queue_wait_seconds": self._quantiles(self.waits[key]),
                        "service_rtf": self._quantiles(self.rtfs[key]),
                        "pending_frames": sum(
                            getattr(p, "frames", 0)
                            for b in self.pending[key]
                            for values in b.ports.values()
                            for p in values
                        ),
                        "request_status": {
                            name.removeprefix("request_"): value
                            for name, value in self.module_monitors.get(key, {}).items()
                            if name
                            in {"request_successes", "request_failures", "request_error_code"}
                        },
                    }
                    for key, a in self.adapters.items()
                ],
                delay_aligners=[
                    {"from": e.source, "to": e.target, "frames": d.delay_frames}
                    for e, d in self.aligners.items()
                ],
            )
            return report

    @staticmethod
    def _quantiles(values):
        return dict(
            zip(
                ("p50", "p95", "p99"),
                map(float, np.quantile(list(values), [0.5, 0.95, 0.99])) if values else (0, 0, 0),
                strict=True,
            )
        )

    def close(self):
        with self.lock:
            if self.state == "disposed":
                return
            for key, a in self.adapters.items():
                job = self.in_flight.get(key)
                if job and not job.done():
                    job.add_done_callback(lambda _, adapter=a: adapter.dispose())
                else:
                    a.dispose()
            for c in self.chains.values():
                c.dispose()
            self.pool.shutdown(wait=False, cancel_futures=True)
            self.async_pool.shutdown(wait=False, cancel_futures=True)
            self.pending.clear()
            self.queued_at.clear()
            self.inbox.clear()
            self.completed.clear()
            self.state = "disposed"

    def __enter__(self):
        self.prepare()
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()

"""Prepared graph transactions, block-boundary activation and crash-safe LKG/SafeGraph."""

import copy
import json
import uuid
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from fractions import Fraction
from functools import reduce
from math import ceil, gcd
from pathlib import Path
from threading import RLock
from time import monotonic
from weakref import WeakKeyDictionary

import numpy as np

from .diagnostics import failure_summary, record
from .external_services import ExternalServices
from .graph.endpoints import ENDPOINT_TYPES
from .graph.execution import compile_graph, create_runtime
from .profiles import AssetStore, ProfileStore
from .resources import ResourcePool, reservation_bytes, session_key
from .sdk import AudioFormat, AudioPacket, MetadataPacket, PortBundle, StreamContext
from .sdk.errors import public_error_code
from .storage import StateStore


def adapters(runtime):
    if hasattr(runtime, "adapters"):
        return runtime.adapters
    return {
        stage.node_id: node.adapter
        for stage, node in zip(runtime.graph.stages, runtime.nodes, strict=True)
        if hasattr(node, "adapter")
    }


class SafeGraph:
    def __init__(self, input_format, output_format, *, idle=False):
        self.input_format, self.output_format = input_format, output_format
        self.idle = idle  # Normal device-stop suspension, not an audio runtime failure.
        self.stream = None
        self.origin = None
        self.input_frames = self.output_frames = 0

    def process(self, p):
        token = (p.stream_id, p.epoch_id)
        if token != self.stream:
            self.stream = token
            self.origin = p.media_start
            self.input_frames = self.output_frames = 0
        self.input_frames += p.frames
        total = self.input_frames * self.output_format.sample_rate // self.input_format.sample_rate
        count = total - self.output_frames
        start = self.origin + Fraction(self.output_frames, self.output_format.sample_rate)
        self.output_frames = total
        return (
            (
                p.with_samples(
                    np.zeros((count, self.output_format.channels), np.float32),
                    format=self.output_format,
                    media_start=start,
                ),
            )
            if count
            else ()
        )

    def close(self):
        pass

    def report(self):
        return {
            "state": "idle" if self.idle else "safe",
            "failure_policy": "mute",
            "output_frames": self.output_frames,
        }

    def process_endpoints(self, inputs, *, playout_time=None):
        # Named device sinks render silence while their queues are empty. There
        # is no single input clock from which to fabricate every sink's PCM.
        return {}


@dataclass
class Transaction:
    id: str
    expected_revision: int
    compiled: object = None
    runtime: object = None
    policy: str = "warm"
    state: str = "VALIDATING"
    error: str | None = None
    error_code: str | None = None
    failure: dict | None = None
    history: list = field(default_factory=list)
    snapshot_context: dict = field(default_factory=dict)

    def transition(self, state, error=None):
        self.state = state
        self.error = error
        self.history.append({"state": state, "at": monotonic(), "error": error})

    def report(self):
        return {
            "transaction_id": self.id,
            "state": self.state,
            "error": self.error,
            "error_code": self.error_code,
            **({"failure": self.failure} if self.failure else {}),
            "policy": self.policy,
            "expected_revision": self.expected_revision,
            "target_revision": self.compiled.revision if self.compiled else None,
            "hash": self.compiled.graph_hash if self.compiled else None,
            "history": list(self.history),
        }


@dataclass(frozen=True)
class ParameterUpdate:
    before: int
    saved_settings: dict | None
    preset_id: str | None


class TransactionManager:
    def __init__(
        self,
        registry,
        *,
        root=None,
        state_directory=None,
        input_format=None,
        output_format=None,
        mode="realtime",
        resource_budget=None,
        probe_frames=4096,
        runtime_factory=None,
    ):
        self.registry = registry
        self.input_format = input_format or AudioFormat(16000)
        self.output_format = output_format or self.input_format
        self.mode = mode
        self.store = StateStore(root, state_directory=state_directory)
        self.profiles = ProfileStore(self.store.root)
        self.assets = AssetStore(self.store.root)
        self.pool = ResourcePool(resource_budget)
        self.services = ExternalServices()
        self.lock = RLock()
        self.control = ThreadPoolExecutor(1, thread_name_prefix="obmic-control")
        self.runtime_factory = runtime_factory or create_runtime
        self.probe_frames = probe_frames
        self.active = SafeGraph(self.input_format, self.output_format)
        self.compiled = None
        self.stable_revision = 0
        self.epoch = 0
        self.transactions = {}
        self.pending = None
        self.verifying = None
        self.previous = None
        self.persistence = None
        # Scope queued changes and the persistent baseline to the actual adapter.
        self.hot = WeakKeyDictionary()
        self.temporary_baselines = WeakKeyDictionary()
        self.temporary_presets = WeakKeyDictionary()
        self.events = deque(maxlen=128)
        self.graph_name = None
        self.source_token = None
        self.closed = False

    @property
    def revision(self):
        return self.compiled.revision if self.compiled else 0

    def diagnostic_context(self, plan=None):
        plan = plan or self.compiled
        return {
            "graph_id": plan.graph_id if plan else None,
            "graph_name": self.graph_name,
            "revision": plan.revision if plan else None,
            "epoch": self.epoch,
        }

    def _record_graph_error(self, event, exc, *, phase, code, plan=None, **fields):
        summary = failure_summary(exc, code=code, phase=phase)
        record(event, error=exc, **self.diagnostic_context(plan), **summary, **fields)
        return summary

    def _record_safe_graph(self, exc, phase):
        summary = self._record_graph_error(
            "graph_failed", exc, phase=phase, code="graph_execution_failed"
        )
        self.events.append(
            {
                "kind": "safe_graph",
                "error": type(exc).__name__,
                "error_code": public_error_code(exc),
                "epoch": self.epoch,
                "failure": summary,
            }
        )

    def snapshot_definition(self):
        with self.lock:
            if not self.compiled:
                return None
            graph = self.compiled.definition
            saved = self.store.load_stable() if isinstance(self.active, SafeGraph) else None
            overrides = (
                saved.get("parameters", {})
                if saved
                and (saved["graph"]["graph_id"], saved["graph"]["revision"])
                == (self.compiled.graph_id, self.revision)
                else {}
            )
            for node in graph["nodes"]:
                if node["id"] in overrides:
                    node["settings"] = copy.deepcopy(overrides[node["id"]]["settings"])
                    if overrides[node["id"]].get("preset_id"):
                        node["preset_id"] = overrides[node["id"]]["preset_id"]
            if not isinstance(self.active, SafeGraph):
                for node in graph["nodes"]:
                    target = adapters(self.active).get(node["id"])
                    if target:
                        node["settings"] = dict(
                            self.temporary_baselines.get(target, target.settings)
                        )
                        if target.parameter_preset_id:
                            node["preset_id"] = target.parameter_preset_id
            return graph

    def snapshot_context(self):
        """Keep user configuration identity across automatic device-format preparation."""
        with self.lock:
            saved = self.store.load_stable()
            context = copy.deepcopy(saved.get("context", {})) if saved else {}
            if "settings" not in context or self.compiled is None:
                return context
            for node in self.snapshot_definition()["nodes"]:
                if node["type"] in ENDPOINT_TYPES:
                    continue
                values = node.get("settings", {})
                if not values:
                    continue
                registration = self.registry.get(node["type"], node.get("module_version"))
                # Preserve automatic model bindings separately from user choices.
                for key, prop in registration.settings_schema.get("properties", {}).items():
                    if prop.get("apply_policy") == "hot" and key in values:
                        context["settings"].setdefault(node["id"], {})[key] = values[key]
            return context

    def capabilities(self, node):
        available = {
            "asset.read": self.assets.resolve,
            "profile.read": self.profiles.artifact,
            "resource.acquire": self.pool.acquire_session,
            "service.acquire": self.services.acquire,
        }
        return {
            key: available[key]
            for key in node.registration.manifest.document["permissions"]
            if key in available
        }

    def requirements(self, compiled):
        result = {}
        plans = (
            compiled.nodes
            if hasattr(compiled, "nodes")
            else [s for s in compiled.stages if s.registration]
        )
        for node in plans:
            config = (
                json.loads(node.settings_json)
                if hasattr(node, "settings_json")
                else node.parameters
            )
            if config.get("model_asset"):
                owner = (
                    config.get("profile_id", "")
                    if node.registration.manifest.module_id == "org.obliviousmic.bsrnn"
                    else ""
                )
                path = self.assets.resolve(config["model_asset"], owner)
            elif node.registration.manifest.module_id == "org.obliviousmic.bsrnn" and config.get(
                "profile_id"
            ):
                path = self.profiles.artifact(config["profile_id"], "baked_core")
            elif config.get("model_path"):
                path = Path(config["model_path"])
            else:
                continue
            result[session_key(path, config)] = reservation_bytes(path, config)
        return result

    def _prepare(self, compiled):
        runtime = self.runtime_factory(compiled, mode=self.mode, capabilities=self.capabilities)
        try:
            runtime.prepare()
            runtime.start(StreamContext("probe", 0))
            if hasattr(compiled, "sources"):

                def check(outputs):
                    if any(
                        not np.isfinite(p.samples).all()
                        for bundle in outputs.values()
                        for packets in bundle.ports.values()
                        for p in packets
                        if isinstance(p, AudioPacket)
                    ):
                        raise ValueError("health probe output is non-finite")

                formats = {
                    key: AudioFormat(**endpoint["format"])
                    for key, endpoint in compiled.sources.items()
                    if endpoint["kind"] == "audio"
                }
                # Cover an integral number of samples on every negotiated grid,
                # including internal down/up-sampling paths. Equal source rates
                # alone can round one Merge branch short by a sample at EOS.
                rates = {fmt.sample_rate for fmt in formats.values()}
                rates.update(
                    fmt.sample_rate
                    for node in compiled.nodes
                    for direction in ("inputs", "outputs")
                    for fmt in node.formats(direction).values()
                )
                rates.update(
                    endpoint["format"]["sample_rate"]
                    for endpoint in compiled.sinks.values()
                    if endpoint["kind"] == "audio"
                )
                # Text-only graphs still require no dummy audio input.
                common_rate = reduce(gcd, rates, 0) if formats else 0
                duration = (
                    Fraction(
                        ceil(
                            Fraction(self.probe_frames, self.input_format.sample_rate) * common_rate
                        ),
                        common_rate,
                    )
                    if common_rate
                    else Fraction(0)
                )
                positions = dict.fromkeys(formats, 0)
                totals = {key: int(duration * fmt.sample_rate) for key, fmt in formats.items()}
                while any(positions[key] < totals[key] for key in formats):
                    for key, fmt in formats.items():
                        count = min(compiled.max_input_frames, totals[key] - positions[key])
                        if not count:
                            continue
                        packet = AudioPacket(
                            np.zeros((count, fmt.channels), np.float32),
                            fmt,
                            Fraction(positions[key], fmt.sample_rate),
                            "probe",
                        )
                        check(runtime.process_endpoints({key: PortBundle.audio(packet)}))
                        positions[key] += count
                check(runtime.flush_endpoints())
                runtime.reset(StreamContext("prepared", 1))
                return runtime
            total = 0
            while total < self.probe_frames:
                count = min(compiled.max_input_frames, self.probe_frames - total)
                p = AudioPacket(
                    np.zeros((count, self.input_format.channels), np.float32),
                    self.input_format,
                    Fraction(total, self.input_format.sample_rate),
                    "probe",
                )
                outputs = runtime.process(p)
                if any(not np.isfinite(p.samples).all() for p in outputs):
                    raise ValueError("health probe output is non-finite")
                total += count
            runtime.flush()
            runtime.reset(StreamContext("prepared", 1))
            return runtime
        except Exception:
            runtime.close()
            raise

    def stage(
        self,
        graph,
        *,
        expected_revision,
        policy="warm",
        input_formats=None,
        output_formats=None,
        snapshot_context=None,
    ):
        if policy not in {"warm", "cold"}:
            raise ValueError("swap policy must be warm/cold")
        tx = Transaction(uuid.uuid4().hex, expected_revision, policy=policy)
        tx.snapshot_context = copy.deepcopy(snapshot_context or {})
        with self.lock:
            if self.closed or self.pending or self.verifying or expected_revision != self.revision:
                raise ValueError("graph revision conflict or transaction already pending")
            if any(
                t.state
                in {
                    "VALIDATING",
                    "RESOURCE_CHECK",
                    "PREPARING",
                    "READY",
                    "COMMIT_REQUESTED",
                    "SWITCHING",
                    "VERIFYING",
                }
                for t in self.transactions.values()
            ):
                raise ValueError("another prepared transaction must be committed or cancelled")
            while len(self.transactions) >= 128:
                del self.transactions[next(iter(self.transactions))]
            self.transactions[tx.id] = tx
        try:
            tx.compiled = compile_graph(
                graph,
                self.registry,
                input_formats if input_formats is not None else self.input_format,
                negotiated_output_format=output_formats
                if output_formats is not None
                else self.output_format,
            )
            if tx.compiled.revision <= expected_revision:
                raise ValueError("graph revision must advance")
            tx.transition("RESOURCE_CHECK")
            fits = self.pool.can_fit(self.requirements(tx.compiled))
            if not fits and policy == "warm":
                raise MemoryError("no_memory_for_warm_swap")
            if fits:
                tx.transition("PREPARING")
                tx.runtime = self._prepare(tx.compiled)
            with self.lock:
                if expected_revision != self.revision:
                    raise ValueError("graph revision changed during prepare")
                tx.transition("READY")
            return tx
        except Exception as exc:
            phase = tx.state
            if tx.runtime:
                tx.runtime.close()
            tx.error_code = public_error_code(exc) or (
                "no_memory_for_warm_swap"
                if isinstance(exc, MemoryError)
                else {
                    "VALIDATING": "graph_validation_failed",
                    "RESOURCE_CHECK": "graph_resource_check_failed",
                    "PREPARING": "graph_prepare_failed",
                }.get(tx.state, "graph_apply_failed")
            )
            tx.transition(
                "REJECTED", str(exc) if isinstance(exc, MemoryError) else type(exc).__name__
            )
            tx.failure = self._record_graph_error(
                "graph_apply_failed",
                exc,
                phase=phase,
                code=tx.error_code,
                plan=tx.compiled,
                transaction_id=tx.id,
            )
            tx.error_code = tx.failure["reason"]
            return tx

    def request_commit(self, txid, *, idle=False):
        tx = self.transactions[txid]
        with self.lock:
            if (
                tx.state != "READY"
                or tx.expected_revision != self.revision
                or self.pending
                or self.verifying
            ):
                raise ValueError("transaction is not ready/current")
            if (
                not idle
                and self.compiled
                and (
                    getattr(self.compiled, "endpoints_json", None)
                    != getattr(tx.compiled, "endpoints_json", None)
                )
            ):
                raise ValueError("endpoint changes require idle graph activation")
            tx.transition("COMMIT_REQUESTED")
        if tx.runtime is None:
            # Cold preparation runs on the caller/control plane; the worker sees silence.
            with self.lock:
                old = self.active
                old_plan = self.compiled
                self.active = SafeGraph(self.input_format, self.output_format)
                tx.transition("SWITCHING")
            old.close()
            self.pool.clear_unused()
            try:
                tx.runtime = self._prepare(tx.compiled)
            except Exception as exc:
                self._record_graph_error(
                    "graph_apply_failed",
                    exc,
                    phase="cold_prepare",
                    code="graph_prepare_failed",
                    plan=tx.compiled,
                    transaction_id=tx.id,
                )
                tx.transition("ROLLBACK_REQUESTED", type(exc).__name__)
                try:
                    restored = (
                        self._prepare(old_plan)
                        if old_plan
                        else SafeGraph(self.input_format, self.output_format)
                    )
                    with self.lock:
                        self.active = restored
                    tx.transition("ROLLED_BACK")
                except Exception:
                    tx.transition("SAFE_GRAPH")
                return tx
        with self.lock:
            self.pending = tx
            if idle:
                self._switch(StreamContext("main", self.epoch + 1))
        if idle:
            self.finish_idle_transaction(tx.id)
        return tx

    def finish_idle_transaction(self, txid):
        """Finish a requested transaction after the device worker has stopped."""
        with self.lock:
            tx = self.transactions[txid]
            if self.pending is tx:
                self._switch(StreamContext("main", self.epoch + 1))
            if self.verifying is not tx:
                return tx
            persistence = self.persistence
        try:
            if persistence is not None:
                persistence.result()
            else:
                self.store.save_stable(tx.compiled, context=tx.snapshot_context)
            with self.lock:
                if self.verifying is tx:
                    self._finish_commit()
        except Exception as exc:
            with self.lock:
                if self.verifying is tx:
                    tx.error_code = public_error_code(exc) or "graph_persistence_failed"
                    self._record_graph_error(
                        "graph_apply_failed",
                        exc,
                        phase="persistence",
                        code=tx.error_code,
                        plan=tx.compiled,
                        transaction_id=tx.id,
                    )
                    self._rollback(type(exc).__name__)
        return tx

    def _switch(self, stream):
        tx = self.pending
        self.pending = None
        self.previous = (self.active, self.compiled)
        self.epoch += 1
        self.active = tx.runtime
        self.compiled = tx.compiled
        self.verifying = tx
        tx.transition("SWITCHING")
        self.active.reset(StreamContext(stream.stream_id, self.epoch))
        tx.transition("VERIFYING")

    def _finish_commit(self):
        tx = self.verifying
        self.stable_revision = tx.compiled.revision
        tx.transition("COMMITTED")
        record("graph_applied", **self.diagnostic_context(), transaction_id=tx.id)
        old = self.previous[0] if self.previous else None
        self.previous = self.verifying = self.persistence = None
        if old:
            self.control.submit(old.close)

    def _rollback(self, error, *, cause=None, phase="verification"):
        tx = self.verifying
        if cause is not None:
            self._record_graph_error(
                "graph_apply_failed",
                cause,
                phase=phase,
                code="graph_apply_failed",
                plan=tx.compiled,
                transaction_id=tx.id,
            )
        tx.transition("ROLLBACK_REQUESTED", error)
        failed = self.active
        if self.previous:
            self.active, self.compiled = self.previous
            tx.transition(
                "SAFE_GRAPH"
                if isinstance(self.active, SafeGraph) and not self.active.idle
                else "ROLLED_BACK"
            )
        else:
            self.active = SafeGraph(self.input_format, self.output_format)
            tx.transition("SAFE_GRAPH")
        self.previous = self.verifying = self.persistence = None
        record(
            "graph_apply_rollback",
            **self.diagnostic_context(tx.compiled),
            transaction_id=tx.id,
            outcome=tx.state,
        )
        self.control.submit(failed.close)
        if (
            isinstance(self.active, SafeGraph)
            and not self.active.idle
            and self.compiled is not None
        ):
            self.control.submit(self._cold_restore, self.compiled, tx)

    def _cold_restore(self, plan, tx):
        try:
            self.pool.clear_unused()
            runtime = self._prepare(plan)
            with self.lock:
                if not self.closed and isinstance(self.active, SafeGraph) and self.compiled is plan:
                    self.active = runtime
                    tx.transition("ROLLED_BACK")
                else:
                    runtime.close()
        except Exception:
            tx.transition("SAFE_GRAPH")

    def cancel(self, txid):
        with self.lock:
            tx = self.transactions[txid]
            if tx.state != "READY":
                raise ValueError("only a prepared draft can be cancelled")
            tx.transition("CANCELLED")
        if tx.runtime:
            tx.runtime.close()
        return tx

    def _ensure_stream(self, runtime, stream_id, epoch):
        if isinstance(runtime, SafeGraph):
            return
        context = runtime.stream if hasattr(runtime, "stream") else runtime._stream
        if context is None or context.stream_id != stream_id or context.epoch_id != epoch:
            runtime.reset(StreamContext(stream_id, epoch))

    def _packet(self, p, epoch):
        return p.with_samples(
            p.samples, epoch_id=epoch, flags=p.flags - frozenset({"discontinuity"})
        )

    def process(self, packet):
        with self.lock:
            if self.closed:
                raise RuntimeError("manager is closed")
            plan = self.pending.compiled if self.pending else self.compiled
            if (
                plan
                and hasattr(plan, "sources")
                and (
                    len(plan.sources) != 1
                    or len(plan.sinks) != 1
                    or any(
                        e["kind"] != "audio" for e in (*plan.sources.values(), *plan.sinks.values())
                    )
                )
            ):
                raise ValueError("typed or multiple endpoints require process_endpoints")
            token = (packet.stream_id, packet.epoch_id)
            if self.source_token is not None and token != self.source_token:
                if "discontinuity" not in packet.flags or (
                    token[0] == self.source_token[0] and token[1] <= self.source_token[1]
                ):
                    raise ValueError("source epoch change is unmarked/stale")
                self.epoch += 1
                if not isinstance(self.active, SafeGraph):
                    self.active.reset(StreamContext(packet.stream_id, self.epoch))
            self.source_token = token
            if self.pending:
                self._switch(StreamContext(packet.stream_id, self.epoch + 1))
            if self.persistence and self.persistence.done():
                try:
                    self.persistence.result()
                    self._finish_commit()
                except Exception as exc:
                    self._rollback(type(exc).__name__, cause=exc, phase="persistence")
            try:
                self._ensure_stream(self.active, packet.stream_id, self.epoch)
                output = self.active.process(self._packet(packet, self.epoch))
                if self.verifying:
                    # Keep the old graph's PTS/state current until persistent verification finishes.
                    if self.previous and not isinstance(self.previous[0], SafeGraph):
                        old = self.previous[0]
                        old_epoch = (
                            old.stream.epoch_id if hasattr(old, "stream") else old._stream.epoch_id
                        )
                        old.process(self._packet(packet, old_epoch))
                    if self.persistence is None:
                        self.persistence = self.control.submit(
                            self.store.save_stable,
                            self.compiled,
                            context=self.verifying.snapshot_context,
                        )
                    # New epochs do not inherit uncertain/private audio from a prior graph.
                    output = tuple(p.with_samples(np.zeros_like(p.samples)) for p in output)
                self._observe_hot()
                return output
            except Exception as exc:
                if self.verifying:
                    self._rollback(type(exc).__name__, cause=exc)
                    if not isinstance(self.active, SafeGraph):
                        try:
                            old_context = (
                                self.active.stream
                                if hasattr(self.active, "stream")
                                else self.active._stream
                            )
                            resumed = self.active.process(
                                self._packet(packet, old_context.epoch_id)
                            )
                            self.epoch = old_context.epoch_id
                            return tuple(p.with_samples(np.zeros_like(p.samples)) for p in resumed)
                        except Exception as resume_error:
                            old = self.active
                            self._record_safe_graph(resume_error, "graph_resume")
                            self.active = SafeGraph(self.input_format, self.output_format)
                            self.control.submit(old.close)
                else:
                    failed = self.active
                    self._record_safe_graph(exc, "graph_process")
                    self.active = SafeGraph(self.input_format, self.output_format)
                    self.control.submit(failed.close)
                # Privacy is preserved even if rollback itself must reprepare on the control plane.
                return SafeGraph(self.input_format, self.output_format).process(
                    self._packet(packet, self.epoch)
                )

    @staticmethod
    def _endpoint_packets(inputs, epoch):
        return {
            key: PortBundle(
                {
                    port: tuple(
                        p.with_samples(p.samples, epoch_id=epoch, flags=p.flags - {"discontinuity"})
                        if isinstance(p, AudioPacket)
                        else replace(p, epoch_id=epoch)
                        for p in packets
                    )
                    for port, packets in bundle.ports.items()
                }
            )
            for key, bundle in inputs.items()
        }

    @staticmethod
    def _mute_endpoints(outputs):
        # Transcript/control data must not escape an uncertain candidate graph.
        return {
            key: PortBundle(
                {
                    port: tuple(
                        p.with_samples(np.zeros_like(p.samples))
                        for p in packets
                        if isinstance(p, AudioPacket)
                    )
                    for port, packets in bundle.ports.items()
                }
            )
            for key, bundle in outputs.items()
        }

    def reset_endpoints(self, stream):
        with self.lock:
            if not isinstance(stream, StreamContext):
                raise ValueError("endpoint reset requires StreamContext")
            if self.closed or self.pending or self.verifying:
                raise ValueError("endpoint reset unavailable during graph switch/close")
            token = (stream.stream_id, stream.epoch_id)
            if (
                self.source_token
                and token[0] == self.source_token[0]
                and token[1] <= self.source_token[1]
            ):
                raise ValueError("endpoint epoch must advance")
            self.source_token = token
            self.epoch += 1
            if not isinstance(self.active, SafeGraph):
                self.active.reset(StreamContext(stream.stream_id, self.epoch))

    def process_endpoints(self, inputs, *, playout_time=None):
        with self.lock:
            if self.closed:
                raise RuntimeError("manager is closed")
            plan = self.pending.compiled if self.pending else self.compiled
            if plan is not None and not hasattr(plan, "sources"):
                raise ValueError("named endpoint processing requires a DAG graph")
            tokens = set()
            marked = False
            for key, bundle in inputs.items():
                if not isinstance(bundle, PortBundle) or (plan and key not in plan.sources):
                    raise ValueError("unknown or invalid source endpoint")
                for packets in bundle.ports.values():
                    for packet in packets:
                        if not isinstance(packet, (AudioPacket, MetadataPacket)):
                            raise ValueError("source endpoint requires audio or metadata packets")
                        tokens.add((packet.stream_id, packet.epoch_id))
                        marked |= (
                            isinstance(packet, AudioPacket) and "discontinuity" in packet.flags
                        )
            if len(tokens) > 1:
                raise ValueError("named inputs must share one stream epoch")
            token = next(iter(tokens), self.source_token or ("main", 0))
            if self.source_token is not None and token != self.source_token:
                if (
                    not marked
                    or (plan and len(plan.sources) > 1)
                    or (token[0] == self.source_token[0] and token[1] <= self.source_token[1])
                ):
                    raise ValueError("multi-input epoch change requires reset_endpoints")
                self.epoch += 1
                if not isinstance(self.active, SafeGraph):
                    self.active.reset(StreamContext(token[0], self.epoch))
            self.source_token = token
            if self.pending:
                self._switch(StreamContext(token[0], self.epoch + 1))
            if self.persistence and self.persistence.done():
                try:
                    self.persistence.result()
                    self._finish_commit()
                except Exception as exc:
                    self._rollback(type(exc).__name__, cause=exc, phase="persistence")
            clock = {"playout_time": playout_time} if playout_time is not None else {}
            try:
                self._ensure_stream(self.active, token[0], self.epoch)
                output = self.active.process_endpoints(
                    self._endpoint_packets(inputs, self.epoch), **clock
                )
                if self.verifying:
                    if self.previous and not isinstance(self.previous[0], SafeGraph):
                        old = self.previous[0]
                        old.process_endpoints(
                            self._endpoint_packets(inputs, old.stream.epoch_id), **clock
                        )
                    if self.persistence is None:
                        self.persistence = self.control.submit(
                            self.store.save_stable,
                            self.compiled,
                            context=self.verifying.snapshot_context,
                        )
                    output = self._mute_endpoints(output)
                self._observe_hot()
                return output
            except Exception as exc:
                if self.verifying:
                    self._rollback(type(exc).__name__, cause=exc)
                    if not isinstance(self.active, SafeGraph):
                        try:
                            epoch = self.active.stream.epoch_id
                            resumed = self.active.process_endpoints(
                                self._endpoint_packets(inputs, epoch), **clock
                            )
                            self.epoch = epoch
                            return self._mute_endpoints(resumed)
                        except Exception as resume_error:
                            old = self.active
                            self._record_safe_graph(resume_error, "graph_resume")
                            self.active = SafeGraph(self.input_format, self.output_format)
                            self.control.submit(old.close)
                else:
                    failed = self.active
                    self._record_safe_graph(exc, "graph_process")
                    self.active = SafeGraph(self.input_format, self.output_format)
                    self.control.submit(failed.close)
                return {}

    def end_sources(self, sources):
        """Close finite inputs in the stable named session, keeping other inputs live."""
        with self.lock:
            if (
                self.closed
                or self.pending
                or self.verifying
                or isinstance(self.active, SafeGraph)
                or not hasattr(self.active, "end_sources")
            ):
                raise ValueError("endpoint EOS requires a stable DAG session")
            if not isinstance(sources, (list, tuple, set, frozenset)) or any(
                key not in self.compiled.sources for key in sources
            ):
                raise ValueError("EOS requires known source endpoint IDs")
            self.source_token = self.source_token or ("main", 0)
            self._ensure_stream(self.active, self.source_token[0], self.epoch)
            try:
                return self.active.end_sources(sources)
            except Exception as exc:
                failed = self.active
                self._record_safe_graph(exc, "graph_end_sources")
                self.active = SafeGraph(self.input_format, self.output_format)
                self.control.submit(failed.close)
                raise

    def _parameter_target(self, node_id):
        if self.verifying or self.pending:
            raise ValueError("live_parameters_graph_switching")
        if isinstance(self.active, SafeGraph):
            raise ValueError("live_parameters_inactive")
        target = adapters(self.active).get(node_id)
        if target is None:
            raise ValueError("live_parameters_node_not_applied")
        return target

    def parameter_state(self, node_id):
        with self.lock:
            target = self._parameter_target(node_id)
            return {
                "settings": dict(target.settings),
                "parameter_revision": target.parameter_revision,
                "preset_id": target.parameter_preset_id
                or next(
                    (
                        n.get("preset_id")
                        for n in self.compiled.definition["nodes"]
                        if n["id"] == node_id
                    ),
                    None,
                ),
            }

    def update_parameters(
        self, node_id, change, *, expected_revision, preset_id=None, persist=True
    ):
        with self.lock:
            target = self._parameter_target(node_id)
            settings = dict(target.settings)
            baseline = self.temporary_baselines.get(target, settings)
            saved = target.registration.settings({**baseline, **change}) if persist else None
            self.active.update_parameters(node_id, change, expected_revision=expected_revision)
            self.hot[target] = ParameterUpdate(expected_revision, saved, preset_id)
            if not persist:
                self.temporary_baselines.setdefault(target, settings)
            if preset_id is not None:
                # Cloud nodes may receive no more messages before shutdown.
                # Persist the validated next-request configuration now, without
                # waiting for another process call or modifying an in-flight one.
                self.store.save_parameters(
                    self.compiled.graph_id,
                    self.revision,
                    node_id,
                    {
                        "parameter_revision": expected_revision + 1,
                        "settings": saved,
                        "preset_id": preset_id,
                        "effective_from": None,
                        "pending": True,
                    },
                )
                self.temporary_presets.pop(target, None)

    def _observe_hot(self):
        if not self.hot or isinstance(self.active, SafeGraph):
            return
        for key, target in adapters(self.active).items():
            update = self.hot.get(target)
            if update is None or target.parameter_revision <= update.before:
                continue
            preset_id = update.preset_id or target.parameter_preset_id
            if preset_id:
                target.parameter_preset_id = preset_id
            media = target.last_parameter_media
            event = {
                "parameter_revision": target.parameter_revision,
                "effective_from": [media.numerator, media.denominator]
                if media is not None
                else None,
            }
            if preset_id:
                event["preset_id"] = preset_id
            if update.saved_settings is not None:
                if target in self.temporary_baselines:
                    self.temporary_baselines[target] = update.saved_settings
                self.control.submit(
                    self.store.save_parameters,
                    self.compiled.graph_id,
                    self.revision,
                    key,
                    {**event, "settings": update.saved_settings},
                )
            self.events.append({"kind": "parameters_applied", "node_id": key, **event})
            del self.hot[target]

    def restore(self):
        record = self.store.load_stable()
        if record is None:
            return None
        graph = record["graph"]
        # Resolve the exact saved module versions even if a newer version is active.
        from .sdk import ModuleRegistry

        locked_registry = ModuleRegistry()
        for saved in record["compiled"]["modules"]:
            manifest = saved["manifest"]
            try:
                locked_registry.get(manifest["module_id"], manifest["module_version"])
            except ValueError:
                locked_registry.register(
                    self.registry.get(manifest["module_id"], manifest["module_version"])
                )
        endpoints = record["compiled"].get("endpoints")
        inputs = (
            {
                key: AudioFormat(**item["format"])
                for key, item in endpoints["inputs"].items()
                if item["kind"] == "audio"
            }
            if endpoints is not None
            else self.input_format
        )
        outputs = (
            {
                key: AudioFormat(**item["format"])
                for key, item in endpoints["outputs"].items()
                if item["kind"] == "audio"
            }
            if endpoints is not None
            else self.output_format
        )
        base = compile_graph(graph, locked_registry, inputs, negotiated_output_format=outputs)
        if base.graph_hash != record["compiled"]["hash"]:
            raise ValueError("installed modules/format changed from LKG")
        for n in graph["nodes"]:
            override = self.store.parameters(graph["graph_id"], graph["revision"], n["id"])
            if override:
                n["settings"] = override["settings"]
                if override.get("preset_id"):
                    n["preset_id"] = override["preset_id"]
        runtime = self._prepare(
            compile_graph(
                graph,
                locked_registry,
                inputs,
                negotiated_output_format=outputs,
            )
        )
        with self.lock:
            self.active.close()
            self.active = runtime
            self.compiled = runtime.graph
            self.epoch = 1
            self.stable_revision = self.revision
            for key, target in adapters(runtime).items():
                saved = self.store.parameters(graph["graph_id"], graph["revision"], key)
                if saved:
                    target.parameter_revision = saved["parameter_revision"]
                    target.parameter_preset_id = saved.get("preset_id")
        return self.compiled

    def report(self):
        with self.lock:
            return {
                "active_revision": self.revision,
                "last_known_good_revision": self.stable_revision,
                "epoch": self.epoch,
                "runtime": self.active.report(),
                "resources": self.pool.report(),
                "external_services": self.services.report(),
                "transactions": [t.report() for t in list(self.transactions.values())[-128:]],
                "events": list(self.events),
            }

    def close(self):
        with self.lock:
            if self.closed:
                return
            self.closed = True
            runtimes = [self.active] + ([self.previous[0]] if self.previous else [])
            for tx in self.transactions.values():
                if tx.runtime and tx.runtime not in runtimes:
                    runtimes.append(tx.runtime)
            for runtime in runtimes:
                runtime.close()
        self.control.shutdown(wait=True, cancel_futures=False)
        self.pool.clear_unused()
        self.services.close()

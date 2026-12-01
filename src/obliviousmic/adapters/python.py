"""Serialize trusted Python module calls and enforce the Module API v1 contract."""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
from math import isfinite
from threading import RLock
from typing import Any

from obliviousmic.live_controls import normalize_live_controls
from obliviousmic.sdk.contracts import (
    AudioPacket,
    ControlEvent,
    FlushResult,
    Latency,
    MetadataPacket,
    PortBundle,
    PrepareContext,
    StreamContext,
)
from obliviousmic.sdk.errors import PublicModuleError
from obliviousmic.sdk.manifest import Manifest, ModuleRegistration


class State(StrEnum):
    CREATED = "created"
    PREPARING = "preparing"
    READY = "ready"
    RUNNING = "running"
    DRAINING = "draining"
    STOPPED = "stopped"
    FAILED = "failed"
    DISPOSED = "disposed"


class LifecycleError(RuntimeError):
    pass


class ModuleExecutionError(RuntimeError):
    pass


class ContractAdapter:
    """No OS sandbox and no protection against native extensions crashing.

    Call from a graph worker, never from a device callback. The lock enforces
    non-reentrancy even when a caller accidentally submits work concurrently.
    """

    def __init__(self, registration: ModuleRegistration, node_instance_id: str) -> None:
        self.registration = registration
        self.manifest = registration.manifest
        self.node_instance_id = node_instance_id
        self.state = State.CREATED
        self._lock = RLock()
        self._parameter_lock = RLock()
        self._module = registration.factory()
        try:
            if Manifest(self._module.describe()).document != self.manifest.document:
                raise ValueError("describe() does not match registered manifest")
        except Exception:
            self._module.dispose()
            raise
        self.settings: dict[str, Any] = {}
        self.parameter_revision = 0
        self.parameter_preset_id = None
        self.last_parameter_media = None
        self._pending: dict | None = None
        self._context: PrepareContext | None = None
        self._stream: StreamContext | None = None
        self._flush_calls = 0
        self._tail_frames = 0
        self._drained = False

    def _require(self, *states: State) -> None:
        if self.state not in states:
            raise LifecycleError(f"{self.node_instance_id}: {self.state}, expected {states}")

    def _call(self, method: str, *args: Any) -> Any:
        try:
            return getattr(self._module, method)(*args)
        except Exception as exc:
            self.state = State.FAILED
            raise ModuleExecutionError(f"{self.node_instance_id}.{method} failed") from exc

    def prepare(self, context: PrepareContext, settings: Mapping[str, Any]) -> None:
        with self._lock:
            self._require(State.CREATED, State.STOPPED)
            if context.node_instance_id != self.node_instance_id:
                raise ValueError("prepare context instance mismatch")
            if not self.manifest.processing[f"{context.mode}_capable"]:
                raise ValueError(f"module does not support {context.mode}")
            declared = set(self.manifest.document.get("permissions", []))
            if set(context.capabilities) - declared:
                raise ValueError("undeclared capability in prepare context")
            for direction in ("inputs", "outputs"):
                formats = getattr(context, direction)
                expected = {
                    key
                    for key, port in self.manifest.ports(direction).items()
                    if port["kind"] == "audio"
                }
                required = {
                    key
                    for key, port in self.manifest.ports(direction).items()
                    if port["kind"] == "audio" and not port.get("optional")
                }
                if not required <= set(formats) <= expected:
                    raise ValueError(
                        f"{direction}: connected audio ports require negotiated formats"
                    )
                for port_id, fmt in formats.items():
                    self.manifest.check_format(direction, port_id, fmt)
            merged = self.registration.settings(settings)
            self.state = State.PREPARING
            self._call("prepare", context, merged)
            self._context = context
            self.settings = merged
            self.parameter_revision = 0
            self._pending = None
            self.state = State.READY

    def start(self, stream: StreamContext) -> None:
        with self._lock:
            self._require(State.READY)
            self._call("start", stream)
            self._stream = stream
            self._flush_calls = self._tail_frames = 0
            self._drained = False
            self.state = State.RUNNING

    def _bundle(self, bundle: PortBundle, direction: str) -> PortBundle:
        if not isinstance(bundle, PortBundle):
            raise TypeError("module must exchange PortBundle objects")
        ports = self.manifest.ports(direction)
        result = {}
        for key, packets in bundle.ports.items():
            if key not in ports:
                raise ValueError(f"unknown {direction} port: {key}")
            kind = ports[key]["kind"]
            expected = {"audio": AudioPacket, "metadata": MetadataPacket, "control": ControlEvent}
            for packet in packets:
                if not isinstance(packet, expected[kind]):
                    raise ValueError(f"{key}: expected {kind} packet")
                if self._stream is not None and (
                    packet.stream_id != self._stream.stream_id
                    or packet.epoch_id != self._stream.epoch_id
                ):
                    raise ValueError(f"{key}: stream/epoch mismatch")
                if isinstance(packet, AudioPacket):
                    assert self._context is not None
                    if packet.format != getattr(self._context, direction)[key]:
                        raise ValueError(f"{key}: packet differs from negotiated format")
                    if direction == "inputs":
                        proc = self.manifest.processing
                        partial = "eos_partial" in packet.flags and proc.get("allow_partial_eos")
                        required = proc.get("exact_block_frames")
                        if packet.frames > proc["maximum_block_frames"] or (
                            not partial
                            and (
                                packet.frames < proc["minimum_block_frames"]
                                or required is not None
                                and packet.frames != required
                            )
                        ):
                            raise ValueError(f"{key}: input violates declared block constraints")
            result[key] = tuple(
                packet.readonly() if isinstance(packet, AudioPacket) else packet
                for packet in packets
            )
        return PortBundle(result)

    def process(self, bundle: PortBundle) -> PortBundle:
        with self._lock:
            self._require(State.RUNNING)
            checked = self._bundle(bundle, "inputs")
            with self._parameter_lock:
                if self._pending is not None:
                    positions = [
                        p.media_start
                        for values in checked.ports.values()
                        for p in values
                        if isinstance(p, AudioPacket)
                    ]
                    self._call("update_parameters", self._pending)
                    self.settings = {**self.settings, **self._pending}
                    self.parameter_revision += 1
                    self.last_parameter_media = min(positions) if positions else None
                    self._pending = None
            outputs = self._call("process", checked)
            try:
                return self._bundle(outputs, "outputs")
            except Exception as exc:
                self.state = State.FAILED
                raise ModuleExecutionError(f"{self.node_instance_id}: invalid outputs") from exc

    def check_parameters(self, change: Mapping[str, Any], *, expected_revision: int) -> None:
        """Validate without waiting for process(); optional module hooks must be pure."""
        with self._parameter_lock:
            self._require(State.READY, State.RUNNING)
            if expected_revision != self.parameter_revision or self._pending is not None:
                raise ValueError("parameter revision conflict or pending change")
            props = self.registration.settings_schema.get("properties", {})
            if any(props.get(key, {}).get("apply_policy") != "hot" for key in change):
                raise ValueError("parameter requires reprepare/restart or is unknown")
            merged = self.registration.settings({**self.settings, **change})
            validate = getattr(self._module, "validate_parameters", None)
            if callable(validate):
                validate(merged)

    def update_parameters(self, change: Mapping[str, Any], *, expected_revision: int) -> None:
        # A cloud process call may take seconds. Never hold the graph's control
        # lock while waiting for that call's adapter lock.
        with self._parameter_lock:
            self.check_parameters(change, expected_revision=expected_revision)
            self._pending = dict(change)

    def report_latency(self) -> Latency:
        with self._lock:
            self._require(State.READY, State.RUNNING, State.DRAINING)
            latency = self._call("report_latency")
            if not isinstance(latency, Latency):
                self.state = State.FAILED
                raise ModuleExecutionError("module returned invalid latency")
            return latency

    def report_monitor(self) -> dict:
        """Optional bounded scalar telemetry; never changes lifecycle on failure."""
        with self._lock:
            hook = getattr(self._module, "report_monitor", None)
            if not callable(hook):
                return {}
            try:
                values = hook()
                if not isinstance(values, dict) or len(values) > 32:
                    return {}
                result = {
                    key: value
                    for key, value in values.items()
                    if isinstance(key, str)
                    and len(key) <= 64
                    and (
                        value is None
                        or type(value) is bool
                        or (type(value) in (int, float) and isfinite(value))
                        or (
                            key == "reason"
                            and value
                            in {
                                "waiting",
                                "open",
                                "low_confidence",
                                "veto",
                                "silence",
                                "decision_timeout",
                                "control_timeout",
                                "onset_buffering",
                                "manual_open",
                                "manual_closed",
                                "attack",
                            }
                        )
                    )
                }
                if isinstance(values.get("request_error_code"), str):
                    try:
                        result["request_error_code"] = PublicModuleError(
                            values["request_error_code"]
                        ).code
                    except ValueError:
                        pass
                return result
            except Exception:
                return {}

    def describe_live_controls(self) -> dict[str, Any] | None:
        """Optional declarative live controls; never blocks process() or alters lifecycle."""
        with self._parameter_lock:
            if self.state not in {State.READY, State.RUNNING}:
                return None
            hook = getattr(self._module, "describe_live_controls", None)
            if not callable(hook):
                return None
            effective = {**self.settings, **(self._pending or {})}
            revision = self.parameter_revision
            pending = self._pending is not None
        try:
            raw = hook()
        except Exception:
            return None
        return normalize_live_controls(
            raw,
            node_id=self.node_instance_id,
            registration=self.registration,
            settings=effective,
            parameter_revision=revision,
            pending=pending,
        )

    def flush(self) -> FlushResult:
        with self._lock:
            self._require(State.RUNNING, State.DRAINING)
            if self._drained:
                return FlushResult()
            self.state = State.DRAINING
            self._flush_calls += 1
            proc = self.manifest.processing
            if self._flush_calls > proc["max_flush_calls"]:
                self.state = State.FAILED
                raise ModuleExecutionError("EOS exceeded max_flush_calls")
            result = self._call("flush")
            try:
                if not isinstance(result, FlushResult) or type(result.drained) is not bool:
                    raise TypeError("flush must return FlushResult with boolean drained")
                outputs = self._bundle(result.outputs, "outputs")
                self._tail_frames += sum(
                    packet.frames
                    for packets in outputs.ports.values()
                    for packet in packets
                    if isinstance(packet, AudioPacket)
                )
                if self._tail_frames > proc["max_tail_frames"]:
                    raise ValueError("EOS exceeded max_tail_frames")
            except Exception as exc:
                self.state = State.FAILED
                raise ModuleExecutionError(f"{self.node_instance_id}: invalid flush") from exc
            self._drained = result.drained
            return FlushResult(outputs, self._drained)

    def reset(self, reason: str) -> None:
        with self._lock:
            self._require(State.READY, State.RUNNING, State.DRAINING, State.STOPPED, State.FAILED)
            if self._context is None:
                raise LifecycleError("a failed prepare requires dispose, not reset")
            self._call("reset", reason)
            self._stream = None
            # Configuration survives a stream restart; epoch-local controls do not.
            self._flush_calls = self._tail_frames = 0
            self._drained = False
            self.state = State.READY

    def stop(self) -> None:
        with self._lock:
            self._require(State.READY, State.RUNNING, State.DRAINING, State.FAILED)
            self._call("stop")
            self.state = State.STOPPED

    def dispose(self) -> None:
        with self._lock:
            if self.state == State.DISPOSED:
                return
            try:
                self._call("dispose")
            finally:
                self.state = State.DISPOSED
                self._context = self._stream = self._pending = None


class PythonAdapter(ContractAdapter):
    def __init__(self, registration, node_instance_id):
        if registration.manifest.document["runtime"]["kind"] != "python":
            raise ValueError("PythonAdapter requires a Python module")
        super().__init__(registration, node_instance_id)

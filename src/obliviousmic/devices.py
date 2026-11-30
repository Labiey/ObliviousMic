"""Bounded device I/O and level statistics; graphs run outside native callbacks."""

import json
import os
import subprocess
import sys
from fractions import Fraction
from functools import wraps
from threading import Event, RLock, Thread
from time import monotonic

from .audio_buffers import CaptureQueue, OutputRing, PlaybackGovernor
from .audio_clock import DeviceClockAdapter
from .audio_levels import LevelMeter
from .audio_scheduling import AudioScheduling
from .device_control import DeviceControl
from .device_identity import SELECTION_ERRORS, inventory, resolve_device
from .diagnostics import RuntimeFault, failure_summary, record
from .sdk import AudioFormat, AudioPacket, StreamContext
from .storage import atomic_json, contained

DEVICE_OPEN_TIMEOUT = 30
PROBE_STAGES = {
    "initializing",
    "opening_output",
    "opening_input",
    "closing_output",
    "closing_input",
    "ready",
    "failed",
}


def probe_progress(output):
    """Only expose structured phase data, never arbitrary child output."""
    if isinstance(output, bytes):
        output = output.decode("utf-8", errors="replace")
    progress = {}
    for line in (output or "").splitlines():
        try:
            entry = json.loads(line)
            elapsed = entry.get("elapsed_seconds")
            if entry.get("stage") in PROBE_STAGES and isinstance(elapsed, (int, float)):
                progress = {"stage": entry["stage"], "elapsed_seconds": round(elapsed, 3)}
                if entry.get("error_code") in SELECTION_ERRORS:
                    progress["error_code"] = entry["error_code"]
        except (ValueError, AttributeError, TypeError):
            continue
    return progress


def serialized(method):
    @wraps(method)
    def operation(self, *args, **kwargs):
        def invoke():
            with self.control_lock:
                return method(self, *args, **kwargs)

        control = self.device_control
        if control is not None and control.is_current:
            return invoke()
        if not self.native_backend or sys.platform != "win32":
            return invoke()
        with self.dispatch_lock:
            if self.device_control is None:
                self.device_control = DeviceControl()
            control = self.device_control
            try:
                return control.call(invoke)
            finally:
                if (
                    self.state not in {"running", "starting", "stopping"}
                    and not self._has_streams()
                ):
                    control.close()
                    self.device_control = None

    return operation


class DeviceHost:
    def __init__(
        self, manager, backend=None, blocks=64, *, prefill_seconds=0.14, prefill_timeout=2.0
    ):
        if not 0 <= prefill_seconds <= 0.2 or prefill_timeout <= 0:
            raise ValueError("invalid device prefill limits")
        self.prefill_seconds, self.prefill_timeout = prefill_seconds, prefill_timeout
        self.native_backend = backend is None
        if backend is None:
            import sounddevice as backend
        self.backend = backend
        self.manager = manager
        self.control_lock = RLock()
        self.dispatch_lock, self.device_control = RLock(), None
        self.blocks = blocks
        self.routes = {
            "input_device": None,
            "output_device": None,
            "sample_rate": manager.input_format.sample_rate,
            "output_sample_rate": manager.output_format.sample_rate,
            "channels": manager.input_format.channels,
            "output_channels": manager.output_format.channels,
        }
        self.state = "stopped"
        route_file = contained(manager.store.state, "device_routes.json")
        if route_file.exists():
            self.routes.update(json.loads(route_file.read_text("utf-8"))["routes"])
        self.error = None
        self.failure = None
        self.open_diagnostics = None
        self.stop_event = Event()
        self.wake = Event()
        self.input_stream = self.output_stream = self.worker = None
        self.epoch = 0
        self.muted = True
        self._reset_metrics()

    def _reset_metrics(self):
        self.input_level = LevelMeter(self.manager.input_format.channels)
        self.output_level = LevelMeter(self.manager.output_format.channels)
        self.overruns = self.underruns = self.processed = 0
        self.input_status_events = self.dropped_input_frames = 0
        self.output_status_events = self.driver_output_underflows = 0
        self.software_underruns = self.missing_output_frames = 0
        self.output_requested_frames = self.output_played_frames = 0
        self.enqueued_output_frames = self.dropped_output_frames = 0
        self.prefill = {"state": "not_started", "wait_seconds": 0, "frames": 0}
        self.stream_latencies = {"input_seconds": None, "output_seconds": None}
        self.input_callback_max_frames = self.output_callback_max_frames = 0

    def list(self):
        return inventory(self.backend, stable=self.native_backend)

    def _resolve_device(self, selection, direction):
        return resolve_device(
            self.backend, selection, direction, allow_index=not self.native_backend
        )

    @serialized
    def refresh_inventory(self):
        from .sdk import PublicModuleError

        if self.state in {"starting", "running", "stopping"} or self._has_streams():
            raise PublicModuleError("device_refresh_busy")
        try:
            initialized = getattr(self.backend, "_initialized", 1)
            if hasattr(self.backend, "_terminate") and hasattr(self.backend, "_initialize"):
                if initialized not in {0, 1}:
                    raise ValueError("unowned audio initialization references")
                if initialized:
                    self.backend._terminate()
                self.backend._initialize()
            return self.list()
        except Exception:
            raise PublicModuleError("device_refresh_failed") from None

    def _negotiate(self, device, rate, channels, direction):
        device = self._resolve_device(device, direction)
        info = self.backend.query_devices(device, direction)
        check = getattr(self.backend, "check_" + direction + "_settings")
        for candidate in dict.fromkeys((rate, int(info["default_samplerate"]), 48000, 44100)):
            try:
                check(device=device, samplerate=candidate, channels=channels, dtype="float32")
                return candidate
            except Exception:
                continue
        raise ValueError("device has no compatible negotiated format")

    @serialized
    def configure(self, routes):
        if self.state in {"starting", "running", "stopping"}:
            raise ValueError("stop devices before changing routes")
        permitted = set(self.routes)
        if set(routes) - permitted:
            raise ValueError("unknown device route setting")
        new = {**self.routes, **routes}
        for key in ("sample_rate", "output_sample_rate"):
            if type(new[key]) is not int or not 8000 <= new[key] <= 192000:
                raise ValueError("invalid device rate")
        for key in ("channels", "output_channels"):
            if type(new[key]) is not int or not 1 <= new[key] <= 8:
                raise ValueError("invalid device channels")
        source_rate = self._negotiate(
            new["input_device"], new["sample_rate"], new["channels"], "input"
        )
        output_rate = self._negotiate(
            new["output_device"], new["output_sample_rate"], new["output_channels"], "output"
        )
        before = (self.manager.input_format, self.manager.output_format)
        route_file = contained(self.manager.store.state, "device_routes.json")
        old_routes = json.loads(route_file.read_text("utf-8")) if route_file.exists() else None
        self.manager.input_format = AudioFormat(source_rate, new["channels"])
        self.manager.output_format = AudioFormat(output_rate, new["output_channels"])
        try:
            if self.manager.compiled:
                definition = self.manager.snapshot_definition()
                definition["revision"] = self.manager.revision + 1
                sink = next(
                    n for n in definition["nodes"] if n["id"] == self.manager.compiled.sink_id
                )
                sink["settings"] = {
                    "sample_rate": new["output_sample_rate"],
                    "channels": new["output_channels"],
                }
                context = self.manager.snapshot_context()
                if context:
                    context["routes"] = dict(new)
                tx = self.manager.stage(
                    definition, expected_revision=self.manager.revision, snapshot_context=context
                )
                if tx.state != "READY":
                    raise ValueError("graph cannot be prepared for the chosen devices")
            atomic_json(
                route_file,
                {
                    "routes": new,
                    "input_format": {"sample_rate": source_rate, "channels": new["channels"]},
                    "negotiated_output_rate": output_rate,
                },
            )
            if self.manager.compiled:
                self.manager.request_commit(tx.id, idle=True)
                if tx.state != "COMMITTED":
                    raise ValueError("device graph transaction failed")
            else:
                from .transactions import SafeGraph

                self.manager.active = SafeGraph(
                    self.manager.input_format, self.manager.output_format
                )
            self.routes = new
            return self.report()
        except Exception:
            self.manager.input_format, self.manager.output_format = before
            if old_routes:
                atomic_json(route_file, old_routes)
            else:
                route_file.unlink(missing_ok=True)
            raise

    @serialized
    def start(self):
        if self.state == "running":
            return self.report()
        if self.worker and self.worker.is_alive():
            raise ValueError("previous audio worker has not stopped")
        if hasattr(sys, "_is_gil_enabled") and not sys._is_gil_enabled():
            raise RuntimeError("device callbacks require a GIL-enabled Python interpreter")
        if self.manager.compiled is None or self.manager.active.report()["state"] == "safe":
            raise ValueError("apply a healthy graph before starting devices")
        # Validate every explicit identity before a probe can touch any device.
        self._resolve_device(self.routes["input_device"], "input")
        self._resolve_device(self.routes["output_device"], "output")
        self.failure = None
        if self.native_backend:
            started = monotonic()
            self.open_diagnostics = None
            try:
                self.open_diagnostics = self._preflight()
            except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as exc:
                self.state = "error"
                self.muted = True
                self.error = (
                    "device_open_timeout"
                    if isinstance(exc, subprocess.TimeoutExpired)
                    else "device_open_failed"
                )
                self.error = probe_progress(exc.stdout).get("error_code", self.error)
                self.open_diagnostics = {
                    **probe_progress(exc.stdout),
                    "total_seconds": round(monotonic() - started, 3),
                    "deadline_seconds": DEVICE_OPEN_TIMEOUT,
                }
                self._record_failure(
                    self.error, "device_open", exc, diagnostics=self.open_diagnostics
                )
                if self.error in SELECTION_ERRORS:
                    from .sdk import PublicModuleError

                    raise PublicModuleError(self.error) from exc
                raise ValueError(self.error) from exc
        self.state = "starting"
        self.error = None
        self.stop_event.clear()
        self.epoch += 1
        fmt = self.manager.input_format
        self.block = max(1, fmt.sample_rate // 100)
        self.capture = CaptureQueue(self.blocks, self.block, fmt.channels)
        self.position = 0
        self._reset_metrics()
        self.output = OutputRing(
            self.manager.output_format.sample_rate * 2, self.manager.output_format.channels
        )
        self.governor = PlaybackGovernor(self.manager.output_format.sample_rate)
        self.clock_adapter = DeviceClockAdapter(
            self.manager.output_format.sample_rate, self.manager.output_format.channels
        )
        self.scheduling = AudioScheduling()
        self.output_ready = Event()
        prefill_frames = round(self.manager.output_format.sample_rate * self.prefill_seconds)
        self.muted = False
        self.manager.source_token = None
        self.manager.epoch += 1
        self.manager.active.reset(StreamContext("main", self.manager.epoch))

        def capture(indata, frames, _time, status):
            self.input_level.update(indata)
            position = self.position
            self.position += frames
            self.input_callback_max_frames = max(self.input_callback_max_frames, frames)
            accepted, dropped = 0, 0
            # Native callback quanta may vary. Publish bounded worker packets
            # instead of rejecting an otherwise valid larger device callback.
            for offset in range(0, frames, self.block):
                part = indata[offset : offset + self.block]
                if self.capture.push(part, position + offset):
                    accepted += len(part)
                else:
                    dropped += len(part)
            if status:
                self.input_status_events += 1
            self.dropped_input_frames += dropped
            if status or dropped:
                self.overruns += 1
            if accepted:
                self.wake.set()

        def playback(outdata, frames, _time, status):
            if self.muted:
                outdata.fill(0)
                return
            self.output_callback_max_frames = max(self.output_callback_max_frames, frames)
            copied = self.governor.pull_into(self.output, outdata, monotonic())
            self.output_requested_frames += frames
            self.output_played_frames += copied
            if status:
                self.output_status_events += 1
                self.driver_output_underflows += int(
                    bool(getattr(status, "output_underflow", False))
                )
            if copied < frames:
                self.software_underruns += 1
                self.missing_output_frames += frames - copied
            if copied < frames or status:
                self.underruns += 1
            self.output_level.update(outdata)

        def finished():
            if not self.stop_event.is_set():
                self.state = "error"
                self.error = "device_disconnected"
                self.muted = True
                self.stop_event.set()
                self.wake.set()

        try:
            self.output_stream = self.backend.OutputStream(
                device=self._resolve_device(self.routes["output_device"], "output"),
                samplerate=self.manager.output_format.sample_rate,
                channels=self.manager.output_format.channels,
                dtype="float32",
                blocksize=0,
                latency="low",
                callback=playback,
                finished_callback=finished,
            )
            self.input_stream = self.backend.InputStream(
                device=self._resolve_device(self.routes["input_device"], "input"),
                samplerate=fmt.sample_rate,
                channels=fmt.channels,
                dtype="float32",
                blocksize=0,
                latency="low",
                callback=capture,
                finished_callback=finished,
            )
            self.stream_latencies = {
                "input_seconds": getattr(self.input_stream, "latency", None),
                "output_seconds": getattr(self.output_stream, "latency", None),
            }
            self.worker = Thread(target=self._run, name="obmic-audio-worker", daemon=True)
            self.worker.start()
            self.input_stream.start()
            wait_started = monotonic()
            self.prefill["state"] = "waiting" if prefill_frames else "skipped"
            try:
                while prefill_frames and not self.output_ready.is_set():
                    if self.stop_event.is_set():
                        raise ValueError(self.error or "device_start_cancelled")
                    remaining = self.prefill_timeout - (monotonic() - wait_started)
                    if remaining <= 0:
                        self.error = "output_prefill_timeout"
                        self.prefill["state"] = "timeout"
                        raise ValueError(self.error)
                    self.output_ready.wait(min(0.05, remaining))
            finally:
                self.prefill.update(
                    wait_seconds=round(monotonic() - wait_started, 3), frames=self.output.count
                )
            if self.stop_event.is_set():
                raise ValueError(self.error or "device_start_cancelled")
            if prefill_frames:
                self.prefill["state"] = "ready"
            self.output_stream.start()
            if self.stop_event.is_set():
                raise ValueError(self.error or "device_start_cancelled")
            self.state = "running"
            record("device_session_start", **self.manager.diagnostic_context())
            return self.report()
        except Exception as exc:
            error = self.error or "device_start_failed"
            if not self.failure:
                self._record_failure(error, "device_open", exc)
            self.stop()
            self.state = "error"
            self.error = error
            raise

    def _record_failure(self, code, phase, exc=None, **details):
        self.failure = failure_summary(exc, code=code, phase=phase)
        if "endpoint" in details:
            self.failure["endpoint"] = details.pop("endpoint")
        record(
            "device_session_failed",
            error=exc,
            **self.manager.diagnostic_context(),
            **self.failure,
            **details,
        )

    def _preflight(self):
        # Use the actual interpreter rather than Windows' venv launcher, so
        # subprocess timeout kills the process blocked inside the driver itself.
        bootstrap = (
            "import sys,runpy;sys.path[:0]="
            + repr(sys.path)
            + ";runpy.run_module('obliviousmic.device_probe',run_name='__main__')"
        )
        options = {
            "input_device": self.routes["input_device"],
            "output_device": self.routes["output_device"],
            "input_rate": self.manager.input_format.sample_rate,
            "output_rate": self.manager.output_format.sample_rate,
            "input_channels": self.manager.input_format.channels,
            "output_channels": self.manager.output_format.channels,
            "block": 0,
        }
        # A first open can take over 8 s even with OwnerMic's known-good options,
        # including waiting for a local microphone permission prompt.
        result = subprocess.run(
            [
                getattr(sys, "_base_executable", sys.executable),
                "-c",
                bootstrap,
                json.dumps(options),
            ],
            timeout=DEVICE_OPEN_TIMEOUT,
            check=True,
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        return {**probe_progress(result.stdout), "deadline_seconds": DEVICE_OPEN_TIMEOUT}

    def _run(self):
        with self.scheduling:
            self._run_audio()

    def _run_audio(self):
        expected = 0
        graph_epoch = self.manager.epoch
        last_check = monotonic()
        while not self.stop_event.is_set():
            self.wake.wait(0.05)
            self.wake.clear()
            while not self.stop_event.is_set():
                captured = self.capture.take()
                if captured is None:
                    break
                start, samples = captured
                count = len(samples)
                flags = frozenset()
                if start != expected:
                    self.epoch += 1
                    flags = frozenset({"discontinuity"})
                expected = start + count
                try:
                    output = self.manager.process(
                        AudioPacket(
                            samples,
                            self.manager.input_format,
                            Fraction(start, self.manager.input_format.sample_rate),
                            epoch_id=self.epoch,
                            flags=flags,
                        )
                    )
                    if graph_epoch != self.manager.epoch:
                        self.output.discard_pending()
                        self.clock_adapter.reset()
                        graph_epoch = self.manager.epoch
                    for packet in output:
                        samples = self.clock_adapter.process(
                            packet.samples,
                            queued_frames=self.output.count,
                            now=monotonic(),
                            active=self.state == "running",
                        )
                        if not self.output.push(samples):
                            self.overruns += 1
                            self.dropped_output_frames += len(samples)
                            raise RuntimeFault(
                                "playback_buffer_overflow",
                                queued_frames=self.output.count,
                                capacity_frames=self.output.capacity,
                                incoming_frames=len(samples),
                            )
                        self.enqueued_output_frames += len(samples)
                        if self.output.count >= round(
                            self.manager.output_format.sample_rate * self.prefill_seconds
                        ):
                            self.output_ready.set()
                    self.processed += count
                except Exception as exc:
                    self.muted = True
                    self.state = "error"
                    self.error = type(exc).__name__
                    self._record_failure(self.error, "device_worker", exc)
                    self.stop_event.set()
                    break
            if monotonic() - last_check > 1:
                last_check = monotonic()
                if self.input_stream and not self.input_stream.active:
                    self.muted = True
                    self.error = "input_device_unavailable"
                    self._record_failure(self.error, "device_callback", endpoint="input")
                    self.state = "error"
                    self.stop_event.set()

        # The control plane owns native handle teardown. On a spontaneous
        # worker fault it may be idle, in which case this terminating worker can
        # own cleanup. If start/stop already owns it, that caller will clean up;
        # never race two Pa_StopStream/Pa_CloseStream calls or wait for a lock
        # while its owner is joining this worker.
        self._schedule_failed_cleanup()

    def _has_streams(self):
        return self.input_stream is not None or self.output_stream is not None

    def _schedule_failed_cleanup(self):
        if self.state != "error" or not self._has_streams():
            return
        control = self.device_control
        if control is not None and not control.is_current:
            # Never wait here: the owner might be joining this audio worker.
            control.submit(self._failed_cleanup)
        else:
            self._failed_cleanup()

    def _failed_cleanup(self):
        if self.state == "error" and self.control_lock.acquire(False):
            try:
                if self.state == "error":
                    self._close_streams()
            finally:
                self.control_lock.release()

    def _stream_call(self, stream, operation):
        if stream:
            try:
                getattr(stream, operation)()
            except Exception:
                self.error = self.error or "device_stop_failed"

    def _close_streams(self, *, input_stopped=False):
        if not input_stopped:
            self._stream_call(self.input_stream, "stop")
        self._stream_call(self.output_stream, "stop")
        self._stream_call(self.input_stream, "close")
        self._stream_call(self.output_stream, "close")
        self.input_stream = self.output_stream = None

    @serialized
    def stop(self):
        self.muted = True
        self.stop_event.set()
        self.wake.set()
        self.state = "stopping"
        # Stop capture, retire the inference worker, stop playback, then release
        # both native handles. This matches OwnerMic's lifetime ordering.
        self._stream_call(self.input_stream, "stop")
        if self.worker:
            self.worker.join(timeout=2)
            if self.worker.is_alive():
                self.state = "error"
                self.error = "audio_worker_still_stopping"
                return self.report()
        self._close_streams(input_stopped=True)
        self.state = "stopped"
        record("device_session_stop", **self.manager.diagnostic_context())
        return self.report()

    def levels(self):
        return [
            {
                "id": direction,
                "direction": direction,
                "device": self.routes[direction + "_device"],
                **meter.report(self.state == "running" and not self.muted),
            }
            for direction, meter in (("input", self.input_level), ("output", self.output_level))
        ]

    def report(self):
        return {
            "state": self.state,
            "error": self.error,
            "failure": self.failure,
            "open_diagnostics": self.open_diagnostics,
            "routes": dict(self.routes),
            "negotiated_input_rate": self.manager.input_format.sample_rate,
            "negotiated_output_rate": self.manager.output_format.sample_rate,
            "capture_buffer_blocks": self.capture.count if hasattr(self, "capture") else 0,
            "output_buffer_frames": self.output.count if hasattr(self, "output") else 0,
            "overruns": self.overruns,
            "underruns": self.underruns,
            "processed_frames": self.processed,
            "stream_options": {"blocksize": 0, "latency": "low", **self.stream_latencies},
            "audio_scheduling": self.scheduling.report() if hasattr(self, "scheduling") else None,
            "input_callback_max_frames": self.input_callback_max_frames,
            "output_callback_max_frames": self.output_callback_max_frames,
            "input_callback_frames": getattr(self, "position", 0),
            "input_status_events": self.input_status_events,
            "dropped_input_frames": self.dropped_input_frames,
            "prefill": dict(self.prefill),
            "clock_compensation": self.clock_adapter.report()
            if hasattr(self, "clock_adapter")
            else None,
            "playback_latency": self.governor.report() if hasattr(self, "governor") else None,
            "output_status_events": self.output_status_events,
            "driver_output_underflows": self.driver_output_underflows,
            "software_underruns": self.software_underruns,
            "missing_output_frames": self.missing_output_frames,
            "output_requested_frames": self.output_requested_frames,
            "output_played_frames": self.output_played_frames,
            "enqueued_output_frames": self.enqueued_output_frames,
            "dropped_output_frames": self.dropped_output_frames,
            "reset_discarded_frames": self.output.reset_discarded_frames
            if hasattr(self, "output")
            else 0,
        }

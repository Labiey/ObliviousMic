"""Named microphone/text inputs and independent bounded audio-device outputs."""

import json
import os
import subprocess
import sys
import uuid
from collections import defaultdict, deque
from fractions import Fraction
from queue import Empty, Full, Queue
from threading import Event, Lock, RLock, Thread
from time import monotonic

from .app_audio import APP_FORMAT, ApplicationStream
from .app_audio import settings as app_audio_settings
from .audio_buffers import CaptureQueue, OutputRing, PlaybackGovernor
from .audio_clock import CaptureClockAdapter, DeviceClockAdapter
from .audio_levels import LevelMeter
from .audio_scheduling import AudioScheduling
from .device_identity import SELECTION_ERRORS, validate_bindings
from .devices import DEVICE_OPEN_TIMEOUT, DeviceHost, probe_progress, serialized
from .diagnostics import RuntimeFault, enabled, failure_summary, record
from .graph.burst_budget import MAX_AUDIO_QUEUE_BYTES, burst_durations, frame_budget, timeline_edges
from .graph.dag_runtime import DAGRuntime
from .offline import FileSource
from .paced_file import PacedFile
from .sdk import AudioFormat, AudioPacket, PortBundle, PublicModuleError, StreamContext, TextSegment
from .sdk.errors import public_error_code
from .soundboard import FORMAT as SOUNDBOARD_FORMAT
from .soundboard import SoundboardLibrary, SoundboardStream
from .text_hotkey import parse_hotkey
from .text_overlay import TextOverlay, endpoint_settings
from .transactions import SafeGraph


class EndpointDeviceHost:
    """Control methods run outside callbacks. Only the worker invokes a graph.

    Sources can be paced files, microphones and text; sinks are devices or
    observed text/metadata. Devices are never silently
    substituted for a file endpoint. Stop mutes immediately and retires the runtime.
    """

    list = DeviceHost.list
    _negotiate = DeviceHost._negotiate
    _resolve_device = DeviceHost._resolve_device
    _schedule_failed_cleanup = DeviceHost._schedule_failed_cleanup
    _failed_cleanup = DeviceHost._failed_cleanup

    def __init__(
        self,
        manager,
        backend=None,
        *,
        blocks=256,
        overlay_factory=TextOverlay,
        application_factory=ApplicationStream,
        soundboard_factory=SoundboardStream,
        bindings=None,
        persist_bindings=None,
    ):
        if not 2 <= blocks <= 1024:
            raise ValueError("invalid capture queue bound")
        self.manager, self.blocks = manager, blocks
        self.native_backend = backend is None
        if backend is None:
            import sounddevice as backend
        self.backend = backend
        self.control_lock = RLock()
        self.dispatch_lock, self.device_control = RLock(), None
        self._cleanup_lock = Lock()
        self.state, self.error = "stopped", None
        self.stop_event, self.wake = Event(), Event()
        self.worker = None
        self.session_id = None
        self.session_runtime = None
        self.inputs, self.outputs = {}, {}
        self.source_diagnostics = {}
        self.files = {}
        self.ended_files = set()
        self.text_input = Queue(maxsize=64)
        self.closed_text_inputs = set()
        self.text_input_lock = RLock()
        self.overlay_factory = overlay_factory
        self.application_factory = application_factory
        self.soundboard_factory = soundboard_factory
        self.overlays = {}
        self.overlay_requests = Queue(maxsize=64)
        self.data = defaultdict(lambda: deque(maxlen=64))
        self.data_lock = RLock()
        self.data_counts, self.observer_drops = defaultdict(int), defaultdict(int)
        self.retired = []
        self.open_diagnostics = None
        self.failure_diagnostics = None
        self.failure = None
        self.worker_phase, self.worker_progress_at = "stopped", monotonic()
        self.playout_started_at = None
        self.worker_iterations = 0
        self.worker_last_ms = self.worker_max_ms = 0.0
        self.persist_bindings = persist_bindings
        self.bindings = (
            json.loads(json.dumps(bindings))
            if bindings is not None
            else {"inputs": {}, "outputs": {}}
        )

    @staticmethod
    def _device_endpoints(plan):
        software = {
            node["id"]
            for node in plan.definition["nodes"]
            if node["type"] in {"core.file_source", "core.app_capture", "core.soundboard"}
        }
        return {
            side: {
                key: endpoint
                for key, endpoint in endpoints.items()
                if endpoint["kind"] == "audio" and key not in software
            }
            for side, endpoints in (("inputs", plan.sources), ("outputs", plan.sinks))
        }

    def configure(self, bindings):
        """Remember explicit stable selections, including temporarily absent devices.

        This validates graph roles without opening or querying an audio device.
        Availability and format checks remain part of starting a session.
        """
        with self.control_lock:
            if self.state in {"running", "starting", "stopping"} or self.cleanup_pending:
                raise PublicModuleError("device_routes_busy")
            validate_bindings(bindings, allow_index=not self.native_backend)
            plan = self.manager.compiled
            if plan is None or not hasattr(plan, "sources"):
                raise ValueError("apply a DAG graph before saving device bindings")
            for side, expected in self._device_endpoints(plan).items():
                if bindings[side].keys() != expected.keys() or len(expected) > 8:
                    raise ValueError("bind every audio device endpoint exactly")
            saved = json.loads(json.dumps(bindings))
            if self.persist_bindings is not None:
                self.persist_bindings(saved)
            self.bindings = saved
            return self.report()

    def _formats(self, bindings, files):
        plan = self.manager.compiled
        if plan is None or not hasattr(plan, "sources"):
            raise ValueError("apply a DAG graph before starting named endpoints")
        kinds = {node["id"]: node["type"] for node in plan.definition["nodes"]}
        if any(
            kinds[key]
            not in {
                "core.source",
                "core.capture",
                "core.app_capture",
                "core.soundboard",
                "core.text_source",
                "core.file_source",
            }
            for key in plan.sources
        ) or any(
            kinds[key]
            not in {"core.sink", "core.device_sink", "core.text_sink", "core.metadata_sink"}
            for key in plan.sinks
        ):
            raise ValueError(
                "file outputs require an offline run; metadata sources need a custom host"
            )
        if set(files) != {key for key in plan.sources if kinds[key] == "core.file_source"}:
            raise ValueError("bind every file source exactly")
        if len(files) > 8 or any(
            not 8000 <= source.format.sample_rate <= 192000 or not 1 <= source.format.channels <= 8
            for source in files.values()
        ):
            raise ValueError("at most eight WAV/FLAC sources at 8–192 kHz and 1–8 channels")
        if not isinstance(bindings, dict) or set(bindings) != {"inputs", "outputs"}:
            raise ValueError("named device bindings require inputs and outputs")
        negotiated = {}
        for direction, audio in self._device_endpoints(plan).items():
            if not isinstance(bindings[direction], dict) or set(bindings[direction]) != set(audio):
                raise ValueError("bind every audio device endpoint exactly")
            if len(audio) > 8:
                raise ValueError("at most eight devices per direction are supported")
            formats, identities = {}, set()
            for key, endpoint in audio.items():
                device = bindings[direction][key]
                side = "input" if direction == "inputs" else "output"
                info = self.backend.query_devices(self._resolve_device(device, side), side)
                identity = (info["name"], info.get("hostapi", 0))
                if identity in identities:
                    raise ValueError(
                        "one device per endpoint; use output fan-out or Merge for a shared device"
                    )
                identities.add(identity)
                fmt = AudioFormat(**endpoint["format"])
                rate = self._negotiate(device, fmt.sample_rate, fmt.channels, side)
                formats[key] = AudioFormat(rate, fmt.channels)
            negotiated[direction] = (
                {
                    **formats,
                    **{key: source.format for key, source in files.items()},
                    **{key: APP_FORMAT for key in plan.sources if kinds[key] == "core.app_capture"},
                    **{
                        key: SOUNDBOARD_FORMAT
                        for key in plan.sources
                        if kinds[key] == "core.soundboard"
                    },
                }
                if direction == "inputs"
                else formats
            )
        return negotiated

    def _playback_budgets(self, plan):
        # Follow every edge: text -> TTS changes clocks and can burst even though
        # the graph still has a microphone source elsewhere.
        durations = burst_durations(plan)
        generated = dict.fromkeys(plan.sources, False)
        kinds = {node["id"]: node["type"] for node in plan.definition["nodes"]}
        paced = {key: kinds[key] == "core.file_source" for key in plan.sources}
        for node in plan.nodes:
            inputs = timeline_edges([edge for edge in plan.edges if edge.target == node.node_id])
            paced[node.node_id] = any(paced[edge.source] for edge in inputs)
            # Metadata-to-audio synthesis owns a playback clock. Propagate it
            # through audio edges so resampling or Loudness cannot erase that
            # distinction by retaining a flag only on the first output packet.
            generated[node.node_id] = bool(node.formats("outputs")) and (
                not node.formats("inputs")
                or any(generated[edge.source] for edge in inputs if edge.kind == "audio")
            )
        result = {}
        for key, endpoint in plan.sinks.items():
            if endpoint["kind"] != "audio":
                continue
            fmt = AudioFormat(**endpoint["format"])
            duration = durations[key]
            is_generated = any(
                generated[e.source] for e in plan.edges if e.target == key and e.kind == "audio"
            )
            result[key] = (
                frame_budget(duration + 2, fmt, 2 * fmt.sample_rate),
                bool(duration)
                or is_generated
                or any(paced[e.source] for e in plan.edges if e.target == key),
                is_generated,
            )
        if (
            sum(
                frames * AudioFormat(**plan.sinks[key]["format"]).channels * 4
                for key, (frames, _, _) in result.items()
            )
            > MAX_AUDIO_QUEUE_BYTES
        ):
            from .sdk import PublicModuleError

            raise PublicModuleError("audio_burst_memory_budget_exceeded")
        return result

    def _preflight(self, plan, bindings):
        routes = [
            {
                "direction": side,
                "device": bindings[direction][key],
                "rate": endpoint["format"]["sample_rate"],
                "channels": endpoint["format"]["channels"],
            }
            for direction, endpoints, side in (
                ("inputs", plan.sources, "input"),
                ("outputs", plan.sinks, "output"),
            )
            for key, endpoint in endpoints.items()
            if endpoint["kind"] == "audio" and key in bindings[direction]
        ]
        if not routes:
            return {"stage": "ready", "deadline_seconds": DEVICE_OPEN_TIMEOUT}
        bootstrap = (
            "import sys,runpy;sys.path[:0]="
            + repr(sys.path)
            + ";runpy.run_module('obliviousmic.device_probe',run_name='__main__')"
        )
        result = subprocess.run(
            [
                getattr(sys, "_base_executable", sys.executable),
                "-c",
                bootstrap,
                json.dumps({"routes": routes}),
            ],
            timeout=DEVICE_OPEN_TIMEOUT,
            check=True,
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        return {**probe_progress(result.stdout), "deadline_seconds": DEVICE_OPEN_TIMEOUT}

    @serialized
    def start(self, bindings=None, *, files=None, release_file=None):
        if self.state == "running":
            return self.report()
        if self.worker and self.worker.is_alive() or self.cleanup_pending:
            raise ValueError("previous named audio session is still stopping")
        if self.state == "error":
            # A fault can abort the old scheduler before its module calls finish.
            self.stop()
            if self.cleanup_pending:
                raise ValueError("previous named audio session is still stopping")
        if hasattr(sys, "_is_gil_enabled") and not sys._is_gil_enabled():
            raise RuntimeError("device callbacks require a GIL-enabled Python interpreter")
        if self.manager.pending or self.manager.verifying:
            raise ValueError("finish the graph transaction before opening endpoints")
        explicit_bindings = bindings is not None
        if explicit_bindings:
            bindings = json.loads(json.dumps(bindings))
        else:
            plan = self.manager.compiled
            if plan is None or not hasattr(plan, "sources"):
                raise ValueError("apply a DAG graph before starting named endpoints")
            bindings = {
                side: {key: self.bindings[side].get(key) for key in endpoints}
                for side, endpoints in self._device_endpoints(plan).items()
            }
        if files is not None and not isinstance(files, dict):
            raise ValueError("file sources require named local bindings")
        sources = {key: FileSource(path) for key, path in (files or {}).items()}
        if explicit_bindings:
            # Explicit initial bindings survive preparation or device-open failure.
            self.configure(bindings)
        formats = self._formats(bindings, sources)
        plan = self.manager.compiled
        application_configs = {
            node["id"]: app_audio_settings(node.get("settings", {}))
            for node in plan.definition["nodes"]
            if node["type"] == "core.app_capture"
        }
        soundboard_ids = {
            node["id"] for node in plan.definition["nodes"] if node["type"] == "core.soundboard"
        }
        soundboard_library = (
            SoundboardLibrary(self.manager.store.root).load() if soundboard_ids else {}
        )
        soundboard_entries = soundboard_library.get("entries", [])
        bound_shortcuts = {
            parse_hotkey(entry["hotkey"]) for entry in soundboard_entries if entry["hotkey"].strip()
        }
        for node in plan.definition["nodes"]:
            if node["type"] in {"core.text_source", "core.text_sink", "org.obliviousmic.subtitles"}:
                supplied = node.get("settings", {})
                config = (
                    {
                        "overlay_enabled": supplied.get("enabled", True),
                        "overlay_hotkey": supplied.get("overlay_hotkey", ""),
                    }
                    if node["type"] == "org.obliviousmic.subtitles"
                    else endpoint_settings(node["type"], supplied)
                )
                if (
                    config["overlay_enabled"]
                    and parse_hotkey(config["overlay_hotkey"]) in bound_shortcuts
                ):
                    from .sdk import PublicModuleError

                    raise PublicModuleError("soundboard_shortcut_conflict")
        if len(application_configs) > 8:
            raise ValueError("at most eight application captures are supported")
        self._playback_budgets(
            plan
        )  # Reject impossible resource plans before preparing another graph.
        if any(
            AudioFormat(**endpoint["format"]) != formats[direction][key]
            for direction, endpoints in (("inputs", plan.sources), ("outputs", plan.sinks))
            for key, endpoint in endpoints.items()
            if endpoint["kind"] == "audio"
        ):
            definition = self.manager.snapshot_definition()
            definition["revision"] = self.manager.revision + 1
            tx = self.manager.stage(
                definition,
                expected_revision=self.manager.revision,
                input_formats=formats["inputs"],
                output_formats=formats["outputs"],
                snapshot_context=self.manager.snapshot_context(),
            )
            if tx.state != "READY":
                raise ValueError("graph preparation failed for named device formats")
            self.manager.request_commit(tx.id, idle=True)
            if tx.state != "COMMITTED":
                raise ValueError("named device format transaction failed")
        elif isinstance(self.manager.active, SafeGraph):
            self.manager.restore()
        plan = self.manager.compiled
        budgets = self._playback_budgets(plan)
        self.state, self.error = "starting", None
        self.session_id = None
        self.failure_diagnostics = None
        self.failure = None
        self.worker_iterations = 0
        self.worker_last_ms = self.worker_max_ms = 0.0
        self.inputs, self.outputs, self.retired = {}, {}, []
        self.source_diagnostics = {}
        self.files = {}
        self.ended_files = set()
        self.closed_text_inputs.clear()
        self.open_diagnostics = None
        self.open_started = monotonic()
        self.playout_started_at = None
        self.stop_event.clear()
        self._clear_data()
        try:
            if self.native_backend:
                try:
                    self.open_diagnostics = self._preflight(plan, bindings)
                except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as exc:
                    self.open_diagnostics = probe_progress(exc.stdout)
                    self.error = (
                        "device_open_timeout"
                        if isinstance(exc, subprocess.TimeoutExpired)
                        else "device_open_failed"
                    )
                    self.error = self.open_diagnostics.get("error_code", self.error)
                    if self.error in SELECTION_ERRORS:
                        from .sdk import PublicModuleError

                        raise PublicModuleError(self.error) from exc
                    raise ValueError(self.error) from exc
            self.stream = StreamContext("endpoints-" + uuid.uuid4().hex, 0)
            self.manager.reset_endpoints(self.stream)
            self.session_runtime = self.manager.active
            self.graph_epoch = self.manager.epoch
            self.started_at = monotonic()
            clocked = set(getattr(self.session_runtime, "merge_inputs", ()))
            # Compiled edges are ordered by target in topological order.
            for edge in reversed(plan.edges):
                if edge.target in clocked and edge.kind == "audio" and not edge.overlay:
                    clocked.add(edge.source)
            for key, source in sources.items():
                source.block_frames = min(
                    plan.max_input_frames, max(1, source.format.sample_rate // 100)
                )
                self.files[key] = PacedFile(
                    source, (lambda key=key: release_file(key)) if release_file else None
                )
            for key, (frames, buffered, generated) in budgets.items():
                fmt = AudioFormat(**plan.sinks[key]["format"])
                item = {
                    "format": fmt,
                    "level": LevelMeter(fmt.channels),
                    "ring": OutputRing(frames, fmt.channels),
                    "buffered": buffered,
                    "generated": generated,
                    "ready_since": None,
                    # Continuous file-backed effects arrive in multi-second
                    # windows. Keep scheduler/backend jitter out of playback;
                    # generated utterances can start immediately instead.
                    "startup_hold_seconds": 0.25 if buffered and not generated else 0,
                    "playing": False,
                    "enqueued": 0,
                    "played": 0,
                    "underruns": 0,
                    "missing_frames": 0,
                    "waiting_frames": 0,
                    "status_events": 0,
                    "eos": False,
                    "finished": False,
                    "tail_padding_frames": 0,
                    "governor": PlaybackGovernor(fmt.sample_rate),
                    "reported_recoveries": 0,
                    "clock": DeviceClockAdapter(fmt.sample_rate, fmt.channels),
                }
                self.outputs[key] = item
                self._open_progress("opening_output", key)
                item["stream"] = self.backend.OutputStream(
                    device=self._resolve_device(bindings["outputs"][key], "output"),
                    samplerate=fmt.sample_rate,
                    channels=fmt.channels,
                    dtype="float32",
                    blocksize=0,
                    latency="low",
                    callback=self._playback(item),
                    finished_callback=lambda key=key: self._finished(key),
                )
            for key, fmt in formats["inputs"].items():
                if key in sources:
                    continue
                block = min(plan.max_input_frames, max(1, fmt.sample_rate // 100))
                item = {
                    "id": key,
                    "format": fmt,
                    "level": LevelMeter(fmt.channels),
                    "block": block,
                    "queue": CaptureQueue(self.blocks, block, fmt.channels),
                    "position": 0,
                    "expected": 0,
                    "processed": 0,
                    "status_events": 0,
                    "callback_count": 0,
                    "callback_min_frames": 0,
                    "callback_max_frames": 0,
                }
                self.inputs[key] = item
                self._open_progress("opening_input", key)
                if key in soundboard_ids:
                    item["application"] = "soundboard"
                    item["stream"] = self.soundboard_factory(
                        soundboard_entries,
                        overlap=soundboard_library["overlap"],
                        fade_ms=soundboard_library["fade_ms"],
                        callback=self._capture(item, software=True),
                        finished_callback=lambda key=key: self._finished(key),
                        error_callback=lambda error, key=key: self._fail(error, endpoint=key),
                    )
                    item["soundboard"] = True
                elif key in application_configs:
                    item["application"] = application_configs[key]["application"]
                    item["stream"] = self.application_factory(
                        application_configs[key],
                        callback=self._capture(item, software=True),
                        finished_callback=lambda key=key: self._finished(key),
                        error_callback=lambda error, key=key: self._fail(error, endpoint=key),
                    )
                else:
                    if self.native_backend and key in clocked:
                        item["capture_clock"] = CaptureClockAdapter(fmt.sample_rate, fmt.channels)
                    item["stream"] = self.backend.InputStream(
                        device=self._resolve_device(bindings["inputs"][key], "input"),
                        samplerate=fmt.sample_rate,
                        channels=fmt.channels,
                        dtype="float32",
                        blocksize=0,
                        latency="low",
                        callback=self._capture(item),
                        finished_callback=lambda key=key: self._finished(key),
                    )
            self.state = "running"
            self._open_overlays(plan)
            self.scheduling = AudioScheduling()
            self.worker = Thread(target=self._run, name="obmic-endpoints", daemon=True)
            self.worker.start()
            for side, items in (("output", self.outputs), ("input", self.inputs)):
                for key, item in items.items():
                    self._open_progress("starting_" + side, key)
                    item["stream"].start()
            if self.stop_event.is_set():
                raise ValueError(self.error or "device_start_failed")
            self.playout_started_at = monotonic()
            self.session_id = uuid.uuid4().hex
            self._open_progress("running")
            record("endpoint_session_start", **self.manager.diagnostic_context())
            return self.report()
        except Exception as exc:
            diagnostics = dict(self.open_diagnostics or {})
            diagnostics["exception_type"] = type(exc).__name__
            if len(exc.args) > 1 and type(exc.args[1]) is int:
                diagnostics["portaudio_code"] = exc.args[1]
            self.open_diagnostics = diagnostics
            from .sdk import PublicModuleError

            error = self.error or (
                str(exc) if isinstance(exc, PublicModuleError) else "device_start_failed"
            )
            if not self.failure:
                self._fail(error, cause=exc, diagnostics=diagnostics, phase="device_open")
            self.stop()
            self.state, self.error = "error", error
            raise

    def _open_progress(self, stage, endpoint=None):
        self.open_diagnostics = {
            "stage": stage,
            "elapsed_seconds": round(monotonic() - self.open_started, 3),
            "deadline_seconds": DEVICE_OPEN_TIMEOUT,
            **({"endpoint": endpoint} if endpoint is not None else {}),
        }

    def _open_overlays(self, plan):
        self._close_overlays()
        for node in plan.definition["nodes"]:
            if node["type"] not in {"core.text_source", "core.text_sink"}:
                continue
            config = endpoint_settings(node["type"], node.get("settings", {}))
            if config["overlay_enabled"]:
                self.overlays[node["id"]] = self.overlay_factory(
                    node["id"], node["type"], config, self._overlay_request
                )

    def _overlay_request(self, owner, request):
        try:
            self.overlay_requests.put_nowait((owner, request))
            self.wake.set()
        except Full:
            owner.send(
                {"action": "ack", "request_id": request.get("request_id"), "accepted": False}
            )

    def _poll_overlays(self):
        while True:
            try:
                owner, request = self.overlay_requests.get_nowait()
            except Empty:
                break
            if self.overlays.get(owner.endpoint) is not owner or self.stop_event.is_set():
                continue
            accepted = False
            try:
                self._enqueue_text(owner.endpoint, request.get("text"), "auto")
                accepted = True
            except (ValueError, TypeError):
                pass
            owner.send(
                {"action": "ack", "request_id": request.get("request_id"), "accepted": accepted}
            )

    def _close_overlays(self):
        sessions, self.overlays = self.overlays, {}
        for session in sessions.values():
            session.close()
        while True:
            try:
                self.overlay_requests.get_nowait()
            except Empty:
                break

    @serialized
    def control_overlay(self, endpoint, action):
        if (
            self.state != "running"
            or not isinstance(action, str)
            or action not in {"show", "hide", "toggle"}
            or endpoint not in self.overlays
        ):
            raise ValueError("text_overlay_not_running")
        if not self.overlays[endpoint].send({"action": action}):
            raise ValueError("text_overlay_not_running")
        return {"accepted": True}

    @serialized
    def select_application(self, endpoint, config):
        from .sdk import PublicModuleError

        item = self.inputs.get(endpoint, {})
        if self.state != "running" or "application" not in item or item.get("soundboard"):
            raise PublicModuleError("app_audio_not_running")
        result = item["stream"].select(config)
        item["application"] = result["settings"]["application"]
        return result

    def _has_streams(self):
        return any(
            item.get("stream") is not None
            for item in (*self.inputs.values(), *self.outputs.values())
        )

    def _fail(
        self, error, *, diagnostics=None, cause=None, phase=None, endpoint=None, summary=None
    ):
        if self.stop_event.is_set() and self.error:
            if error == "file_cleanup_failed" and self.error[:1].isupper():
                # Refine an opaque exception class into the existing public upload error.
                self.error = error
            return  # Keep the first failure; cleanup/secondary errors must not mask it.
        self.error, self.state = error, "error"
        self.failure_diagnostics = diagnostics
        self.failure = summary or failure_summary(
            cause, code=error, phase=phase or self.worker_phase
        )
        endpoint = endpoint or (diagnostics or {}).get("endpoint")
        if endpoint is not None:
            self.failure.setdefault("endpoint", endpoint)
        self._request_stop()
        record(
            "endpoint_session_failed",
            error=cause if summary is None else None,
            **self.manager.diagnostic_context(),
            **self.failure,
            diagnostics=diagnostics,
        )

    def _request_stop(self):
        self.stop_event.set()
        runtime = self.session_runtime
        if isinstance(runtime, DAGRuntime):
            runtime.request_stop()
        self.wake.set()

    def _finished(self, endpoint=None):
        if not self.stop_event.is_set():
            self._fail("device_disconnected", endpoint=endpoint, phase="device_callback")

    def _capture(self, item, *, software=False):
        def capture(samples, frames, time, status):
            if self.stop_event.is_set():
                return False
            required = (frames + item["block"] - 1) // item["block"]
            if software and item["queue"].count + required > item["queue"].capacity:
                return False  # Software clocks can retry; native device callbacks cannot wait.
            if software and any(
                not output["buffered"] and output["ring"].count > output["governor"].target
                for output in self.outputs.values()
            ):
                return False  # Pace catch-up to playback, instead of bursting past its hard limit.
            item["level"].update(samples)
            item["callback_count"] = item.get("callback_count", 0) + 1
            item["callback_min_frames"] = min(item.get("callback_min_frames") or frames, frames)
            item["callback_max_frames"] = max(item.get("callback_max_frames", 0), frames)
            start = item["position"]
            item["position"] += frames
            item["status_events"] += bool(status)
            if "capture_clock" in item:
                now = monotonic()
                if time is not None:
                    latency = time.currentTime - time.inputBufferAdcTime
                    if 0 <= latency <= 1:
                        now += frames / item["format"].sample_rate - latency
                item["clock_observation"] = (start + frames, now)
            for offset in range(0, frames, item["block"]):
                if not item["queue"].push(samples[offset : offset + item["block"]], start + offset):
                    self._fail(
                        "capture_buffer_overflow",
                        phase="capture_callback",
                        diagnostics={
                            "endpoint": item.get("id"),
                            "sample_rate": item.get("format").sample_rate
                            if item.get("format")
                            else None,
                            "callback_frames": frames,
                            "queued_blocks": item["queue"].count,
                            "capacity_blocks": item["queue"].capacity,
                            "queued_frames": item["queue"].queued_frames,
                            "worker_phase": self.worker_phase,
                            "worker_phase_elapsed_ms": round(
                                (monotonic() - self.worker_progress_at) * 1000, 3
                            ),
                        },
                    )
                    return
            self.wake.set()
            return True

        return capture

    def _playback(self, item):
        def playback(out, frames, _time, status):
            out.fill(0)
            if self.stop_event.is_set():
                return
            item["status_events"] += bool(status)
            ring = item["ring"]
            if item["eos"] and not ring.count:
                item["playing"] = False
                item["finished"] = True
                return
            if not item["playing"]:
                threshold = (
                    1
                    if item["buffered"] or item["eos"]
                    else round(item["format"].sample_rate * 0.14)
                )
                if ring.count < threshold:
                    item["ready_since"] = None
                    item["waiting_frames"] += frames
                    return  # Startup/utterance wait is not an output underrun.
                now = monotonic()
                if item["ready_since"] is None:
                    item["ready_since"] = now
                if not item["eos"] and now - item["ready_since"] < item["startup_hold_seconds"]:
                    item["waiting_frames"] += frames
                    return
                item["playing"] = True
            count = (
                ring.pull_into(out)
                if item["buffered"]
                else item["governor"].pull_into(ring, out, monotonic())
            )
            item["played"] += count
            if item["eos"] and not ring.count:
                item["tail_padding_frames"] += frames - count
                item["playing"] = False
                item["finished"] = True
                return
            if count < frames:
                item["underruns"] += 1
                item["missing_frames"] += frames - count
                if item["buffered"]:
                    item["playing"] = False
                    item["ready_since"] = None

        def metered(out, frames, time, status):
            playback(out, frames, time, status)
            item["level"].update(out)

        return metered

    def levels(self):
        plan = self.manager.compiled
        endpoints = {
            "inputs": getattr(plan, "sources", {}),
            "outputs": getattr(plan, "sinks", {}),
        }
        return [
            {
                "id": key,
                "direction": side[:-1],
                "device": self.bindings[side].get(key),
                **({"name": item["application"]} if "application" in item else {}),
                **item["level"].report(self.state == "running" and not self.stop_event.is_set()),
            }
            for side, items in (("inputs", self.inputs), ("outputs", self.outputs))
            for key, item in list(items.items())
            if key in endpoints[side]
        ]

    def _run(self):
        next_recovery_report = monotonic() + 30 if enabled() else None
        try:
            with self.scheduling:
                while not self.stop_event.is_set():
                    self._worker_phase("waiting")
                    self.wake.wait(0.01)
                    self.wake.clear()
                    if self.stop_event.is_set():
                        break
                    iteration_started = monotonic()
                    self._worker_phase("preparing_inputs")
                    self._poll_overlays()
                    incoming = {}
                    ending = []
                    max_frames = self.manager.compiled.max_input_frames
                    for key, item in self.inputs.items():
                        # Drain ready backlog, without waiting for more audio.
                        # Larger catch-up batches amortize graph dispatch/DSP
                        # costs while preserving every frame and source PTS.
                        batch = min(16, max_frames // item["block"])
                        captured = item["queue"].take(max(1, batch))
                        if captured is None:
                            continue
                        position, samples = captured
                        if position != item["expected"]:
                            raise RuntimeFault(
                                "capture_timeline_gap",
                                endpoint=key,
                                expected_frame=item["expected"],
                                actual_frame=position,
                            )
                        item["expected"] += len(samples)
                        item["processed"] += len(samples)
                        if item["queue"].count:
                            self.wake.set()
                        clock = item.get("capture_clock")
                        if clock is not None:
                            corrected_position = clock.output_frames
                            samples = clock.process(
                                samples, position=position, observation=item["clock_observation"]
                            )
                            position = corrected_position
                        if len(samples):
                            fmt = item["format"]
                            incoming[key] = PortBundle(
                                {
                                    "audio": tuple(
                                        AudioPacket(
                                            samples[offset : offset + max_frames],
                                            fmt,
                                            Fraction(position + offset, fmt.sample_rate),
                                            self.stream.stream_id,
                                            self.stream.epoch_id,
                                        )
                                        for offset in range(0, len(samples), max_frames)
                                    )
                                }
                            )
                    try:
                        key, packet = self.text_input.get_nowait()
                        if packet is None:
                            ending.append(key)
                        else:
                            incoming[key] = PortBundle({"text": (packet,)})
                        if not self.text_input.empty():
                            self.wake.set()
                    except Empty:
                        pass
                    elapsed = monotonic() - self.started_at
                    for key, source in self.files.items():
                        packet = source.take(elapsed, self.stream)
                        if packet is not None:
                            incoming[key] = PortBundle.audio(packet)
                        if source.ended and key not in self.ended_files:
                            ending.append(key)
                        if source.due(elapsed):
                            self.wake.set()
                    if self.stop_event.is_set():
                        break
                    self._worker_phase("processing_graph")
                    origin = self.playout_started_at
                    elapsed = monotonic() - origin if origin is not None else 0
                    result = self.manager.process_endpoints(
                        incoming, playout_time=Fraction(round(elapsed * 1_000_000), 1_000_000)
                    )
                    if self.stop_event.is_set():
                        break
                    if (
                        isinstance(self.manager.active, SafeGraph)
                        or self.manager.epoch != self.graph_epoch
                    ):
                        self._fail_graph()
                        break
                    self._worker_phase("delivering_outputs")
                    self._accept_results(result)
                    if self.stop_event.is_set():
                        break
                    if ending:
                        try:
                            tail = self.manager.end_sources(ending)
                        except Exception:
                            if isinstance(self.manager.active, SafeGraph):
                                self._fail_graph()
                                break
                            raise
                        if self.stop_event.is_set():
                            break
                        self._accept_results(tail)
                        self.ended_files.update(key for key in ending if key in self.files)
                    for key in self.manager.active.ended_sinks:
                        if key in self.outputs:
                            self.outputs[key]["eos"] = True
                    self.worker_iterations += 1
                    self.worker_last_ms = (monotonic() - iteration_started) * 1000
                    self.worker_max_ms = max(self.worker_max_ms, self.worker_last_ms)
                    if (
                        next_recovery_report is not None
                        and iteration_started >= next_recovery_report
                    ):
                        self._report_playback_recoveries()
                        next_recovery_report = iteration_started + 30
        except Exception as exc:
            self._fail(
                public_error_code(exc)
                or (exc.code if isinstance(exc, RuntimeFault) else None)
                or type(exc).__name__,
                cause=exc,
            )
        finally:
            if next_recovery_report is not None:
                self._report_playback_recoveries()
            try:
                # A normal stop owns teardown. If fault cleanup already started,
                # stop waits for that cleanup before starting its worker timeout.
                if self.state == "error" and self._cleanup_lock.acquire(blocking=False):
                    try:
                        if self.state == "error":
                            self._worker_phase("closing_failed_session")
                            self._close_overlays()
                            self._close_files()
                    finally:
                        self._cleanup_lock.release()
            finally:
                self._schedule_failed_cleanup()

    def _fail_graph(self):
        failure = (
            next(
                (
                    event
                    for event in reversed(self.manager.events)
                    if event["kind"] == "safe_graph" and event["epoch"] == self.manager.epoch
                ),
                {},
            )
            if self.manager.epoch == self.graph_epoch
            else {}
        )
        self._fail(
            failure.get("error_code") or "graph_changed_or_failed",
            summary=failure.get("failure"),
        )

    def _report_playback_recoveries(self):
        for key, item in self.outputs.items():
            governor = item["governor"]
            total = governor.recovery_events
            count = total - item["reported_recoveries"]
            if count:
                item["reported_recoveries"] = total
                record(
                    "playback_backlog_recovered",
                    **self.manager.diagnostic_context(),
                    endpoint=key,
                    count=count,
                    total_recovery_trimmed_frames=governor.recovery_trimmed_frames,
                    sample_rate=item["format"].sample_rate,
                )

    def _worker_phase(self, name):
        self.worker_phase, self.worker_progress_at = name, monotonic()

    def _accept_results(self, result):
        for key, bundle in result.items():
            if key in self.outputs:
                item = self.outputs[key]
                for packet in bundle.ports.get("audio", ()):
                    samples = packet.samples
                    if not item["buffered"]:
                        samples = item["clock"].process(
                            samples,
                            queued_frames=item["ring"].count,
                            now=monotonic(),
                            active=item["playing"],
                        )
                    if not item["ring"].push(samples):
                        raise RuntimeFault(
                            "playback_buffer_overflow",
                            endpoint=key,
                            queued_frames=item["ring"].count,
                            capacity_frames=item["ring"].capacity,
                            incoming_frames=len(samples),
                        )
                    item["enqueued"] += len(samples)
            else:
                with self.data_lock:
                    for packets in bundle.ports.values():
                        for packet in packets:
                            overlay = self.overlays.get(key)
                            if overlay is not None:
                                overlay.caption(packet)
                            self.observer_drops[key] += len(self.data[key]) == 64
                            self.data[key].append(packet)
                            self.data_counts[key] += 1

    def _close_files(self):
        for source in self.files.values():
            try:
                source.close()
            except Exception:
                self._fail("file_cleanup_failed")

    @serialized
    def send_text(self, endpoint, text, language="auto"):
        return self._enqueue_text(endpoint, text, language)

    def _enqueue_text(self, endpoint, text, language):
        with self.text_input_lock:
            self._check_text_input(endpoint)
            if endpoint in self.closed_text_inputs:
                raise ValueError("text source has ended; restart the endpoint session")
            if not isinstance(text, str) or not text.strip() or len(text) > 16384:
                raise ValueError("text input must be nonempty and at most 16384 characters")
            timestamp = Fraction(round((monotonic() - self.started_at) * 1000), 1000)
            segment = TextSegment(uuid.uuid4().hex, text, timestamp, timestamp, language=language)
            try:
                self.text_input.put_nowait((endpoint, segment.to_packet(endpoint, self.stream)))
            except Full as exc:
                raise ValueError("text input queue is full") from exc
            self.wake.set()
            return {"accepted": True}

    def _check_text_input(self, endpoint):
        if (
            self.state != "running"
            or self.manager.compiled.sources.get(endpoint, {}).get("port") != "text"
        ):
            raise ValueError("text source is not running")

    @serialized
    def end_text(self, endpoint):
        with self.text_input_lock:
            self._check_text_input(endpoint)
            if endpoint in self.closed_text_inputs:
                return {"accepted": True}
            # The marker follows all previously accepted text. Only the worker
            # invokes end_sources, after prior packets have reached the runtime.
            try:
                self.text_input.put_nowait((endpoint, None))
            except Full as exc:
                raise ValueError("text input queue is full") from exc
            self.closed_text_inputs.add(endpoint)
        overlay = self.overlays.pop(endpoint, None)
        if overlay:
            overlay.close()
        self.wake.set()
        return {"accepted": True}

    def take_data(self, endpoint):
        if (
            self.manager.compiled is None
            or endpoint not in self.manager.compiled.sinks
            or self.manager.compiled.sinks[endpoint]["kind"] == "audio"
        ):
            raise ValueError("unknown observed data sink")
        with self.data_lock:
            result = tuple(self.data[endpoint])
            self.data[endpoint].clear()
            return result

    def _clear_data(self):
        with self.data_lock:
            self.data.clear()
            self.data_counts.clear()
            self.observer_drops.clear()
        while True:
            try:
                self.text_input.get_nowait()
            except Empty:
                break

    def _close_streams(self):
        for key, item in self.inputs.items():
            stream = item.get("stream")
            if "application" in item and stream is not None and hasattr(stream, "report"):
                self.source_diagnostics[key] = stream.report()
        for operation in ("stop", "close"):
            for item in (*self.inputs.values(), *self.outputs.values()):
                stream = item.get("stream")
                if stream:
                    try:
                        getattr(stream, operation)()
                    except Exception:
                        self.error = self.error or "device_stop_failed"
        for item in (*self.inputs.values(), *self.outputs.values()):
            item["stream"] = None

    @property
    def cleanup_pending(self):
        return any(
            source.closed and source.release is not None for source in self.files.values()
        ) or any(
            any(not future.done() for future in runtime.in_flight.values())
            or any(adapter.state != "disposed" for adapter in runtime.adapters.values())
            for runtime in self.retired
        )

    @serialized
    def stop(self):
        if self.state == "stopped" and not self.cleanup_pending:
            return self.report()
        self.state = "stopping"
        self._request_stop()
        self._close_streams()
        with self._cleanup_lock:
            if self.worker:
                self.worker.join(timeout=2)
                if self.worker.is_alive():
                    self.state, self.error = "error", "audio_worker_still_stopping"
                    record(
                        "endpoint_session_stop_timeout",
                        **self.manager.diagnostic_context(),
                        error_code=self.error,
                        worker_phase=self.worker_phase,
                        worker_phase_elapsed_ms=round(
                            (monotonic() - self.worker_progress_at) * 1000, 3
                        ),
                    )
                    return self.report()
            self._close_overlays()
            self._close_files()
        # Pending model work may finish, but cannot reach any device/observer.
        # DAG.close disposes in-flight adapters after their current call returns.
        with self.manager.lock:
            active = self.manager.active
            if active is self.session_runtime and not isinstance(active, SafeGraph):
                self.manager.active = SafeGraph(
                    self.manager.input_format, self.manager.output_format, idle=True
                )
                self.retired.append(active)
                active.close()
        for item in self.outputs.values():
            item["ring"].clear()
            item["ring"].samples.fill(0)
            item["playing"] = False
        for item in self.inputs.values():
            item["queue"].samples.fill(0)
        self._clear_data()
        self.state = "stopped"
        self._worker_phase("stopped")
        record("endpoint_session_stop", **self.manager.diagnostic_context())
        return self.report()

    def report(self):
        return {
            "graph_id": self.manager.compiled.graph_id if self.manager.compiled else None,
            "session_id": self.session_id if self.state == "running" else None,
            "source_diagnostics": dict(self.source_diagnostics),
            "applications": {
                key: item["stream"].report()
                for key, item in self.inputs.items()
                if "application" in item
                and not item.get("soundboard")
                and item.get("stream") is not None
                and hasattr(item["stream"], "report")
            },
            "soundboards": {
                key: item["stream"].report()
                for key, item in self.inputs.items()
                if item.get("soundboard") and item.get("stream") is not None
            },
            "state": self.state,
            "error": self.error,
            "bindings": self.bindings,
            "cleanup_pending": self.cleanup_pending,
            "open_diagnostics": self.open_diagnostics,
            "failure_diagnostics": self.failure_diagnostics,
            "failure": self.failure,
            "worker": {
                "phase": self.worker_phase,
                "iterations": self.worker_iterations,
                "last_iteration_ms": self.worker_last_ms,
                "max_iteration_ms": self.worker_max_ms,
            },
            "inputs": {
                key: {
                    "sample_rate": item["format"].sample_rate,
                    "processed_frames": item["processed"],
                    "queued_blocks": item["queue"].count,
                    "queued_frames": item["queue"].queued_frames,
                    "capacity_blocks": item["queue"].capacity,
                    "capacity_frames": item["queue"].capacity * item["block"],
                    "peak_queued_blocks": item["queue"].peak_blocks,
                    "callback_count": item["callback_count"],
                    "callback_min_frames": item["callback_min_frames"],
                    "callback_max_frames": item["callback_max_frames"],
                    "status_events": item["status_events"],
                    **(
                        {"clock": item["capture_clock"].report()} if "capture_clock" in item else {}
                    ),
                }
                for key, item in self.inputs.items()
            },
            "files": {key: source.report() for key, source in self.files.items()},
            "closed_text_inputs": sorted(self.closed_text_inputs),
            "text_overlays": {
                key: session.report() for key, session in list(self.overlays.items())
            },
            "outputs": {
                key: {
                    "sample_rate": item["format"].sample_rate,
                    "buffered": item["buffered"],
                    "generated": item["generated"],
                    "startup_hold_seconds": item["startup_hold_seconds"],
                    "playing": item["playing"],
                    "queued_frames": item["ring"].count,
                    "capacity_frames": item["ring"].capacity,
                    "enqueued_frames": item["enqueued"],
                    "played_frames": item["played"],
                    "underruns": item["underruns"],
                    "missing_frames": item["missing_frames"],
                    "waiting_frames": item["waiting_frames"],
                    "status_events": item["status_events"],
                    "eos": item["eos"],
                    "finished": item["finished"],
                    "tail_padding_frames": item["tail_padding_frames"],
                    "playback_latency": item["governor"].report(),
                    "clock": item["clock"].report(),
                }
                for key, item in self.outputs.items()
            },
            "data_packets": dict(self.data_counts),
            "observer_dropped_packets": dict(self.observer_drops),
        }

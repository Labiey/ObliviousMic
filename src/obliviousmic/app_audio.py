"""Selected-application audio sources with bounded, disposable capture processes."""

import json
import os
import re
import struct
import subprocess
import sys
from collections import deque
from importlib.resources import files
from threading import Event, RLock, Thread
from time import monotonic

import numpy as np

from .sdk import AudioFormat, PublicModuleError
from .sdk.manifest import validate
from .source_clock import SourceClock

APP_FORMAT = AudioFormat(48000, 2)
BLOCK = 480


def settings(supplied):
    schema = json.loads(
        files("obliviousmic").joinpath("schemas/app-audio-settings-v1.json").read_text("utf-8")
    )
    try:
        validate(supplied, schema, "application_audio")
    except ValueError:
        raise PublicModuleError("app_audio_settings_invalid") from None
    result = {key: value["default"] for key, value in schema["properties"].items()}
    result.update(supplied)
    return result


def supported():
    return sys.platform == "win32" and sys.getwindowsversion().build >= 20348


def command(*arguments):
    bootstrap = (
        "import sys,runpy;sys.path[:0]="
        + repr(sys.path)
        + ";runpy.run_module('obliviousmic.app_audio_worker',run_name='__main__')"
    )
    return [sys.executable, "-u", "-c", bootstrap, *map(str, arguments)]


def applications():
    if not supported():
        return {"supported": False, "applications": []}
    try:
        result = subprocess.run(
            command("--list"),
            capture_output=True,
            timeout=5,
            check=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        if len(result.stdout) > 262144:
            raise ValueError("application list bound exceeded")
        return {"supported": True, "applications": json.loads(result.stdout)}
    except (OSError, subprocess.SubprocessError, ValueError):
        raise PublicModuleError("app_audio_list_failed") from None


def resolve_target(config, *, processes=None, own_pid=None):
    """Match executable identity afresh at start; never reuse an unrelated stale PID."""
    import psutil

    own_pid = own_pid or os.getpid()
    name = config["application"].casefold()
    if not name or not re.fullmatch(r"[^\\/:*?\"<>|\x00-\x1f]{1,240}\.exe", name):
        raise PublicModuleError("app_audio_application_required")
    if processes is None:
        processes = []
        for process in psutil.process_iter(["pid", "ppid", "name", "create_time"]):
            try:
                processes.append(process.info)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
    by_pid = {p["pid"]: p for p in processes}
    candidates = {p["pid"]: p for p in processes if (p.get("name") or "").casefold() == name}
    requested = config["process_id"]
    if requested:
        candidates = {pid: p for pid, p in candidates.items() if pid == requested}
    else:
        candidates = {pid: p for pid, p in candidates.items() if p.get("ppid") not in candidates}
    if not candidates:
        raise PublicModuleError("app_audio_application_missing")
    if len(candidates) != 1:
        raise PublicModuleError("app_audio_application_ambiguous")
    target = next(iter(candidates.values()))
    ancestor, seen = own_pid, set()
    while ancestor in by_pid and ancestor not in seen:
        if ancestor == target["pid"]:
            raise PublicModuleError("app_audio_feedback_target")
        seen.add(ancestor)
        ancestor = by_pid[ancestor].get("ppid")
    return target


class ProcessCapture:
    """InputStream-compatible lifecycle; a stalled COM call cannot hang the host."""

    def __init__(self, config, *, callback, finished_callback, error_callback=None, cancel=None):
        if not supported():
            raise PublicModuleError("app_audio_requires_windows")
        # Process enumeration can hold the interpreter during Windows process
        # churn. Keep it in the disposable child, alongside WASAPI activation.
        config = settings(config)
        self.target = None
        self.callback, self.finished_callback = callback, finished_callback
        self.error_callback = error_callback
        self.closed, self.started = False, False
        self.ready, self.error = Event(), None
        self.process = subprocess.Popen(
            command("--capture", json.dumps(config), os.getpid()),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
            bufsize=0,
        )
        self.reader = Thread(target=self._read, name="obmic-app-capture", daemon=True)
        self.reader.start()
        deadline = monotonic() + 8
        while not self.ready.wait(0.05):
            if monotonic() >= deadline or (cancel is not None and cancel.is_set()):
                break
        if not self.ready.is_set() or self.error or (cancel is not None and cancel.is_set()):
            self.close()
            raise PublicModuleError(self.error or "app_audio_open_timeout")

    def _read(self):
        try:
            status = json.loads(self.process.stdout.readline(4096))
            public_errors = {
                "app_audio_application_required",
                "app_audio_application_missing",
                "app_audio_application_ambiguous",
                "app_audio_feedback_target",
            }
            if isinstance(status, dict) and status.get("error") in public_errors:
                self.error = status["error"]
                self.ready.set()
                return
            target = status.get("target", {}) if isinstance(status, dict) else {}
            if (
                not isinstance(status, dict)
                or status.get("ready") is not True
                or type(target.get("pid")) is not int
                or not 0 < target["pid"] <= 0xFFFFFFFF
                or type(target.get("create_time")) not in (int, float)
                or not np.isfinite(target["create_time"])
            ):
                raise PublicModuleError("app_audio_open_failed")
            self.target = {"pid": target["pid"], "create_time": target["create_time"]}
            self.ready.set()
            size = BLOCK * 2 * 4
            while not self.closed:
                payload = bytearray()
                while len(payload) < size + 4:
                    part = self.process.stdout.read(size + 4 - len(payload))
                    if not part:
                        raise EOFError
                    payload.extend(part)
                (flags,) = struct.unpack_from("<I", payload)
                samples = np.frombuffer(payload, dtype="<f4", offset=4).reshape(BLOCK, 2)
                if not np.isfinite(samples).all():
                    raise ValueError("nonfinite PCM")
                self.callback(samples, BLOCK, None, bool(flags & 1))
        except Exception:
            if not self.closed:
                self.error = "app_audio_disconnected" if self.started else "app_audio_open_failed"
                self.ready.set()
                if self.started:
                    if self.error_callback:
                        self.error_callback(self.error)
                    else:
                        self.finished_callback()

    def start(self):
        if self.closed or self.error:
            raise PublicModuleError(self.error or "app_audio_open_failed")
        self.started = True
        try:
            self.process.stdin.write(b"1")
            self.process.stdin.flush()
        except OSError:
            raise PublicModuleError("app_audio_open_failed") from None

    def stop(self):
        self.close()

    def close(self):
        self.closed = True
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=1)
        self.reader.join(timeout=1)
        for pipe in (self.process.stdin, self.process.stdout):
            pipe.close()


class ApplicationStream:
    """A continuous source clock independent of target availability and COM startup.

    One supervisor owns disposable captures. Switching invalidates queued/late PCM
    immediately; no process audio can cross a target generation boundary.
    """

    def __init__(
        self,
        config,
        *,
        callback,
        finished_callback,
        error_callback=None,
        capture_factory=ProcessCapture,
        retry_seconds=1,
    ):
        if not supported():
            raise PublicModuleError("app_audio_requires_windows")
        self.config = settings(config)
        self.callback, self.finished_callback = callback, finished_callback
        self.error_callback, self.capture_factory = error_callback, capture_factory
        self.retry_seconds = retry_seconds
        self.lock, self.closed, self.changed = RLock(), Event(), Event()
        self.cancel = Event()
        self.generation, self.started = 0, False
        self.pending = deque(maxlen=8)
        self.state, self.error, self.target_pid = "waiting", None, None
        self.clock = None
        self.failure_type = None
        self.supervisor = Thread(target=self._supervise, name="obmic-app-supervisor", daemon=True)
        self.renderer = Thread(target=self._render, name="obmic-app-clock", daemon=True)

    def select(self, config):
        config = settings(config)
        with self.lock:
            if self.closed.is_set():
                raise PublicModuleError("app_audio_not_running")
            self.cancel.set()
            self.config = config
            self.generation += 1
            self.pending.clear()
            self.state, self.error, self.target_pid = "waiting", None, None
            self.changed.set()
            return self.report()

    def report(self):
        with self.lock:
            return {
                "settings": dict(self.config),
                "state": self.state,
                "error": self.error,
                "target_pid": self.target_pid,
                "clock": self.clock.report() if self.clock else {},
                "failure_type": self.failure_type,
            }

    def _supervise(self):
        while not self.closed.is_set():
            with self.lock:
                generation, config = self.generation, dict(self.config)
                cancel = self.cancel = Event()
                self.changed.clear()
            capture, disconnected = None, Event()

            def receive(samples, frames, _time, status, generation=generation, cancel=cancel):
                with self.lock:
                    if (
                        generation == self.generation
                        and not cancel.is_set()
                        and not self.closed.is_set()
                    ):
                        self.pending.append((samples.copy(), status))

            try:
                capture = self.capture_factory(
                    config,
                    callback=receive,
                    finished_callback=disconnected.set,
                    error_callback=lambda _error, event=disconnected: event.set(),
                    cancel=cancel,
                )
                with self.lock:
                    if generation != self.generation or self.closed.is_set():
                        continue
                    capture.start()
                    self.state, self.error = "capturing", None
                    self.target_pid = capture.target["pid"]
                while not self.closed.is_set() and not cancel.is_set():
                    if disconnected.wait(0.05):
                        raise PublicModuleError("app_audio_disconnected")
            except Exception as exc:
                with self.lock:
                    if generation == self.generation:
                        self.state = "waiting"
                        self.error = (
                            str(exc)
                            if isinstance(exc, PublicModuleError)
                            else "app_audio_open_failed"
                        )
                        self.target_pid = None
                        self.pending.clear()
            finally:
                cancel.set()
                if capture is not None:
                    capture.close()
            # Retry missing/restarted targets without spinning or blocking the clock.
            self.changed.wait(self.retry_seconds)

    def _render(self):
        self.clock = SourceClock(48000)
        silence = np.zeros((BLOCK, 2), np.float32)
        try:
            while self.clock.wait(self.closed):
                with self.lock:
                    samples, status = self.pending[0] if self.pending else (silence, False)
                    accepted = self.callback(samples, BLOCK, None, status) is not False
                    if accepted and self.pending:
                        self.pending.popleft()
                if accepted:
                    self.clock.advance(BLOCK)
                else:
                    self.clock.retry(self.closed)
        except Exception as exc:
            self.error = "app_audio_callback_failed"
            self.failure_type = type(exc).__name__
            if self.error_callback:
                self.error_callback(self.error)

    def start(self):
        if self.closed.is_set():
            raise PublicModuleError("app_audio_not_running")
        if not self.started:
            self.started = True
            self.renderer.start()
            self.supervisor.start()

    def stop(self):
        self.close()

    def close(self):
        self.closed.set()
        with self.lock:
            self.cancel.set()
            self.changed.set()
        if self.started:
            self.renderer.join(timeout=2)
            self.supervisor.join(timeout=3)
        with self.lock:
            self.pending.clear()
            self.state, self.target_pid = "stopped", None

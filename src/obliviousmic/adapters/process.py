"""Deadline-bounded IPC, two reusable PCM slots and monitored worker lifetime.

This isolates crashes, not OS privileges. Failed streams require explicit graph
repreparation; automatic restart cannot silently lose state or identity decisions.
"""

import os
import queue
import subprocess
import sys
from multiprocessing.shared_memory import SharedMemory
from threading import Event, Lock, Thread
from time import monotonic

import numpy as np

from obliviousmic.sdk import PublicModuleError

from .python import ContractAdapter
from .wire import MAX_SAMPLES, PROTOCOL, decode, encode, read_frame, write_frame


class ProcessModule:
    def __init__(self, command, *, timeout=2, max_samples=MAX_SAMPLES, startup_timeout=None):
        self.timeout = timeout
        self.sequence = 0
        self.lock = Lock()
        self.closed = Event()
        self.responses = queue.Queue(maxsize=2)
        self.requests = queue.Queue(maxsize=1)
        self.shm = SharedMemory(create=True, size=max_samples * 4 * 2)
        self.samples = np.ndarray((2, max_samples), np.float32, buffer=self.shm.buf)
        self.worker = None
        self.failure = None
        self.last_response = monotonic()
        try:
            self.worker = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                bufsize=0,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            self.reader = Thread(target=self._read, name="obmic-ipc-reader", daemon=True)
            self.reader.start()
            self.writer = Thread(target=self._write, name="obmic-ipc-writer", daemon=True)
            self.writer.start()
            self._exchange(
                "hello",
                {"protocol": PROTOCOL, "shm": self.shm.name, "samples": max_samples},
                timeout=startup_timeout,
            )
            self.heartbeat = Thread(target=self._heartbeat, name="obmic-ipc-heartbeat", daemon=True)
            self.heartbeat.start()
        except Exception:
            self.dispose()
            raise

    def _read(self):
        try:
            while not self.closed.is_set():
                response = read_frame(self.worker.stdout)
                self.responses.put_nowait(response)
        except Exception as exc:
            try:
                self.responses.put_nowait(exc)
            except queue.Full:
                pass

    def _heartbeat(self):
        while not self.closed.wait(2):
            if self.lock.acquire(blocking=False):
                try:
                    self._exchange("ping", None)
                except Exception as exc:
                    self.failure = type(exc).__name__
                    self._kill()
                    return
                finally:
                    self.lock.release()

    def _write(self):
        while not self.closed.is_set():
            try:
                request, written, errors = self.requests.get(timeout=0.1)
            except queue.Empty:
                continue
            try:
                write_frame(self.worker.stdin, request)
            except Exception as exc:
                errors.append(exc)
            finally:
                written.set()

    def _kill(self):
        if self.worker and self.worker.poll() is None:
            self.worker.kill()
            self.worker.wait(timeout=2)

    def _exchange(self, method, args, *, timeout=None):
        if self.closed.is_set() or self.failure:
            raise RuntimeError("process worker failed or is disposed")
        if self.worker.poll() is not None:
            raise RuntimeError("process worker exited")
        self.sequence += 1
        request = {"protocol": PROTOCOL, "sequence": self.sequence, "method": method, "args": args}
        # Control writes have their own thread: even a worker not reading stdin
        # cannot block the audio graph beyond its declared transport deadline.
        written = Event()
        write_error = []

        timeout = self.timeout if timeout is None else timeout
        deadline = monotonic() + timeout
        self.requests.put_nowait((request, written, write_error))
        try:
            if not written.wait(timeout):
                raise TimeoutError("worker control write deadline")
            if write_error:
                raise write_error[0]
            response = self.responses.get(timeout=max(0, deadline - monotonic()))
            if isinstance(response, Exception):
                raise response
            if response.get("protocol") != PROTOCOL or response.get("sequence") != self.sequence:
                raise ValueError("worker response sequence/protocol mismatch")
            if response.get("error"):
                if response.get("error_code") is not None:
                    raise PublicModuleError(response["error_code"])
                raise RuntimeError("worker lifecycle call failed: " + str(response["error"]))
            self.last_response = monotonic()
            return response.get("result")
        except Exception:
            self.failure = "exchange_failed"
            self._kill()
            raise

    def _call(self, method, *args):
        with self.lock:
            encoded = encode(list(args), self.samples[0])
            result = self._exchange(method, encoded)
            # Copies detach outputs before the next worker reply can reuse a slot.
            return decode(result, self.samples[1])

    def __getattr__(self, method):
        if method in {
            "describe",
            "prepare",
            "start",
            "process",
            "update_parameters",
            "report_latency",
            "flush",
            "reset",
            "stop",
        }:
            return lambda *args: self._call(method, *args)
        raise AttributeError(method)

    def dispose(self):
        if self.closed.is_set():
            return
        with self.lock:
            try:
                if self.worker and self.worker.poll() is None and not self.failure:
                    self._exchange("dispose", [])
            except Exception:
                pass
            finally:
                self.closed.set()
                self._kill()
                if self.worker:
                    for stream in (self.worker.stdin, self.worker.stdout):
                        if stream:
                            stream.close()
                self.samples = None
                self.shm.close()
                self.shm.unlink()
        for thread in (
            getattr(self, "reader", None),
            getattr(self, "writer", None),
            getattr(self, "heartbeat", None),
        ):
            if thread:
                thread.join(timeout=2)


def python_worker_command(folder, entrypoint, executable=None):
    return [
        str(executable or sys.executable),
        *(["-I", "-B"] if executable is not None else []),
        "-m",
        "obliviousmic.adapters.worker",
        "--root",
        str(folder),
        "--entrypoint",
        entrypoint,
    ]


class ProcessAdapter(ContractAdapter):
    def __init__(self, registration, node_instance_id):
        if registration.manifest.document["runtime"]["kind"] != "process":
            raise ValueError("ProcessAdapter requires a process module")
        super().__init__(registration, node_instance_id)

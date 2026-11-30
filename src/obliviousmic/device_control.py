"""Native Windows audio handles live on one explicitly initialized COM thread."""

import ctypes
from concurrent.futures import Future
from queue import Queue
from threading import Lock, Thread, get_ident


def _com_api():
    api = ctypes.WinDLL("ole32")
    api.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    api.CoInitializeEx.restype = ctypes.c_long
    api.CoUninitialize.argtypes = []
    api.CoUninitialize.restype = None
    return api


class DeviceControl:
    def __init__(self, com_factory=_com_api):
        self.queue = Queue()
        self.lock = Lock()
        self.closed = False
        self.ready = Future()
        self.thread = Thread(
            target=self._run, args=(com_factory,), name="obmic-device-control", daemon=True
        )
        self.thread.start()

    @property
    def is_current(self):
        return get_ident() == self.thread.ident

    def _run(self, factory):
        api = None
        initialized = False
        try:
            api = factory()
            result = api.CoInitializeEx(None, 0)  # COINIT_MULTITHREADED
            if result not in (0, 1):
                raise RuntimeError("windows_audio_com_failed")
            initialized = True
            self.ready.set_result(None)
            while True:
                task = self.queue.get()
                if task is None:
                    break
                future, operation = task
                if future.set_running_or_notify_cancel():
                    try:
                        future.set_result(operation())
                    except BaseException as exc:
                        future.set_exception(exc)
                del future, operation, task
        except BaseException as exc:
            if not self.ready.done():
                self.ready.set_exception(exc)
        finally:
            if initialized:
                api.CoUninitialize()

    def submit(self, operation):
        self.ready.result(timeout=5)
        with self.lock:
            if self.closed:
                raise RuntimeError("device control is closed")
            future = Future()
            self.queue.put((future, operation))
            return future

    def call(self, operation):
        return operation() if self.is_current else self.submit(operation).result()

    def close(self):
        if self.is_current:
            raise RuntimeError("cannot join the device control thread from itself")
        with self.lock:
            if not self.closed:
                self.closed = True
                self.queue.put(None)
        self.thread.join(timeout=5)
        if self.thread.is_alive():
            raise RuntimeError("device control is still stopping")

"""Short-lived native shortcut capture. Only complete bindings leave the hook thread.

No key history, files or jobs. A focus guard, client lease and hard deadline
release capture even if the browser disappears. Modifiers pass through to keep
the browser and older hooks' modifier state balanced; main keys are consumed.
"""

import ctypes
import sys
import uuid
from ctypes import wintypes
from threading import Event, RLock, Thread
from time import monotonic

from .sdk import PublicModuleError
from .text_hotkey import KEYS, MODIFIERS, KeyboardHook, parse_hotkey


class RecordingState:
    def __init__(self):
        self.lock = RLock()
        self.held, self.consumed = set(), set()
        self.shortcut, self.error, self.sequence = "", None, 0
        self.cancelled = False

    def reset(self):
        with self.lock:
            self.shortcut, self.error = "", None
            self.sequence += 1

    def snapshot(self):
        with self.lock:
            return {"shortcut": self.shortcut, "error": self.error, "sequence": self.sequence}

    def event(self, key, down, injected=False):
        # On-screen keyboards and accessibility tools can also record a binding.
        # This does not change the runtime shortcut hook's injected-event policy.
        with self.lock:
            if not down:
                self.held.discard(key)
                consumed = key in self.consumed
                self.consumed.discard(key)
                return consumed, False
            if key in self.held:
                return key in self.consumed, False
            self.held.add(key)
            if any(key in codes for codes in MODIFIERS.values()):
                return False, False
            modifiers = [name for name, codes in MODIFIERS.items() if self.held.intersection(codes)]
            if key in {9, 13, 32} and not modifiers:
                return False, False  # Keep dialog buttons accessible with Tab/Enter/Space.
            self.consumed.add(key)
            self.sequence += 1
            if key == 27:
                self.cancelled = True
                return True, True
            name = next((name for name, vk in KEYS.items() if key == vk), "")
            labels = {"ctrl": "Ctrl", "alt": "Alt", "shift": "Shift", "win": "Win"}
            value = "+".join(
                [
                    *(labels[m] for m in modifiers),
                    name.upper() if len(name) == 1 or name.startswith("f") else name.title(),
                ]
            )
            try:
                if not name:
                    raise PublicModuleError("text_overlay_hotkey_invalid")
                parse_hotkey(value)
            except PublicModuleError:
                self.error = "hotkey_recording_unsupported"
            else:
                self.shortcut, self.error = value, None
            return True, True


class NativeRecording:
    LEASE_SECONDS = 3
    MAX_SECONDS = 30

    def __init__(self):
        if sys.platform != "win32":
            raise PublicModuleError("hotkey_recording_requires_windows")
        self.id = uuid.uuid4().hex
        self.keys = RecordingState()
        self.stop_event, self.ready = Event(), Event()
        self.lock = RLock()
        self.state, self.failure = "starting", None
        self.started = self.heartbeat = monotonic()
        self.user = ctypes.WinDLL("user32", use_last_error=True)
        self.user.GetForegroundWindow.restype = wintypes.HWND
        self.window = self.user.GetForegroundWindow()
        if not self.window:
            raise PublicModuleError("hotkey_recording_window_unavailable")
        self.thread = Thread(target=self._run, name="obmic-hotkey-recorder", daemon=True)
        self.thread.start()
        if not self.ready.wait(2):
            self.close()
            raise PublicModuleError("hotkey_recording_unavailable")
        if self.failure:
            raise PublicModuleError(self.failure)

    def _focus(self):
        return not self.stop_event.is_set() and self.user.GetForegroundWindow() == self.window

    def _changed(self):
        if self.keys.cancelled:
            self._finish("cancelled")

    def _finish(self, state):
        with self.lock:
            if self.state in {"starting", "recording"}:
                self.state = state
            self.stop_event.set()

    def _run(self):
        hook = None
        try:
            # A dedicated message-pump thread owns installation and removal.
            self.user.PeekMessageW.argtypes = [
                ctypes.POINTER(wintypes.MSG),
                wintypes.HWND,
                wintypes.UINT,
                wintypes.UINT,
                wintypes.UINT,
            ]
            self.user.PeekMessageW.restype = wintypes.BOOL
            self.user.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
            self.user.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
            self.user.DispatchMessageW.restype = ctypes.c_ssize_t
            hook = KeyboardHook("", self._changed, state=self.keys, active=self._focus)
            with self.lock:
                if self.stop_event.is_set():
                    return
                self.state = "recording"
            self.ready.set()
            message = wintypes.MSG()
            while not self.stop_event.is_set():
                while self.user.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
                    self.user.TranslateMessage(ctypes.byref(message))
                    self.user.DispatchMessageW(ctypes.byref(message))
                now = monotonic()
                if not self._focus():
                    self._finish("blurred")
                elif now - self.started >= self.MAX_SECONDS:
                    self._finish("timed_out")
                elif now - self.heartbeat >= self.LEASE_SECONDS:
                    self._finish("disconnected")
                self.stop_event.wait(0.01)
        except Exception:
            self.failure = "hotkey_recording_unavailable"
            self._finish("failed")
        finally:
            if hook:
                hook.close()
            self.ready.set()

    def report(self, *, ping=True):
        if ping:
            self.heartbeat = monotonic()
        with self.lock:
            return {
                "recording_id": self.id,
                "state": self.state,
                **self.keys.snapshot(),
                "expires_in_seconds": max(
                    0, round(self.MAX_SECONDS - (monotonic() - self.started))
                ),
            }

    def reset(self):
        self.keys.reset()
        return self.report()

    def close(self):
        self._finish("cancelled")
        self.thread.join(timeout=1)


class RecordingManager:
    def __init__(self, factory=NativeRecording):
        self.factory, self.current = factory, None
        self.lock = RLock()

    def start(self):
        with self.lock:
            if self.current and self.current.report(ping=False)["state"] in {
                "starting",
                "recording",
            }:
                raise PublicModuleError("hotkey_recording_busy")
            if self.current:
                self.current.close()
            self.current = self.factory()
            return self.current.report()

    def session(self, identifier):
        if self.current is None or identifier != self.current.id:
            raise PublicModuleError("hotkey_recording_expired")
        return self.current

    def report(self, identifier):
        with self.lock:
            return self.session(identifier).report()

    def reset(self, identifier):
        with self.lock:
            return self.session(identifier).reset()

    def cancel(self, identifier):
        with self.lock:
            session = self.session(identifier)
            session.close()
            return session.report(ping=False)

    def close(self):
        with self.lock:
            if self.current:
                self.current.close()

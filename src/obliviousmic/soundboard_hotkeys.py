"""A single message-pumped hook for all soundboard bindings."""

import ctypes
import sys
from ctypes import wintypes
from threading import Event, Thread

from .sdk import PublicModuleError
from .text_hotkey import MODIFIERS, KeyboardHook, parse_hotkey

STOP_PLAYBACK = "__soundboard_stop__"


class ShortcutBank:
    def __init__(self, bindings, *, is_playing=lambda: False):
        self.bindings = {parse_hotkey(value): key for key, value in bindings.items()}
        self.is_playing = is_playing
        self.held, self.consumed = set(), set()
        self.current = None

    def event(self, key, down, injected=False):
        if injected:
            return False, False
        if not down:
            self.held.discard(key)
            consumed = key in self.consumed
            self.consumed.discard(key)
            return consumed, False
        if key in self.held:
            return key in self.consumed, False
        self.held.add(key)
        modifiers = frozenset(
            name for name, codes in MODIFIERS.items() if self.held.intersection(codes)
        )
        target = self.bindings.get((key, modifiers))
        if key == 0x1B and not modifiers and self.is_playing():
            target = STOP_PLAYBACK
        if target is not None:
            self.current = target
            self.consumed.add(key)
            return True, True
        return False, False


class ShortcutListener:
    def __init__(self, bindings, trigger, *, stop_playback, is_playing):
        if sys.platform != "win32":
            raise PublicModuleError("soundboard_hotkey_unavailable")
        self.state = ShortcutBank(bindings, is_playing=is_playing)

        def dispatch(identifier):
            if identifier == STOP_PLAYBACK:
                stop_playback()
            else:
                trigger(identifier)

        self.stop_event, self.ready = Event(), Event()
        self.error = None
        self.thread = Thread(
            target=self._run, args=(dispatch,), name="obmic-soundboard-keys", daemon=True
        )
        self.thread.start()
        if not self.ready.wait(2) or self.error:
            self.close()
            raise PublicModuleError("soundboard_hotkey_unavailable")

    def _run(self, trigger):
        hook = None
        try:
            user = ctypes.WinDLL("user32", use_last_error=True)
            user.PeekMessageW.argtypes = [
                ctypes.POINTER(wintypes.MSG),
                wintypes.HWND,
                wintypes.UINT,
                wintypes.UINT,
                wintypes.UINT,
            ]
            user.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
            user.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
            user.DispatchMessageW.restype = ctypes.c_ssize_t
            hook = KeyboardHook("", lambda: trigger(self.state.current), state=self.state)
            self.ready.set()
            message = wintypes.MSG()
            while not self.stop_event.is_set():
                for _ in range(128):
                    if not user.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
                        break
                    user.TranslateMessage(ctypes.byref(message))
                    user.DispatchMessageW(ctypes.byref(message))
                self.stop_event.wait(0.01)
        except Exception:
            self.error = "soundboard_hotkey_unavailable"
        finally:
            if hook:
                hook.close()
            self.ready.set()

    def close(self):
        self.stop_event.set()
        self.thread.join(timeout=2)

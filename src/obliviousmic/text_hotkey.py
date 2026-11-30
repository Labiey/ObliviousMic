"""Owned Windows low-level hotkey; ordinary and injected typing passes through."""

import ctypes
from ctypes import wintypes

from .sdk import PublicModuleError

MODIFIERS = {"ctrl": (0xA2, 0xA3), "alt": (0xA4, 0xA5), "shift": (0xA0, 0xA1), "win": (0x5B, 0x5C)}
KEYS = {
    **{chr(i).lower(): i for i in range(65, 91)},
    **{str(i): 48 + i for i in range(10)},
    **{f"f{i}": 111 + i for i in range(1, 25)},
    "space": 32,
    "tab": 9,
    "enter": 13,
    "grave": 192,
}


def parse_hotkey(value):
    if not isinstance(value, str):
        raise PublicModuleError("text_overlay_hotkey_invalid")
    if not value.strip():
        return None
    parts = [p.strip().lower() for p in value.split("+")]
    parts = [{"control": "ctrl", "windows": "win", "cmd": "win"}.get(p, p) for p in parts]
    keys = [p for p in parts if p not in MODIFIERS]
    if len(set(parts)) != len(parts) or len(keys) != 1 or keys[0] not in KEYS:
        raise PublicModuleError("text_overlay_hotkey_invalid")
    modifiers = frozenset(p for p in parts if p in MODIFIERS)
    if not modifiers and not (keys[0].startswith("f") and len(keys[0]) > 1):
        raise PublicModuleError("text_overlay_hotkey_invalid")
    return KEYS[keys[0]], modifiers


class HotkeyState:
    """Pure key matching: one toggle per press, consume matching repeats/releases."""

    def __init__(self, hotkey):
        self.binding = parse_hotkey(hotkey)
        self.held = set()
        self.consumed = set()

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
        if self.binding and self.binding == (key, modifiers):
            self.consumed.add(key)
            return True, True
        return False, False


class KeyboardHook:
    """Install on the GUI thread, whose Tk message loop also pumps hook callbacks."""

    def __init__(self, hotkey, trigger, *, state=None, active=None):
        self.state = HotkeyState(hotkey) if state is None else state
        self.handle = None
        self.callback = None
        if state is None and self.state.binding is None:
            return
        self.user = ctypes.WinDLL("user32", use_last_error=True)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        callback_type = ctypes.WINFUNCTYPE(
            ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM
        )

        class Key(ctypes.Structure):
            _fields_ = [
                ("vk", wintypes.DWORD),
                ("scan", wintypes.DWORD),
                ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("extra", ctypes.c_size_t),
            ]

        self.user.SetWindowsHookExW.argtypes = [
            ctypes.c_int,
            callback_type,
            wintypes.HINSTANCE,
            wintypes.DWORD,
        ]
        self.user.SetWindowsHookExW.restype = wintypes.HANDLE
        self.user.CallNextHookEx.argtypes = [
            wintypes.HANDLE,
            ctypes.c_int,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        self.user.CallNextHookEx.restype = ctypes.c_ssize_t
        self.user.UnhookWindowsHookEx.argtypes = [wintypes.HANDLE]
        self.user.UnhookWindowsHookEx.restype = wintypes.BOOL
        self.user.GetAsyncKeyState.argtypes = [ctypes.c_int]
        self.user.GetAsyncKeyState.restype = wintypes.SHORT
        kernel.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        kernel.GetModuleHandleW.restype = wintypes.HMODULE
        for codes in MODIFIERS.values():
            self.state.held.update(k for k in codes if self.user.GetAsyncKeyState(k) & 0x8000)

        def callback(code, message, pointer):
            if code == 0 and message in (0x100, 0x101, 0x104, 0x105):
                if active is not None and not active():
                    return self.user.CallNextHookEx(None, code, message, pointer)
                value = ctypes.cast(pointer, ctypes.POINTER(Key)).contents
                consume, fire = self.state.event(
                    value.vk, message in (0x100, 0x104), bool(value.flags & 0x10)
                )
                if fire:
                    trigger()  # only enqueue; never focus, synthesize, or wait inside a hook
                if consume:
                    return 1
            return self.user.CallNextHookEx(None, code, message, pointer)

        self.callback = callback_type(callback)
        self.handle = self.user.SetWindowsHookExW(
            13, self.callback, kernel.GetModuleHandleW(None), 0
        )
        if not self.handle:
            raise PublicModuleError("text_overlay_hotkey_failed")

    def close(self):
        if self.handle:
            self.user.UnhookWindowsHookEx(self.handle)
            self.handle = None

"""Windows process-loopback WASAPI bindings. Imported only inside a bounded child.

Uses documented Core Audio COM interfaces; no injected DLLs, hooks or recordings.
API reference: Microsoft ApplicationLoopback sample (protocol reference only).
"""

import ctypes as c
import sys
import uuid
from contextlib import contextmanager
from threading import Event

if sys.platform != "win32":
    raise ImportError("Windows Core Audio is required")

HRESULT, DWORD, UINT64 = c.c_long, c.c_uint32, c.c_uint64
PTR = c.c_void_p
CALL = c.WINFUNCTYPE


class GUID(c.Structure):
    _fields_ = [("bytes", c.c_ubyte * 16)]

    def __init__(self, value):
        super().__init__((c.c_ubyte * 16).from_buffer_copy(uuid.UUID(value).bytes_le))


def check(result):
    if result < 0:
        raise OSError(f"Core Audio HRESULT 0x{result & 0xFFFFFFFF:08x}")


def call(pointer, index, result=HRESULT, args=()):
    table = c.cast(pointer, c.POINTER(c.POINTER(PTR))).contents
    return CALL(result, PTR, *args)(table[index])


def release(pointer):
    if pointer:
        call(pointer, 2, DWORD)(pointer)


def query(pointer, iid):
    result = PTR()
    check(
        call(pointer, 0, args=(c.POINTER(GUID), c.POINTER(PTR)))(
            pointer, c.byref(GUID(iid)), c.byref(result)
        )
    )
    return result


ole = c.OleDLL("ole32")
ole.CoInitializeEx.argtypes = [PTR, DWORD]
ole.CoInitializeEx.restype = HRESULT
ole.CoCreateInstance.argtypes = [c.POINTER(GUID), PTR, DWORD, c.POINTER(GUID), c.POINTER(PTR)]
ole.CoCreateInstance.restype = HRESULT


@contextmanager
def apartment():
    check(ole.CoInitializeEx(None, 0))
    try:
        yield
    finally:
        ole.CoUninitialize()


def audio_session_pids():
    """Enumerate render sessions on all active output devices, including idle sessions."""
    result = set()
    enumerator, devices = PTR(), PTR()
    with apartment():
        try:
            check(
                ole.CoCreateInstance(
                    c.byref(GUID("bcde0395-e52f-467c-8e3d-c4579291692e")),
                    None,
                    1,
                    c.byref(GUID("a95664d2-9614-4f35-a746-de8db63617e6")),
                    c.byref(enumerator),
                )
            )
            check(
                call(enumerator, 3, args=(c.c_int, DWORD, c.POINTER(PTR)))(
                    enumerator, 0, 1, c.byref(devices)
                )
            )
            count = DWORD()
            check(call(devices, 3, args=(c.POINTER(DWORD),))(devices, c.byref(count)))
            for index in range(min(count.value, 128)):
                device, manager, sessions = PTR(), PTR(), PTR()
                try:
                    check(
                        call(devices, 4, args=(DWORD, c.POINTER(PTR)))(
                            devices, index, c.byref(device)
                        )
                    )
                    check(
                        call(device, 3, args=(c.POINTER(GUID), DWORD, PTR, c.POINTER(PTR)))(
                            device,
                            c.byref(GUID("77aa99a0-1bd6-484f-8bc7-2c654c9a9b6f")),
                            1,
                            None,
                            c.byref(manager),
                        )
                    )
                    check(call(manager, 5, args=(c.POINTER(PTR),))(manager, c.byref(sessions)))
                    size = c.c_int()
                    check(call(sessions, 3, args=(c.POINTER(c.c_int),))(sessions, c.byref(size)))
                    for item in range(min(size.value, 2048)):
                        session, control = PTR(), PTR()
                        try:
                            check(
                                call(sessions, 4, args=(c.c_int, c.POINTER(PTR)))(
                                    sessions, item, c.byref(session)
                                )
                            )
                            control = query(session, "bfb7ff88-7239-4fc9-8fa2-07c950be9c6d")
                            pid = DWORD()
                            check(
                                call(control, 14, args=(c.POINTER(DWORD),))(control, c.byref(pid))
                            )
                            if pid.value:
                                result.add(pid.value)
                        except OSError:
                            continue
                        finally:
                            release(control)
                            release(session)
                except OSError:
                    continue
                finally:
                    for pointer in (sessions, manager, device):
                        release(pointer)
        finally:
            release(devices)
            release(enumerator)
    return result


class Activation(c.Structure):
    _fields_ = [("type", DWORD), ("pid", DWORD), ("mode", DWORD)]


class Blob(c.Structure):
    _fields_ = [("size", DWORD), ("data", PTR)]


class Variant(c.Structure):
    _fields_ = [("vt", c.c_ushort), ("reserved", c.c_ushort * 3), ("blob", Blob)]


class WaveFormat(c.Structure):
    _pack_ = 1
    _fields_ = [
        ("tag", c.c_ushort),
        ("channels", c.c_ushort),
        ("rate", DWORD),
        ("bytes_per_second", DWORD),
        ("align", c.c_ushort),
        ("bits", c.c_ushort),
        ("extra", c.c_ushort),
    ]


class Loopback:
    """All COM audio operations belong to the child's main MTA thread."""

    def __init__(self, pid):
        self.client, self.capture = PTR(), PTR()
        self.event = None
        completed = Event()
        self.hr = -2147467259
        self.refs = 1
        self.activation = Activation(1, pid, 0)  # Include only the selected process tree.
        self.variant = Variant(
            65,
            (c.c_ushort * 3)(),
            Blob(c.sizeof(self.activation), c.cast(c.pointer(self.activation), PTR)),
        )
        qitype = CALL(HRESULT, PTR, c.POINTER(GUID), c.POINTER(PTR))
        reftype = CALL(DWORD, PTR)
        donetype = CALL(HRESULT, PTR, PTR)
        allowed = {
            bytes(GUID(value).bytes)
            for value in (
                "00000000-0000-0000-c000-000000000046",
                "41d949ab-9862-444a-80f6-c261334da5eb",
                "94ea2b94-e9cc-49e0-c0ff-ee64ca8f5b90",  # IAgileObject marker.
            )
        }

        def qi(_this, iid, out):
            if bytes(iid.contents.bytes) not in allowed:
                out[0] = None
                return -2147467262
            out[0] = c.addressof(self.handler)
            self.refs += 1
            return 0

        def add(_this):
            self.refs += 1
            return self.refs

        def drop(_this):
            self.refs -= 1
            return self.refs

        def done(_this, operation):
            unknown = PTR()
            activation_result = HRESULT()
            try:
                check(
                    call(operation, 3, args=(c.POINTER(HRESULT), c.POINTER(PTR)))(
                        operation, c.byref(activation_result), c.byref(unknown)
                    )
                )
                check(activation_result.value)
                self.client = query(unknown, "1cb9ad4c-dbfa-4c32-b178-c2f568a703b2")
                self.hr = 0
            except OSError:
                self.hr = activation_result.value or -2147467259
            finally:
                release(unknown)
                completed.set()
            return 0

        self.callbacks = (qitype(qi), reftype(add), reftype(drop), donetype(done))
        self.table = (PTR * 4)(*[c.cast(item, PTR) for item in self.callbacks])
        self.handler = c.pointer(self.table)
        operation = PTR()
        mmdev = c.WinDLL("Mmdevapi")
        activate = mmdev.ActivateAudioInterfaceAsync
        activate.argtypes = [c.c_wchar_p, c.POINTER(GUID), c.POINTER(Variant), PTR, c.POINTER(PTR)]
        activate.restype = HRESULT
        try:
            check(
                activate(
                    "VAD\\Process_Loopback",
                    c.byref(GUID("1cb9ad4c-dbfa-4c32-b178-c2f568a703b2")),
                    c.byref(self.variant),
                    c.byref(self.handler),
                    c.byref(operation),
                )
            )
            if not completed.wait(6):
                # The parent kills this child on timeout; callback storage must stay alive.
                import os

                os._exit(70)
            check(self.hr)
            fmt = WaveFormat(3, 2, 48000, 384000, 8, 32, 0)  # IEEE float stereo.
            check(
                call(self.client, 3, args=(c.c_int, DWORD, c.c_int64, c.c_int64, PTR, PTR))(
                    self.client,
                    0,
                    0x80000000 | 0x08000000 | 0x00020000 | 0x00040000,
                    0,
                    0,
                    c.byref(fmt),
                    None,
                )
            )
            check(
                call(self.client, 14, args=(c.POINTER(GUID), c.POINTER(PTR)))(
                    self.client,
                    c.byref(GUID("c8adbd64-e71e-48a0-a4de-185c395cd317")),
                    c.byref(self.capture),
                )
            )
            self.kernel = c.WinDLL("kernel32", use_last_error=True)
            self.kernel.CreateEventW.argtypes = [PTR, c.c_int, c.c_int, c.c_wchar_p]
            self.kernel.CreateEventW.restype = PTR
            self.kernel.CloseHandle.argtypes = [PTR]
            self.event = self.kernel.CreateEventW(None, False, False, None)
            if not self.event:
                raise OSError("event creation failed")
            check(call(self.client, 13, args=(PTR,))(self.client, self.event))
        except Exception:
            self.close()
            raise
        finally:
            release(operation)

    def start(self):
        check(call(self.client, 10)(self.client))

    def packets(self):
        """Copy buffers before releasing WASAPI ownership; retain no native pointers."""
        count = DWORD()
        check(call(self.capture, 5, args=(c.POINTER(DWORD),))(self.capture, c.byref(count)))
        for _ in range(256):
            if not count.value:
                return
            data, frames, flags, position, qpc = PTR(), DWORD(), DWORD(), UINT64(), UINT64()
            check(
                call(
                    self.capture,
                    3,
                    args=(
                        c.POINTER(PTR),
                        c.POINTER(DWORD),
                        c.POINTER(DWORD),
                        c.POINTER(UINT64),
                        c.POINTER(UINT64),
                    ),
                )(
                    self.capture,
                    c.byref(data),
                    c.byref(frames),
                    c.byref(flags),
                    c.byref(position),
                    c.byref(qpc),
                )
            )
            try:
                if frames.value > 48000:
                    raise OSError("invalid capture packet bound")
                payload = (
                    bytes(frames.value * 8)
                    if flags.value & 2
                    else c.string_at(data, frames.value * 8)
                )
            finally:
                check(call(self.capture, 4, args=(DWORD,))(self.capture, frames.value))
            yield payload, flags.value
            check(call(self.capture, 5, args=(c.POINTER(DWORD),))(self.capture, c.byref(count)))
        raise OSError("capture packet limit exceeded")

    def close(self):
        if self.client:
            call(self.client, 11)(self.client)
        release(self.capture)
        release(self.client)
        self.capture, self.client = PTR(), PTR()
        if self.event:
            self.kernel.CloseHandle(self.event)
            self.event = None

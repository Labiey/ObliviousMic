"""Read borrowed PortAudio WASAPI IMMDevices without opening audio streams.

PaWasapi_GetIMMDevice returns PortAudio-owned pointers. Only GetId's allocated
string is freed here; never Release the borrowed IMMDevice.
"""

import sys


def endpoint_ids(backend, indices):
    if sys.platform != "win32" or getattr(backend, "__name__", None) != "sounddevice":
        return None
    import ctypes as c

    result = {}
    try:
        library = c.CDLL(backend._libname)
        get_device = library.PaWasapi_GetIMMDevice
        get_device.argtypes = [c.c_int, c.POINTER(c.c_void_p)]
        get_device.restype = c.c_int
        ole = c.WinDLL("ole32")
        ole.CoInitializeEx.argtypes = [c.c_void_p, c.c_uint32]
        ole.CoInitializeEx.restype = c.c_long
        ole.CoTaskMemFree.argtypes = [c.c_void_p]
        ole.CoTaskMemFree.restype = None
        initialized = ole.CoInitializeEx(None, 0)
        if initialized < 0 and initialized != -2147417850:  # RPC_E_CHANGED_MODE
            return result
        try:
            for index in indices:
                device = c.c_void_p()
                if get_device(index, c.byref(device)) < 0 or not device:
                    continue
                table = c.cast(device, c.POINTER(c.POINTER(c.c_void_p))).contents
                get_id = c.WINFUNCTYPE(c.c_long, c.c_void_p, c.POINTER(c.c_void_p))(table[5])
                text = c.c_void_p()
                try:
                    if get_id(device, c.byref(text)) >= 0 and text:
                        value = c.wstring_at(text)
                        if 0 < len(value) <= 4096:
                            result[index] = value
                finally:
                    if text:
                        ole.CoTaskMemFree(text)
        finally:
            if initialized >= 0:
                ole.CoUninitialize()
    except (AttributeError, OSError, ValueError):
        pass  # Missing native identity makes WASAPI unselectable, never a name fallback.
    return result

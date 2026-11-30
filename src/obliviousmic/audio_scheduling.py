"""Best-effort, scoped Windows multimedia scheduling for the audio worker."""

import ctypes
import sys
from ctypes import wintypes


def _load_avrt():
    api = ctypes.WinDLL("avrt", use_last_error=True)
    api.AvSetMmThreadCharacteristicsW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
    api.AvSetMmThreadCharacteristicsW.restype = wintypes.HANDLE
    api.AvRevertMmThreadCharacteristics.argtypes = [wintypes.HANDLE]
    api.AvRevertMmThreadCharacteristics.restype = wintypes.BOOL
    return api


class AudioScheduling:
    """Register and revert on the same worker; never change process affinity."""

    def __init__(self):
        self.api = self.handle = None
        self.status = {
            "policy": "mmcss_pro_audio",
            "state": "pending",
            "registration_succeeded": False,
            "error_code": None,
        }

    def __enter__(self):
        if sys.platform != "win32":
            self.status["state"] = "unsupported"
            return self
        try:
            self.api = _load_avrt()
            index = wintypes.DWORD()
            self.handle = self.api.AvSetMmThreadCharacteristicsW("Pro Audio", ctypes.byref(index))
            self.status.update(
                state="active" if self.handle else "unavailable",
                registration_succeeded=bool(self.handle),
                error_code=None if self.handle else ctypes.get_last_error(),
            )
        except (OSError, AttributeError):
            self.status["state"] = "unavailable"
        return self

    def __exit__(self, *_):
        if self.handle:
            try:
                reverted = self.api.AvRevertMmThreadCharacteristics(self.handle)
                self.status.update(
                    state="reverted" if reverted else "revert_failed",
                    error_code=None if reverted else ctypes.get_last_error(),
                )
            except (OSError, AttributeError):
                self.status["state"] = "revert_failed"
            finally:
                self.handle = None

    def report(self):
        return dict(self.status)

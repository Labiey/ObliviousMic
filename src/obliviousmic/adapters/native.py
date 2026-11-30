"""C ABI v1 bridge with opaque instance handles and host-owned fixed buffers."""

import ctypes as c
import os

if os.name == "nt":
    from _ctypes import FreeLibrary as close_library
else:
    from _ctypes import dlclose as close_library

import numpy as np

from .python import ContractAdapter
from .wire import MAX_JSON, MAX_SAMPLES, decode, dumps, encode, loads, pcm_extent


class Buffers(c.Structure):
    _fields_ = [
        ("struct_size", c.c_uint32),
        ("abi_version", c.c_uint32),
        ("input", c.POINTER(c.c_float)),
        ("input_samples", c.c_uint64),
        ("output", c.POINTER(c.c_float)),
        ("output_capacity", c.c_uint64),
        ("response", c.POINTER(c.c_char)),
        ("response_capacity", c.c_uint64),
        ("response_size", c.c_uint64),
        ("output_samples", c.c_uint64),
    ]


class NativeModule:
    def __init__(self, library, manifest, *, max_samples=MAX_SAMPLES):
        self.handle = None
        self.lib = c.CDLL(str(library))
        try:
            self._initialize(manifest, max_samples)
        except Exception:
            self.dispose()
            raise

    def _initialize(self, manifest, max_samples):
        self.lib.obmic_abi_version.argtypes = []
        self.lib.obmic_abi_version.restype = c.c_uint32
        if self.lib.obmic_abi_version() != 1:
            raise ValueError("incompatible Native C ABI version")
        self.lib.obmic_create.argtypes = [c.c_char_p, c.c_uint64]
        self.lib.obmic_create.restype = c.c_void_p
        self.lib.obmic_call.argtypes = [
            c.c_void_p,
            c.c_char_p,
            c.c_char_p,
            c.c_uint64,
            c.POINTER(Buffers),
        ]
        self.lib.obmic_call.restype = c.c_int32
        self.lib.obmic_destroy.argtypes = [c.c_void_p]
        self.lib.obmic_destroy.restype = None
        configuration = dumps(manifest)
        self.handle = self.lib.obmic_create(configuration, len(configuration))
        if not self.handle:
            raise ValueError("native create failed")
        self.input = np.empty(max_samples, np.float32)
        self.output = np.empty(max_samples, np.float32)
        self.response = c.create_string_buffer(MAX_JSON)

    def _call(self, method, *args):
        if not self.handle:
            raise RuntimeError("native instance is disposed")
        envelope = encode(list(args), self.input)
        request = dumps(envelope)
        buffers = Buffers(
            c.sizeof(Buffers),
            1,
            self.input.ctypes.data_as(c.POINTER(c.c_float)),
            pcm_extent(envelope),
            self.output.ctypes.data_as(c.POINTER(c.c_float)),
            self.output.size,
            self.response,
            MAX_JSON,
            0,
            0,
        )
        status = self.lib.obmic_call(
            self.handle, method.encode("ascii"), request, len(request), c.byref(buffers)
        )
        if status != 0:
            raise RuntimeError(f"native {method} returned error {status}")
        if buffers.struct_size != c.sizeof(Buffers) or buffers.abi_version != 1:
            raise ValueError("native response changed ABI header")
        if not 0 < buffers.response_size <= MAX_JSON or buffers.output_samples > self.output.size:
            raise ValueError("native response exceeds owned buffer bounds")
        return decode(
            loads(c.string_at(self.response, buffers.response_size)),
            self.output[: buffers.output_samples],
        )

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
        try:
            if self.handle:
                handle, self.handle = self.handle, None
                self.lib.obmic_destroy(handle)
        finally:
            if self.lib:
                # ctypes does not unload a CDLL automatically. Exactly one OS
                # reference is released for this instance, after all calls end.
                library, self.lib = self.lib, None
                close_library(library._handle)


class NativeAdapter(ContractAdapter):
    def __init__(self, registration, node_instance_id):
        if registration.manifest.document["runtime"]["kind"] != "native":
            raise ValueError("NativeAdapter requires a native module")
        super().__init__(registration, node_instance_id)

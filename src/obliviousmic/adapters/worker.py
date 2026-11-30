"""Reference Python IPC worker. External languages implement the same wire protocol."""

import argparse
import contextlib
import importlib
import os
import sys
from multiprocessing.shared_memory import SharedMemory

import numpy as np

from obliviousmic.sdk.errors import public_error_code

from .wire import MAX_SAMPLES, PROTOCOL, decode, encode, read_frame, write_frame


def attach_shared(name):
    """Attach without giving a standalone subprocess ownership of unlink."""
    extra = {"track": False} if sys.version_info >= (3, 13) else {}
    shm = SharedMemory(name=name, **extra)
    if sys.version_info < (3, 13) and os.name != "nt":
        from multiprocessing import resource_tracker

        resource_tracker.unregister(shm._name, "shared_memory")
    return shm


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True)
    parser.add_argument("--entrypoint", required=True)
    args = parser.parse_args()
    source, target = sys.stdin.buffer, sys.stdout.buffer
    hello = read_frame(source)
    options = hello["args"]
    if hello["method"] != "hello" or options["protocol"] != PROTOCOL:
        raise ValueError("unsupported worker protocol")
    count = options["samples"]
    if type(count) is not int or not 1 <= count <= MAX_SAMPLES:
        raise ValueError("invalid shared slot size")
    # Standalone workers must not unlink the parent's segment when they exit.
    shm = attach_shared(options["shm"])
    samples = np.ndarray((2, count), np.float32, buffer=shm.buf)
    instance = None
    sequence = hello["sequence"]
    try:
        with contextlib.redirect_stdout(sys.stderr):
            sys.path.insert(0, args.root)
            module, name = args.entrypoint.split(":")
            instance = getattr(importlib.import_module(module), name)()
        write_frame(target, {"protocol": PROTOCOL, "sequence": sequence, "result": None})
        methods = {
            "describe",
            "prepare",
            "start",
            "process",
            "update_parameters",
            "report_latency",
            "report_monitor",
            "flush",
            "reset",
            "stop",
            "dispose",
            "ping",
        }
        while True:
            request = read_frame(source)
            if request["protocol"] != PROTOCOL or request["sequence"] != sequence + 1:
                raise ValueError("worker sequence/protocol mismatch")
            sequence = request["sequence"]
            method = request["method"]
            try:
                if method not in methods:
                    raise ValueError("unknown worker lifecycle method")
                with contextlib.redirect_stdout(sys.stderr):
                    result = (
                        {}
                        if method == "report_monitor" and not hasattr(instance, method)
                        else None
                        if method == "ping"
                        else getattr(instance, method)(
                            *decode(request["args"], samples[0], copy_audio=False)
                        )
                    )
                    result = encode(result, samples[1])
                response = {"protocol": PROTOCOL, "sequence": sequence, "result": result}
            except Exception as exc:
                response = {"protocol": PROTOCOL, "sequence": sequence, "error": type(exc).__name__}
                code = public_error_code(exc)
                if code is not None:
                    response["error_code"] = code
            write_frame(target, response)
            if method == "dispose":
                instance = None
                break
    finally:
        if instance:
            with contextlib.redirect_stdout(sys.stderr):
                instance.dispose()
        samples = None
        shm.close()


if __name__ == "__main__":
    main()

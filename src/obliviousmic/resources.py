"""Budgeted reference-counted explicit-state model sessions with serialized inference."""

import json
import sys
from concurrent.futures import Future
from dataclasses import dataclass
from threading import RLock

import numpy as np

from .storage import digest_file


def configure_local_model_imports():
    """Use OpenVINO's optional telemetry fallback in this local application's process.

    Importing OpenVINO also imports its conversion tools, whose optional
    openvino_telemetry starts a network executor. Marking the optional package
    unavailable selects their shipped ImportError -> telemetry_stub path before
    any model factory runs. Do not replace a library an embedding caller already
    imported, edit machine-wide consent, or shut down somebody else's executor.
    """
    sys.modules.setdefault("openvino_telemetry", None)


@dataclass(frozen=True)
class ResourceKey:
    artifact_sha256: str
    backend: str
    device: str
    options: str


def session_key(path, config):
    options = {
        k: config[k]
        for k in (
            "threads",
            "win",
            "hop",
            "window_ms",
            "veto_window_ms",
            "compute_type",
            "memory_multiplier",
            "config_asset",
            "tokenizer_asset",
            "vocabulary_asset",
        )
        if k in config
    }
    return ResourceKey(
        digest_file(path), config["engine"], config["device"], json.dumps(options, sort_keys=True)
    )


def reservation_bytes(path, config):
    from pathlib import Path

    multiplier = config.get("memory_multiplier", 4)
    if type(multiplier) is not int or not 1 <= multiplier <= 16:
        raise ValueError("memory_multiplier must be an integer from 1 to 16")
    return Path(path).stat().st_size * multiplier


def default_memory_budget():
    # Shared model reservation only; this does not claim an RSS or GPU limit.
    try:
        import psutil

        return max(512 * 1024**2, min(2 * 1024**3, psutil.virtual_memory().total // 4))
    except ImportError:
        return 1024 * 1024**2


class LockedSession:
    """The only shared session surface; recurrent state always comes from the caller.

    OpenVINO infer-request output views are copied under the same lock before the
    request is reused, preventing one instance from overwriting another's states.
    """

    def __init__(self, raw):
        self.raw = raw
        self.lock = RLock()

    def __getattr__(self, name):
        return getattr(self.raw, name)

    def run(self, names, feeds):
        with self.lock:
            return [np.array(value, copy=True) for value in self.raw.run(names, feeds)]


class Lease:
    def __init__(self, pool, key, value):
        self.pool, self.key, self.value = pool, key, value
        self.released = False

    def release(self):
        with self.pool.lock:
            if not self.released:
                self.pool.release(self.key)
                self.released = True


class ResourcePool:
    def __init__(self, max_bytes=None):
        if max_bytes is None:
            max_bytes = default_memory_budget()
        if type(max_bytes) is not int or max_bytes <= 0:
            raise ValueError("resource budget must be positive")
        configure_local_model_imports()
        self.max_bytes = max_bytes
        self.entries = {}
        self.lock = RLock()

    @property
    def used_bytes(self):
        return sum(entry["bytes"] for entry in self.entries.values())

    def can_fit(self, requirements):
        with self.lock:
            active = sum(e["bytes"] for e in self.entries.values() if e["refs"])
            extra = sum(
                size
                for key, size in requirements.items()
                if key not in self.entries or not self.entries[key]["refs"]
            )
            return active + extra <= self.max_bytes

    def acquire(self, key, size, factory):
        creator = False
        with self.lock:
            if key in self.entries:
                entry = self.entries[key]
                entry["refs"] += 1
            else:
                for old in list(self.entries):
                    if self.used_bytes + size <= self.max_bytes:
                        break
                    if not self.entries[old]["refs"]:
                        del self.entries[old]
                if type(size) is not int or size <= 0 or self.used_bytes + size > self.max_bytes:
                    raise MemoryError("no_memory_for_warm_swap")
                entry = {"value": None, "refs": 1, "bytes": size, "ready": Future()}
                self.entries[key] = entry
                creator = True
        # Loading never holds the metadata lock used by telemetry/audio control.
        if creator:
            try:
                value = factory()
                with self.lock:
                    entry["value"] = value
                    entry["ready"].set_result(value)
            except Exception as exc:
                with self.lock:
                    self.entries.pop(key, None)
                    entry["ready"].set_exception(exc)
                raise
        return Lease(self, key, entry["ready"].result())

    def acquire_session(self, path, config, factory):
        # This is a configured reservation, not a measured RSS/VRAM promise.
        return self.acquire(
            session_key(path, config),
            reservation_bytes(path, config),
            lambda: LockedSession(factory()),
        )

    def release(self, key):
        with self.lock:
            entry = self.entries[key]
            if entry["refs"] <= 0:
                raise ValueError("resource reference underflow")
            entry["refs"] -= 1

    def clear_unused(self):
        with self.lock:
            for key in list(self.entries):
                if not self.entries[key]["refs"]:
                    del self.entries[key]

    def report(self):
        with self.lock:
            return {
                "reserved_bytes": self.used_bytes,
                "budget_bytes": self.max_bytes,
                "resources": [
                    {
                        "hash": key.artifact_sha256,
                        "backend": key.backend,
                        "device": key.device,
                        "references": value["refs"],
                        "reserved_bytes": value["bytes"],
                    }
                    for key, value in self.entries.items()
                ],
            }

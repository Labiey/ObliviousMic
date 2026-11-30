"""Reference-counted module-owned service lifetimes, separate from model memory."""

import hashlib
from concurrent.futures import Future
from threading import RLock


class ServiceLease:
    def __init__(self, pool, key, value):
        self.pool, self.key, self.value = pool, key, value
        self.released = False

    def release(self):
        with self.pool.lock:
            if self.released:
                return
            self.released = True
        self.pool.release(self.key)


class ExternalServices:
    def __init__(self):
        self.lock = RLock()
        self.entries = {}
        self.closed = False

    def acquire(self, key, factory):
        if not isinstance(key, str) or not 0 < len(key) <= 4096:
            raise ValueError("invalid external service key")
        with self.lock:
            if self.closed:
                raise ValueError("external service pool is closed")
            creator = key not in self.entries
            if creator:
                self.entries[key] = {"references": 0, "ready": Future()}
            entry = self.entries[key]
            entry["references"] += 1
        if creator:
            try:
                value = factory()
                if not callable(getattr(value, "close", None)):
                    raise ValueError("external service must provide close")
                entry["ready"].set_result(value)
            except BaseException as exc:
                with self.lock:
                    self.entries.pop(key, None)
                entry["ready"].set_exception(exc)
        return ServiceLease(self, key, entry["ready"].result())

    def release(self, key):
        with self.lock:
            entry = self.entries[key]
            entry["references"] -= 1
            if entry["references"] == 0:
                # Serialize retirement with acquisition: a new graph must not adopt
                # an old endpoint while its final owner is terminating it.
                try:
                    entry["ready"].result().close()
                finally:
                    del self.entries[key]

    def close(self):
        # Active module calls retain their lease until their bounded worker exits.
        with self.lock:
            self.closed = True

    def report(self):
        with self.lock:
            return [
                {
                    "id": hashlib.sha256(key.encode()).hexdigest(),
                    "references": entry["references"],
                    "state": "ready" if entry["ready"].done() else "starting",
                }
                for key, entry in self.entries.items()
            ]

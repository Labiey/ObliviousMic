"""Local data paths and crash-consistent JSON."""

import hashlib
import json
import os
import re
import tempfile
from contextlib import contextmanager
from datetime import UTC, datetime
from errno import EACCES, EAGAIN, EDEADLK
from pathlib import Path
from threading import RLock


def default_data_root() -> Path:
    return Path.cwd() / "data"


@contextmanager
def backend_data_lock(root, *, host, port):
    """Hold an OS lease on one data root for the lifetime of the backend."""
    path = contained(root, "state", "server.lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as lock:
        lock.seek(0)
        try:
            if os.name == "nt":
                from msvcrt import LK_NBLCK, locking

                locking(lock.fileno(), LK_NBLCK, 1)
            else:
                from fcntl import LOCK_EX, LOCK_NB, flock

                flock(lock.fileno(), LOCK_EX | LOCK_NB)
        except OSError as exc:
            if exc.errno not in {EACCES, EAGAIN, EDEADLK}:
                raise
            raise ValueError(f"data_directory_in_use: {root}") from exc
        atomic_json(path.with_suffix(".json"), {"pid": os.getpid(), "host": host, "port": port})
        # Retain the lock file so every future opener locks the same file.
        yield


def identifier(value):
    if (
        not isinstance(value, str)
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", value)
        or value in {".", ".."}
    ):
        raise ValueError("invalid storage identifier")
    return value


def contained(root, *parts):
    root = Path(root).resolve()
    path = root.joinpath(*parts).resolve()
    if path != root and root not in path.parents:
        raise ValueError("path escapes managed directory")
    return path


@contextmanager
def runtime_temp_directory(root):
    """Use the data directory for temporary files in the CLI and its child processes."""
    directory = contained(root, "tmp")
    directory.mkdir(parents=True, exist_ok=True)
    variables = ("TMPDIR", "TEMP", "TMP")
    previous_environment = {key: os.environ.get(key) for key in variables}
    previous_tempdir = tempfile.tempdir
    try:
        os.environ.update(dict.fromkeys(variables, str(directory)))
        # tempfile may already have cached the system temporary directory.
        tempfile.tempdir = str(directory)
        yield
    finally:
        tempfile.tempdir = previous_tempdir
        for key, value in previous_environment.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def digest_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for data in iter(lambda: handle.read(1 << 20), b""):
            digest.update(data)
    return digest.hexdigest()


def utc_now():
    return datetime.now(UTC).isoformat()


def atomic_json(path, payload):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".obmic-", suffix=".partial", dir=path.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, sort_keys=True, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


class StateStore:
    def __init__(self, root=None, *, state_directory=None):
        self.root = Path(root or default_data_root()).resolve()
        self.state = contained(self.root, state_directory or "state")
        self.lock = RLock()

    @property
    def main_path(self):
        return contained(self.state, "main.json")

    @staticmethod
    def _seal(record):
        record = {k: v for k, v in record.items() if k != "snapshot_sha256"}
        raw = json.dumps(record, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        return {**record, "snapshot_sha256": hashlib.sha256(raw).hexdigest()}

    def _read_snapshot(self, path, expected=None):
        record = json.loads(path.read_text("utf-8"))
        digest = record.get("snapshot_sha256")
        if digest != self._seal(record)["snapshot_sha256"] or (expected and digest != expected):
            raise ValueError("stable graph snapshot hash mismatch")
        return {k: v for k, v in record.items() if k != "snapshot_sha256"}

    def next_graph_revision(self, graph_id, *, after=0):
        """Allocate an internal concurrency token, without creating a history file."""
        if type(after) is not int or after < 0:
            raise ValueError("invalid graph revision")
        identifier(graph_id)
        latest = after
        try:
            saved = self.load_stable()
            if saved and saved["graph"]["graph_id"] == graph_id:
                latest = max(latest, saved["graph"]["revision"])
        except (OSError, ValueError, KeyError, TypeError):
            pass  # A damaged main must not prevent applying a corrected preview.
        return latest + 1

    def save_stable(self, compiled, *, context=None):
        record = {
            "graph": compiled.definition,
            "compiled": compiled.report(),
            "saved_at": utc_now(),
            "parameters": {},
            "context": context or {},
        }
        with self.lock:
            # A single atomic replacement promotes the prepared candidate. If it
            # fails, the previous main (including live overrides) remains intact.
            atomic_json(self.main_path, self._seal(record))

    def load_stable(self):
        with self.lock:
            if self.main_path.exists():
                record = self._read_snapshot(self.main_path)
                return record
            return None

    def save_parameters(self, graph_id, revision, node_id, record):
        identifier(graph_id)
        identifier(node_id)
        with self.lock:
            main = self.load_stable()
            if not main or (main["graph"]["graph_id"], main["graph"]["revision"]) != (
                graph_id,
                revision,
            ):
                return False  # A delayed update from an old runtime cannot affect the new main.
            if node_id not in {n["id"] for n in main["graph"]["nodes"]}:
                raise ValueError("unknown main node")
            main.setdefault("parameters", {})[node_id] = record
            atomic_json(self.main_path, self._seal(main))
            return True

    def parameters(self, graph_id, revision, node_id):
        with self.lock:
            main = self.load_stable()
            if not main or (main["graph"]["graph_id"], main["graph"]["revision"]) != (
                graph_id,
                revision,
            ):
                return None
            return main.get("parameters", {}).get(node_id)

"""One local JSON Lines diagnostic log per backend session."""

import json
import re
import sys
from contextlib import contextmanager
from datetime import datetime
from itertools import count
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event, Thread
from uuid import uuid4

from .sdk.errors import public_error_code
from .storage import contained

DEFAULT_LOG_RETENTION = 20
_LOG_NAME = re.compile(r"backend-\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.\d{6}(_\d{4,})?\.log")
_writer = None


def timestamp():
    return datetime.now().astimezone().isoformat(timespec="milliseconds")


class RuntimeFault(ValueError):
    """Framework-owned failure information, carried through exception wrappers."""

    def __init__(self, code=None, **location):
        super().__init__(code or "module execution failed")
        self.code = code
        self.location = location


def _exception_chain(error):
    seen = set()
    while error is not None and id(error) not in seen and len(seen) < 32:
        seen.add(id(error))
        yield error
        error = error.__cause__ or (None if error.__suppress_context__ else error.__context__)


def _stack(error):
    # Avoid str(error), source lines, full paths and frame locals. Third-party
    # errors can contain requests, keys, transcript text or model/user paths.
    trace = error.__traceback__
    frames = []
    while trace is not None:
        code = trace.tb_frame.f_code
        frames.append(
            {"file": Path(code.co_filename).name, "line": trace.tb_lineno, "function": code.co_name}
        )
        trace = trace.tb_next
    return {"type": type(error).__name__, "frames": frames}


def failure_summary(error, *, code, phase):
    location = {}
    reason = None
    for cause in _exception_chain(error):
        if isinstance(cause, RuntimeFault):
            reason = reason or cause.code
            for key, value in cause.location.items():
                location.setdefault(key, value)
    return {
        "failure_id": uuid4().hex,
        "at": timestamp(),
        "reason": public_error_code(error) or reason or code,
        "phase": phase,
        **location,
    }


class _Writer:
    def __init__(self, path, stream):
        self.path = path
        self.stream = stream
        self.failed = False
        self.queue = Queue(maxsize=1024)
        self.stop = Event()
        self.dropped = 0
        self.thread = Thread(target=self.run, name="obmic-log", daemon=True)

    def submit(self, payload):
        try:
            self.queue.put_nowait(payload)
        except Full:
            self.dropped += 1

    def write(self, payload):
        line = json.dumps(payload, ensure_ascii=False)
        try:
            self.stream.write(line + "\n")
            self.stream.flush()
        except OSError:
            self.report_write_failure()

    def report_write_failure(self):
        if self.failed:
            return
        self.failed = True
        try:
            print("Diagnostic log write failed. Check disk space and permissions.", file=sys.stderr)
        except OSError:
            pass

    def run(self):
        try:
            while True:
                try:
                    payload = self.queue.get(timeout=0.1)
                except Empty:
                    if self.stop.is_set():
                        break
                    continue
                self.write(payload)
                if self.dropped:
                    count, self.dropped = self.dropped, 0
                    self.write({"at": timestamp(), "event": "log_queue_full", "count": count})
        finally:
            try:
                self.stream.close()
            except OSError:
                self.report_write_failure()


def enabled():
    return _writer is not None


def record(event, *, error=None, **fields):
    writer = _writer
    if writer is not None:
        fields.setdefault("at", timestamp())
        if error is not None:
            fields["exceptions"] = [_stack(cause) for cause in _exception_chain(error)]
        writer.submit({"event": event, **fields})


def log_directory(root):
    return contained(root, "logs")


def _log_files(root):
    directory = log_directory(root)
    if not directory.exists():
        return []
    return sorted(
        (
            p
            for p in directory.iterdir()
            if _LOG_NAME.fullmatch(p.name) and not p.is_symlink() and p.is_file()
        ),
        key=lambda p: p.name,
        reverse=True,
    )


def log_file(root, name):
    if not _LOG_NAME.fullmatch(name):
        raise KeyError("diagnostic log")
    path = log_directory(root) / name
    if path.is_symlink() or not path.is_file():
        raise KeyError("diagnostic log")
    return path


def log_status(root):
    directory = log_directory(root)
    writer = _writer
    current = writer.path if writer is not None else None
    if current is None or current.parent != directory:
        return {"directory": str(directory), "current": None, "recording": False}
    return {
        "directory": str(directory),
        "current": current.name,
        "recording": not writer.failed,
    }


def log_history(root):
    return {
        **log_status(root),
        "files": [path.name for path in _log_files(root)],
    }


def prune_logs(root, keep):
    """Keep the current session and the newest managed history files."""
    try:
        current = log_status(root)["current"]
        history = [path for path in _log_files(root) if path.name != current]
    except (OSError, ValueError) as exc:
        record("log_cleanup_failed", error=exc)
        return
    for path in history[keep - int(current is not None) :]:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            record("log_cleanup_failed", error=exc, log=path.name)


@contextmanager
def diagnostic_log(root):
    global _writer
    try:
        started = datetime.now().astimezone()
        directory = log_directory(root)
        directory.mkdir(parents=True, exist_ok=True)
        stem = started.strftime("backend-%Y-%m-%d_%H-%M-%S.%f")
        for number in count():
            suffix = f"_{number:04d}" if number else ""
            path = directory / (stem + suffix + ".log")
            try:
                stream = path.open("x", encoding="utf-8", errors="backslashreplace")
            except FileExistsError:
                continue
            break
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Cannot open diagnostic log ({type(exc).__name__}).", file=sys.stderr)
        yield None
        return
    writer = _Writer(path, stream)
    writer.thread.start()
    _writer = writer
    try:
        yield path
    finally:
        _writer = None
        writer.stop.set()
        writer.thread.join(timeout=2)

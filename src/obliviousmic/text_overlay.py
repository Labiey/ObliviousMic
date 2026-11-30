"""Session-owned text windows; private text travels only over bounded child pipes."""

import json
import os
import queue
import re
import subprocess
import sys
from collections import OrderedDict
from importlib.resources import files
from threading import Event, Thread
from time import monotonic

from .sdk import PublicModuleError, TextSegment
from .sdk.manifest import validate
from .text_hotkey import parse_hotkey


def endpoint_schema(kind):
    schemas = json.loads(
        files("obliviousmic").joinpath("schemas/text-endpoint-settings-v1.json").read_text("utf-8")
    )
    return schemas["input" if kind == "core.text_source" else "output"]


def endpoint_settings(kind, supplied):
    schema = endpoint_schema(kind)
    try:
        validate(supplied, schema, "text_endpoint")
    except ValueError:
        raise PublicModuleError("text_overlay_settings_invalid") from None
    result = {k: p["default"] for k, p in schema["properties"].items()}
    result.update(supplied)
    if result["overlay_enabled"]:
        parse_hotkey(result["overlay_hotkey"])
    return result


class CaptionHistory:
    def __init__(self):
        self.entries = OrderedDict()

    def add(self, segment, now=None):
        previous = self.entries.get(segment.segment_id)
        if previous and segment.revision <= previous["revision"]:
            return False
        self.entries[segment.segment_id] = {
            "id": segment.segment_id,
            "revision": segment.revision,
            "text": segment.text,
            "updated_at": monotonic() if now is None else now,
        }
        while len(self.entries) > 256 or sum(len(v["text"]) for v in self.entries.values()) > 65536:
            self.entries.popitem(last=False)
        return True

    def snapshot(self):
        return list(self.entries.values())


def caption_text(entries, maximum, lifetime=0, now=None):
    now = monotonic() if now is None else now
    lines = []
    for entry in entries:
        if lifetime and now - entry["updated_at"] >= lifetime:
            continue
        lines.extend(
            s.strip()
            for s in re.split(r"(?<=[。！？!?])\s*|(?<=\.)\s+|\n+", entry["text"])
            if s.strip()
        )
    return "\n".join(lines[-maximum:])


class TextOverlay:
    def __init__(self, endpoint, kind, config, receive):
        if sys.platform != "win32":
            raise PublicModuleError("text_overlay_requires_windows")
        self.endpoint, self.kind, self.config = endpoint, kind, config
        self.closed = False
        self.ready = Event()
        self.initialized = False
        self.history = CaptionHistory()
        self.queue = queue.Queue(maxsize=64)
        self.status = {"state": "starting", "visible": False}
        environment = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        bootstrap = (
            "import sys;sys.path[:0]="
            + repr(sys.path)
            + ";from obliviousmic.text_window import main;main()"
        )
        self.process = subprocess.Popen(
            [getattr(sys, "_base_executable", sys.executable), "-B", "-c", bootstrap],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            encoding="utf-8",
            env=environment,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        self.writer = Thread(target=self._write, name="obmic-overlay-writer", daemon=True)
        self.reader = Thread(
            target=self._read, args=(receive,), name="obmic-overlay-reader", daemon=True
        )
        self.writer.start()
        self.reader.start()
        self.send({"action": "configure", "endpoint": endpoint, "kind": kind, "config": config})
        if not self.ready.wait(5) or not self.initialized:
            code = self.status.get("error", "text_overlay_unavailable")
            self.close()
            raise PublicModuleError(code)

    def _write(self):
        try:
            while (value := self.queue.get()) is not None:
                self.process.stdin.write(json.dumps(value, ensure_ascii=True) + "\n")
                self.process.stdin.flush()
        except (BrokenPipeError, OSError, ValueError):
            pass
        finally:
            try:
                self.process.stdin.close()
            except (BrokenPipeError, OSError, ValueError):
                pass

    def _read(self, receive):
        try:
            while line := self.process.stdout.readline(262145):
                if len(line) > 262144:
                    break
                value = json.loads(line)
                if value.get("action") == "submit":
                    receive(self, value)
                elif value.get("state") in {
                    "ready",
                    "visible",
                    "hidden",
                    "displayed",
                    "closed",
                    "error",
                }:
                    if value["state"] == "ready":
                        self.initialized = True
                    self.status = {
                        **self.status,
                        **{
                            k: v
                            for k, v in value.items()
                            if k
                            in {
                                "state",
                                "visible",
                                "error",
                                "hook_registered",
                                "sent",
                                "retained_sentences",
                                "x",
                                "y",
                                "width",
                                "height",
                                "opacity",
                                "click_through",
                                "no_activate",
                            }
                        },
                    }
                    self.ready.set()
        except (ValueError, OSError):
            pass
        finally:
            self.process.stdout.close()
            if not self.closed and self.status.get("state") != "error":
                self.status = {**self.status, "state": "closed", "visible": False}
            self.ready.set()

    def send(self, value):
        if self.closed or self.process.poll() is not None:
            return False
        try:
            self.queue.put_nowait(value)
            return True
        except queue.Full:
            # Caption payloads are complete snapshots, so coalescing is lossless.
            if value.get("action") == "captions":
                try:
                    self.queue.get_nowait()
                except queue.Empty:
                    pass
                try:
                    self.queue.put_nowait(value)
                    return True
                except queue.Full:
                    pass
            return False

    def caption(self, packet):
        if self.history.add(TextSegment.from_packet(packet)):
            self.send({"action": "captions", "entries": self.history.snapshot()})

    def report(self):
        return {**self.status, "state": "closed" if self.closed else self.status["state"]}

    def close(self):
        if self.closed:
            return
        self.closed = True
        while True:
            try:
                self.queue.get_nowait()
            except queue.Empty:
                break
        self.queue.put_nowait(None)  # EOF is the child's shutdown instruction.
        try:
            self.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=2)
        self.writer.join(1)
        self.reader.join(1)
        self.history.entries.clear()

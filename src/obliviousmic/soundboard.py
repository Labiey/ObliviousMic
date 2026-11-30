"""Persistent soundboard paths and bounded, continuously paced playback sources."""

import json
import uuid
from collections import deque
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from queue import Empty, Queue
from threading import Event, RLock, Thread

import numpy as np
import soundfile as sf
import soxr

from .sdk import AudioFormat, PublicModuleError
from .source_clock import SourceClock
from .storage import atomic_json, contained
from .text_hotkey import parse_hotkey

FORMAT = AudioFormat(48000, 2)
BLOCK = 480
MAX_VOICES = 8
MAX_FADE_MS = 10000
FORMATS = {"WAV", "WAVEX", "FLAC", "OGG", "MP3"}


def validate_fade_ms(value):
    if type(value) is not int or not 0 <= value <= MAX_FADE_MS:
        raise PublicModuleError("soundboard_entries_invalid")
    return value


def validate_entries(entries):
    if not isinstance(entries, list) or len(entries) > 64:
        raise PublicModuleError("soundboard_entries_invalid")
    ids, names, shortcuts = set(), set(), set()
    result = []
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {"id", "name", "hotkey", "path"}:
            raise PublicModuleError("soundboard_entries_invalid")
        if any(not isinstance(entry[k], str) for k in entry):
            raise PublicModuleError("soundboard_entries_invalid")
        try:
            uuid.UUID(entry["id"])
        except ValueError:
            raise PublicModuleError("soundboard_entries_invalid") from None
        name = entry["name"].strip()
        if not name or len(name) > 128 or len(entry["path"]) > 32768 or "\0" in entry["path"]:
            raise PublicModuleError("soundboard_entries_invalid")
        if len(entry["hotkey"]) > 96:
            raise PublicModuleError("soundboard_entries_invalid")
        hotkey = parse_hotkey(entry["hotkey"])
        if hotkey == (0x1B, frozenset()):
            raise PublicModuleError("soundboard_entries_invalid")
        if entry["id"] in ids or name.casefold() in names or hotkey and hotkey in shortcuts:
            raise PublicModuleError("soundboard_duplicate_entry")
        ids.add(entry["id"])
        names.add(name.casefold())
        if hotkey:
            shortcuts.add(hotkey)
        result.append({**entry, "name": name})
    return result


class SoundboardLibrary:
    def __init__(self, root):
        self.path = contained(root, "modules", "core.soundboard", "library.json")
        self.lock = RLock()

    def load(self):
        with self.lock:
            data = (
                json.loads(self.path.read_text("utf-8"))
                if self.path.exists()
                else {"revision": 0, "entries": [], "overlap": False, "fade_ms": 0}
            )
            if (
                not isinstance(data, dict)
                or set(data)
                != {
                    "revision",
                    "entries",
                    "overlap",
                    "fade_ms",
                }
                or type(data["overlap"]) is not bool
            ):
                raise PublicModuleError("soundboard_entries_invalid")
            return {
                "revision": data["revision"],
                "entries": validate_entries(data["entries"]),
                "overlap": data["overlap"],
                "fade_ms": validate_fade_ms(data["fade_ms"]),
            }

    def save(self, entries, expected_revision, *, overlap=False, fade_ms=0):
        entries = validate_entries(entries)
        fade_ms = validate_fade_ms(fade_ms)
        if type(overlap) is not bool:
            raise PublicModuleError("soundboard_entries_invalid")
        with self.lock:
            current = self.load()
            if type(expected_revision) is not int or current["revision"] != expected_revision:
                raise PublicModuleError("soundboard_library_changed")
            result = {
                "revision": expected_revision + 1,
                "entries": entries,
                "overlap": overlap,
                "fade_ms": fade_ms,
            }
            atomic_json(self.path, result)
            return result


def inspect_audio(path):
    try:
        source = Path(path).expanduser()
        if not source.is_absolute() or not source.is_file() or source.stat().st_size > 2**31:
            raise ValueError
        info = sf.info(source)
        if (
            info.format not in FORMATS
            or not 8000 <= info.samplerate <= 192000
            or info.channels not in {1, 2}
            or not 0 < info.duration <= 21600
        ):
            raise ValueError
        return {
            "path": str(source.resolve()),
            "sample_rate": info.samplerate,
            "channels": info.channels,
            "duration_seconds": round(info.duration, 3),
        }
    except (OSError, ValueError, RuntimeError):
        raise PublicModuleError("soundboard_audio_unavailable") from None


@dataclass
class _Voice:
    entry: dict
    pcm: Queue = field(default_factory=lambda: Queue(maxsize=32))


class SoundboardStream:
    """Paced playback with up to eight independently streamed voices.

    Each voice queues at most 32 blocks plus its bounded fade tail window.
    One decoder services all voices;
    audio callbacks only mix ready PCM and never read files.
    """

    def __init__(
        self,
        entries,
        *,
        callback,
        finished_callback,
        error_callback=None,
        listener_factory=None,
        overlap=False,
        fade_ms=0,
    ):
        if type(overlap) is not bool:
            raise PublicModuleError("soundboard_entries_invalid")
        self.entries = {e["id"]: e for e in validate_entries(entries)}
        self.overlap = overlap
        self.fade_ms = validate_fade_ms(fade_ms)
        self.callback, self.error_callback = callback, error_callback
        self.stop_event, self.wake_decoder = Event(), Event()
        self.lock = RLock()
        self.voices = {}
        self.voice_id = 0
        self.generation, self.current, self.error = 0, None, None
        self.failure_type = None
        self.state, self.played = "idle", 0
        self.listener = None
        self.decoder = self.renderer = None
        self.clock = None
        if listener_factory is None:
            from .soundboard_hotkeys import ShortcutListener

            listener_factory = ShortcutListener
        self.listener_factory = listener_factory

    def start(self):
        bindings = {e["id"]: e["hotkey"] for e in self.entries.values() if e["hotkey"].strip()}
        try:
            if bindings:
                self.listener = self.listener_factory(
                    bindings,
                    self.trigger,
                    stop_playback=self.stop_playback,
                    is_playing=self.is_playing,
                )
            self.decoder = Thread(target=self._decode, name="obmic-soundboard-decode", daemon=True)
            self.renderer = Thread(target=self._render, name="obmic-soundboard-clock", daemon=True)
            self.decoder.start()
            self.renderer.start()
        except Exception:
            self.close()
            raise

    def is_playing(self):
        with self.lock:
            return bool(self.voices)

    def stop_playback(self):
        """Cancel all clips, including pending decode and backpressured PCM."""
        with self.lock:
            active = bool(self.voices)
            self.generation += 1
            self.voices.clear()
            self.current, self.state = None, "idle"
        self.wake_decoder.set()
        return active

    def trigger(self, identifier):
        with self.lock:
            if self.stop_event.is_set() or identifier not in self.entries:
                return False
            if self.overlap and len(self.voices) >= MAX_VOICES:
                return False  # Keep already-playing clips intact at the resource limit.
            if not self.overlap:
                self.generation += 1
                self.voices.clear()
            self.voice_id += 1
            self.voices[self.voice_id] = _Voice(self.entries[identifier])
            self.current, self.error, self.state = identifier, None, "loading"
        self.wake_decoder.set()
        return True

    def _blocks(self, entry):
        fade_frames = self.fade_ms * FORMAT.sample_rate // 1000
        tail, buffered, position = deque(), 0, 0

        def envelope(part, remaining=None):
            nonlocal position
            if fade_frames:
                indices = np.arange(len(part), dtype=np.float64)
                gain = np.minimum((position + indices) / max(1, fade_frames - 1), 1.0)
                if remaining is not None:
                    gain = np.minimum(gain, (remaining - 1 - indices) / max(1, fade_frames - 1))
                part = part * gain.astype(np.float32)[:, None]
            position += len(part)
            return part if len(part) == BLOCK else np.pad(part, ((0, BLOCK - len(part)), (0, 0)))

        # Retain only the final fade interval. Compressed-file duration metadata
        # can be inaccurate, so fade against actual decoded PCM, before padding.
        with closing(self._decoded_blocks(entry)) as decoded:
            for part in decoded:
                if not fade_frames:
                    yield envelope(part)
                    continue
                tail.append(part)
                buffered += len(part)
                while buffered >= fade_frames + BLOCK:
                    part = tail.popleft()
                    buffered -= len(part)
                    yield envelope(part)
            while tail:
                part = tail.popleft()
                yield envelope(part, buffered)
                buffered -= len(part)

    def _decoded_blocks(self, entry):
        inspect_audio(entry["path"])
        with sf.SoundFile(entry["path"]) as source:
            if (
                source.format not in FORMATS
                or source.channels not in {1, 2}
                or not 8000 <= source.samplerate <= 192000
            ):
                raise ValueError("audio changed")
            converter = soxr.ResampleStream(source.samplerate, 48000, 2, dtype="float32")
            pending = np.empty((0, 2), np.float32)
            while not self.stop_event.is_set():
                raw = source.read(2048, dtype="float32", always_2d=True)
                if not np.isfinite(raw).all():
                    raise ValueError("nonfinite audio")
                if source.channels == 1:
                    raw = np.repeat(raw, 2, axis=1)
                end = len(raw) == 0
                part = converter.resample_chunk(raw, last=end)
                if not np.isfinite(part).all():
                    raise ValueError("nonfinite resampled audio")
                np.clip(part, -1.0, 1.0, out=part)
                pending = np.concatenate((pending, part))
                while len(pending) >= BLOCK:
                    yield pending[:BLOCK].copy()
                    pending = pending[BLOCK:]
                if end:
                    if len(pending):
                        yield pending
                    return

    def _decode(self):
        readers, completed = {}, set()
        try:
            while not self.stop_event.is_set():
                self.wake_decoder.clear()
                with self.lock:
                    voices = dict(self.voices)
                for identifier in readers.keys() - voices.keys():
                    readers.pop(identifier).close()
                    completed.discard(identifier)
                progress = False
                for identifier, voice in voices.items():
                    if voice.pcm.full() or identifier in completed:
                        continue
                    reader = readers.setdefault(identifier, self._blocks(voice.entry))
                    try:
                        part = next(reader)
                    except StopIteration:
                        part = None
                        completed.add(identifier)
                    except Exception:
                        part = None
                        completed.add(identifier)
                        with self.lock:
                            if self.voices.get(identifier) is voice:
                                self.error = "soundboard_audio_unavailable"
                    with self.lock:
                        if self.voices.get(identifier) is voice:
                            voice.pcm.put_nowait(part)
                            progress = True
                if not progress:
                    self.wake_decoder.wait(0.05)
        finally:
            for reader in readers.values():
                reader.close()

    def _render(self):
        self.clock = SourceClock(48000)
        pending = None
        try:
            while not self.stop_event.is_set():
                if self.listener and getattr(self.listener, "error", None):
                    raise PublicModuleError("soundboard_hotkey_unavailable")
                if not self.clock.wait(self.stop_event):
                    return
                if pending is None or pending[0] != self.generation:
                    samples = np.zeros((BLOCK, 2), np.float32)
                    playing = False
                    with self.lock:
                        for identifier, voice in list(self.voices.items()):
                            try:
                                part = voice.pcm.get_nowait()
                            except Empty:
                                continue
                            if part is None:
                                del self.voices[identifier]
                            else:
                                samples += part
                                playing = True
                        # Summation may exceed full scale even with valid source PCM.
                        np.clip(samples, -1.0, 1.0, out=samples)
                        pending = (self.generation, samples, playing)
                        if not self.voices:
                            self.state = "idle"
                    self.wake_decoder.set()
                if self.callback(pending[1], BLOCK, None, False) is False:
                    self.clock.retry(self.stop_event)
                    continue
                if pending[2] and pending[0] == self.generation:
                    with self.lock:
                        self.state = "playing"
                        self.played += len(pending[1])
                pending = None
                self.clock.advance(BLOCK)
        except Exception as exc:
            self.error = (
                str(exc) if isinstance(exc, PublicModuleError) else "soundboard_callback_failed"
            )
            self.failure_type = type(exc).__name__
            self.state = "error"
            self.stop_event.set()
            self.wake_decoder.set()
            if self.error_callback:
                self.error_callback(self.error)

    def report(self):
        with self.lock:
            return {
                "state": self.state,
                "current_entry": self.current,
                "error": self.error,
                "failure_type": self.failure_type,
                "played_frames": self.played,
                "queued_blocks": sum(v.pcm.qsize() for v in self.voices.values()),
                "active_voices": len(self.voices),
                "overlap": self.overlap,
                "fade_ms": self.fade_ms,
                "clock": self.clock.report() if self.clock else {},
            }

    def stop(self):
        self.close()

    def close(self):
        self.stop_event.set()
        self.wake_decoder.set()
        if self.listener:
            self.listener.close()
            self.listener = None
        for worker in (self.decoder, self.renderer):
            if worker:
                worker.join(timeout=2)
        with self.lock:
            self.voices.clear()
            self.state = "stopped"

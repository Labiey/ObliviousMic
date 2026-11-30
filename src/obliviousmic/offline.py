"""Opt-in WAV/FLAC sources, atomic file sinks and auditable offline processing."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import asdict
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from time import perf_counter

import soundfile as sf

from obliviousmic import __version__
from obliviousmic.graph.execution import compile_graph, create_runtime
from obliviousmic.reporting import export_report
from obliviousmic.sdk import AudioFormat, AudioPacket, ModuleRegistry
from obliviousmic.sdk.contracts import positive_int


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


class FileSource:
    def __init__(self, path: str | Path, block_frames=1024):
        positive_int(block_frames, "block_frames")
        self.path = Path(path)
        self.block_frames = block_frames
        info = sf.info(self.path)
        if info.format not in {"WAV", "WAVEX", "FLAC"}:
            raise ValueError("P2 FileSource supports WAV/FLAC only")
        self.format = AudioFormat(info.samplerate, info.channels)
        self.frames = info.frames
        self.container = info.format
        self.subtype = info.subtype

    def packets(self):
        with sf.SoundFile(self.path) as source:
            if AudioFormat(source.samplerate, source.channels) != self.format:
                raise ValueError("source format changed since inspection")
            position = 0
            sequence = 0
            while True:
                samples = source.read(self.block_frames, dtype="float32", always_2d=True)
                if not len(samples):
                    return
                yield AudioPacket(
                    samples,
                    self.format,
                    Fraction(position, self.format.sample_rate),
                    sequence=sequence,
                )
                position += len(samples)
                sequence += 1


class FileSink:
    """Stage media beside its destination and publish atomically without overwriting."""

    def __init__(self, path: str | Path, audio_format: AudioFormat):
        self.path = Path(path)
        suffix = self.path.suffix.lower()
        if suffix not in {".wav", ".flac"}:
            raise ValueError("P2 FileSink supports .wav/.flac only")
        if self.path.exists():
            raise FileExistsError(self.path)
        self.format = audio_format
        self.container = "WAV" if suffix == ".wav" else "FLAC"
        self.subtype = "FLOAT" if suffix == ".wav" else "PCM_24"
        handle, name = tempfile.mkstemp(prefix=".obmic-", suffix=".partial", dir=self.path.parent)
        os.close(handle)
        self.temporary = Path(name)
        self.frames = 0
        self._next = None
        self._closed = False
        try:
            self._file = sf.SoundFile(
                self.temporary,
                mode="w",
                samplerate=audio_format.sample_rate,
                channels=audio_format.channels,
                format=self.container,
                subtype=self.subtype,
            )
        except Exception:
            self.temporary.unlink(missing_ok=True)
            raise

    def write(self, packets):
        for packet in packets:
            if packet.format != self.format:
                raise ValueError("FileSink received an unnegotiated format")
            if self._next is not None and packet.media_start != self._next:
                raise ValueError("FileSink received a timeline gap")
            self._file.write(packet.samples)
            self.frames += packet.frames
            self._next = packet.media_end

    def finish(self):
        if not self._closed:
            self._file.flush()
            self._file.close()
            self._closed = True
        if self.frames == 0 and self.container == "FLAC":
            raise ValueError("the FLAC encoder cannot emit an empty stream; choose WAV")
        info = sf.info(self.temporary)
        if info.frames != self.frames or (
            info.samplerate != self.format.sample_rate or info.channels != self.format.channels
        ):
            raise ValueError("encoded output does not match the negotiated frame/format contract")
        # Windows _commit/fsync requires a descriptor opened for writing.
        with self.temporary.open("r+b") as handle:
            os.fsync(handle.fileno())

    def abort(self):
        if not self._closed:
            self._file.close()
            self._closed = True
        self.temporary.unlink(missing_ok=True)


def process_file(
    input_path: str | Path,
    output_path: str | Path,
    graph: dict,
    registry: ModuleRegistry,
    *,
    graph_runtime_v1: bool = False,
    block_frames: int = 1024,
    report_path: str | Path | None = None,
    on_progress=None,
    capabilities=None,
) -> dict:
    """Run the same compiled serial graph through FileSource/FileSink.

    Explicit caller-selected local files only. There is no HTTP file-path API.
    Existing media/reports are refused; exceptions remove staged output, never input.
    """
    if not graph_runtime_v1:
        raise ValueError("experimental P2 requires graph_runtime_v1=True")
    source_path = Path(input_path).resolve()
    destination = Path(output_path).resolve()
    report_destination = (
        Path(report_path).resolve() if report_path else Path(str(destination) + ".processing.json")
    )
    if len({source_path, destination, report_destination}) != 3:
        raise ValueError("input, output and report must have distinct paths")
    if destination.exists() or report_destination.exists():
        raise FileExistsError("output/report already exists; choose a new destination")
    if not destination.parent.is_dir() or not report_destination.parent.is_dir():
        raise ValueError("output/report parent directories must exist")
    started = perf_counter()
    source = FileSource(source_path, block_frames)
    frozen_hash = sha256(source_path)
    compiled = compile_graph(graph, registry, source.format)
    if block_frames > compiled.max_input_frames:
        raise ValueError("file block_frames exceeds the compiled source bound")
    runtime = create_runtime(compiled, mode="offline", capabilities=capabilities)
    sink = None
    report_temporary = None
    published_output = False
    published_report = False
    try:
        runtime.prepare()
        prepared_report = runtime.report()
        runtime.start()
        sink = FileSink(destination, compiled.output_format)
        consumed = 0
        for packet in source.packets():
            if on_progress:
                on_progress(consumed / max(1, source.frames), "processing")
            sink.write(runtime.process(packet))
            consumed += packet.frames
        if on_progress:
            on_progress(1.0, "draining")
        sink.write(runtime.flush())
        sink.finish()
        if sha256(source_path) != frozen_hash or runtime.input_frames != source.frames:
            raise ValueError("input file changed during the offline job")
        report = {
            "processing_manifest_version": 1,
            "framework_version": __version__,
            "created_at": datetime.now(UTC).isoformat(),
            "input": {
                "sha256": frozen_hash,
                "format": asdict(source.format),
                "frames": source.frames,
                "container": source.container,
                "subtype": source.subtype,
            },
            "output": {
                "sha256": sha256(sink.temporary),
                "format": asdict(sink.format),
                "frames": sink.frames,
                "container": sink.container,
                "subtype": sink.subtype,
            },
            "graph_snapshot": compiled.definition,
            "compiled_graph": prepared_report,
            "runtime": runtime.report(),
            "elapsed_seconds": perf_counter() - started,
            "dropped_frames": 0,
            "errors": [],
            "status": "completed",
        }
        report = export_report(report, registry)
        # Dispose successfully before publishing any result, including an empty stream.
        runtime.close()
        fd, name = tempfile.mkstemp(
            prefix=".obmic-report-", suffix=".partial", dir=report_destination.parent
        )
        report_temporary = Path(name)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(report, handle, ensure_ascii=False, indent=2, allow_nan=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        # Atomic create-only publication. Hard links prevent a racing overwrite on both
        # Windows and POSIX; temporaries are on the same filesystem as each destination.
        os.link(sink.temporary, destination)
        published_output = True
        os.link(report_temporary, report_destination)
        published_report = True
        sink.temporary.unlink()
        report_temporary.unlink()
        return report
    except Exception:
        if published_output:
            destination.unlink(missing_ok=True)
        if published_report:
            report_destination.unlink(missing_ok=True)
        raise
    finally:
        if sink is not None:
            sink.abort()
        if report_temporary is not None:
            report_temporary.unlink(missing_ok=True)
        if runtime.state != "disposed":
            # Preserve the primary failure while still attempting all cleanup.
            try:
                runtime.close()
            except Exception:
                pass

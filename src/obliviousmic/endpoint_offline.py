"""Named audio/text file jobs with bounded streaming and create-only publication."""

import json
import os
import tempfile
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter

from . import __version__
from .graph.execution import compile_graph, create_runtime
from .offline import FileSink, FileSource, sha256
from .reporting import export_report
from .sdk import AudioFormat, MetadataPacket, PortBundle, TextSegment


class DataFileSink:
    """Explicit private JSONL export; transcript values never enter job reports."""

    def __init__(self, path, kind):
        self.path, self.kind = Path(path), kind
        if self.path.exists():
            raise FileExistsError(self.path)
        if self.path.suffix.lower() != ".jsonl":
            raise ValueError("text/metadata output requires .jsonl")
        fd, name = tempfile.mkstemp(prefix=".obmic-", suffix=".partial", dir=self.path.parent)
        self.temporary = Path(name)
        self.file = os.fdopen(fd, "w", encoding="utf-8", newline="\n")
        self.packets = 0

    def write(self, packets):
        for packet in packets:
            if not isinstance(packet, MetadataPacket):
                raise ValueError("data sink requires metadata packets")
            if self.kind == "text":
                TextSegment.from_packet(packet)
            record = {
                "start": str(packet.observed_start),
                "end": str(packet.observed_end),
                "private": packet.private,
                "value": dict(packet.value),
            }
            self.file.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")
            self.packets += 1

    def finish(self):
        if not self.file.closed:
            self.file.flush()
            os.fsync(self.file.fileno())
            self.file.close()

    def abort(self):
        self.file.close()
        self.temporary.unlink(missing_ok=True)


def process_endpoint_files(
    graph,
    registry,
    *,
    audio_inputs=None,
    text_inputs=None,
    outputs,
    report_path,
    block_frames=1024,
    capabilities=None,
    on_progress=None,
):
    """Run a finite DAG from explicit local WAV/FLAC and timestamped text inputs.

    Every endpoint must be bound. Web callers resolve upload IDs before calling;
    no user-provided HTTP path is accepted. All sources end before a single graph
    EOS. Joining unequal timelines is an error, never implicit truncation.
    """
    started = perf_counter()
    if graph.get("execution") != "dag":
        raise ValueError("named offline processing requires a DAG graph")
    audio_inputs, text_inputs = audio_inputs or {}, text_inputs or {}
    if not all(isinstance(value, Mapping) for value in (audio_inputs, text_inputs, outputs)):
        raise ValueError("endpoint bindings must be mappings")
    if set(audio_inputs) & set(text_inputs):
        raise ValueError("an input endpoint cannot have multiple bindings")
    sources = {key: FileSource(path, block_frames) for key, path in audio_inputs.items()}
    segments = {}
    for key, values in text_inputs.items():
        if not isinstance(values, (list, tuple)) or len(values) > 4096:
            raise ValueError("text input requires at most 4096 timestamped segments")
        if any(not isinstance(segment, TextSegment) for segment in values):
            raise ValueError("text input requires TextSegment values")
        if sum(len(segment.text) for segment in values) > 1048576:
            raise ValueError("text job exceeds its character budget")
        if any(a.start > b.start for a, b in zip(values, values[1:], strict=False)):
            raise ValueError("text input timestamps must be ordered")
        segments[key] = tuple(values)
    compiled = compile_graph(
        graph, registry, {key: source.format for key, source in sources.items()}
    )
    expected_text = {key for key, item in compiled.sources.items() if item["port"] == "text"}
    if set(segments) != expected_text or set(sources) | set(segments) != set(compiled.sources):
        raise ValueError(
            "bind every audio/text source exactly; metadata sources need a custom host"
        )
    if set(outputs) != set(compiled.sinks):
        raise ValueError("bind every output endpoint exactly")
    if block_frames > compiled.max_input_frames:
        raise ValueError("file block exceeds compiled source bound")
    destinations = {key: Path(path).resolve() for key, path in outputs.items()}
    report_destination = Path(report_path).resolve()
    input_paths = {source.path.resolve() for source in sources.values()}
    target_paths = [*destinations.values(), report_destination]
    if len(set(target_paths)) != len(target_paths) or set(target_paths) & input_paths:
        raise ValueError("input, output and report paths must be distinct")
    for path in target_paths:
        if path.exists():
            raise FileExistsError("output/report already exists")
        if not path.parent.is_dir():
            raise ValueError("output/report directories must exist")
    for key, path in destinations.items():
        suffixes = {".wav", ".flac"} if compiled.sinks[key]["kind"] == "audio" else {".jsonl"}
        if path.suffix.lower() not in suffixes:
            raise ValueError("output container does not match endpoint type")
    hashes = {key: sha256(source.path) for key, source in sources.items()}
    runtime = create_runtime(compiled, mode="offline", capabilities=capabilities)
    sinks, published, iterators = {}, [], {}
    report_temporary = None

    def collect(result):
        for key, bundle in result.items():
            sinks[key].write(bundle.ports.get(compiled.sinks[key]["port"], ()))

    try:
        # Validate all destinations before preparing any externally billed module.
        for key, endpoint in compiled.sinks.items():
            sinks[key] = (
                FileSink(destinations[key], AudioFormat(**endpoint["format"]))
                if endpoint["kind"] == "audio"
                else DataFileSink(destinations[key], endpoint["port"])
            )
        runtime.prepare()
        prepared = runtime.report()
        runtime.start()
        iterators = {key: iter(source.packets()) for key, source in sources.items()}

        def text_packets(key, values):
            return (segment.to_packet(key) for segment in values)

        iterators.update({key: text_packets(key, values) for key, values in segments.items()})
        pending = {key: next(iterator, None) for key, iterator in iterators.items()}
        consumed = dict.fromkeys(sources, 0)
        consumed_text = dict.fromkeys(segments, 0)
        while any(packet is not None for packet in pending.values()):
            key = min(
                (key for key, packet in pending.items() if packet is not None),
                key=lambda key: (
                    pending[key].media_start if key in sources else pending[key].observed_start
                ),
            )
            if on_progress:
                total = sum(source.frames for source in sources.values()) + sum(
                    map(len, segments.values())
                )
                on_progress(
                    (sum(consumed.values()) + sum(consumed_text.values())) / max(1, total),
                    "processing",
                )
            packet = pending[key]
            port = compiled.sources[key]["port"]
            collect(runtime.process_endpoints({key: PortBundle({port: (packet,)})}))
            if key in sources:
                consumed[key] += packet.frames
            else:
                consumed_text[key] += 1
            pending[key] = next(iterators[key], None)
        if on_progress:
            on_progress(1.0, "draining")
        collect(runtime.flush_endpoints())
        for sink in sinks.values():
            sink.finish()
        if any(
            consumed[key] != source.frames or sha256(source.path) != hashes[key]
            for key, source in sources.items()
        ):
            raise ValueError("input file changed during the offline job")
        report = export_report(
            {
                "processing_manifest_version": 2,
                "framework_version": __version__,
                "created_at": datetime.now(UTC).isoformat(),
                "inputs": {
                    **{
                        key: {"kind": "audio", "sha256": hashes[key], "frames": source.frames}
                        for key, source in sources.items()
                    },
                    **{
                        key: {"kind": "text", "segments": len(values)}
                        for key, values in segments.items()
                    },
                },
                "outputs": {
                    key: {
                        "kind": compiled.sinks[key]["kind"],
                        "sha256": sha256(sink.temporary),
                        **(
                            {"frames": sink.frames, "format": compiled.sinks[key]["format"]}
                            if isinstance(sink, FileSink)
                            else {"packets": sink.packets}
                        ),
                    }
                    for key, sink in sinks.items()
                },
                "graph_snapshot": compiled.definition,
                "compiled_graph": prepared,
                "runtime": runtime.report(),
                "elapsed_seconds": perf_counter() - started,
                "status": "completed",
            },
            registry,
        )
        # Cleanup failure prevents result publication.
        runtime.close()
        fd, name = tempfile.mkstemp(
            prefix=".obmic-report-", suffix=".partial", dir=report_destination.parent
        )
        report_temporary = Path(name)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(report, handle, ensure_ascii=False, allow_nan=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        for key, sink in sinks.items():
            os.link(sink.temporary, destinations[key])
            published.append(destinations[key])
        os.link(report_temporary, report_destination)
        published.append(report_destination)
        return report
    except Exception:
        for path in published:
            path.unlink(missing_ok=True)
        raise
    finally:
        for iterator in iterators.values():
            close = getattr(iterator, "close", None)
            if close:
                close()
        for sink in sinks.values():
            sink.abort()
        if report_temporary:
            report_temporary.unlink(missing_ok=True)
        if runtime.state != "disposed":
            try:
                runtime.close()
            except Exception:
                pass  # Successful disposal is already required before publication.

"""Bounded wire envelopes. PCM resides in separate float32 buffers, never JSON."""

import json
import struct
from dataclasses import asdict
from fractions import Fraction

from obliviousmic.sdk import (
    AudioFormat,
    AudioPacket,
    ControlEvent,
    FlushResult,
    Latency,
    MetadataPacket,
    PortBundle,
    PrepareContext,
    StreamContext,
)

PROTOCOL = 1
MAX_JSON = 1024 * 1024
MAX_SAMPLES = 1048576


def dumps(value):
    data = json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode(
        "utf-8"
    )
    if len(data) > MAX_JSON:
        raise ValueError("IPC envelope exceeds byte limit")
    return data


def loads(data):
    if len(data) > MAX_JSON:
        raise ValueError("IPC envelope exceeds byte limit")

    def reject(value):
        raise ValueError("non-finite IPC value")

    return json.loads(data, parse_constant=reject)


def encode(value, buffer, *, offset=0):
    """Audio copies into a caller-owned bounded slot; all other data is scalar JSON."""
    cursor = [offset]

    def visit(item):
        if isinstance(item, Fraction):
            return {"$": "fraction", "n": item.numerator, "d": item.denominator}
        if isinstance(item, AudioFormat):
            return {"$": "format", **asdict(item)}
        if isinstance(item, AudioPacket):
            n = item.samples.size
            begin = cursor[0]
            if begin + n > buffer.size:
                raise ValueError("PCM exceeds shared slot capacity")
            buffer[begin : begin + n] = item.samples.reshape(-1)
            cursor[0] += n
            return {
                "$": "audio",
                "offset": begin,
                "frames": item.frames,
                "format": visit(item.format),
                "media_start": visit(item.media_start),
                "stream_id": item.stream_id,
                "epoch_id": item.epoch_id,
                "sequence": item.sequence,
                "flags": sorted(item.flags),
            }
        if isinstance(item, PortBundle):
            return {
                "$": "bundle",
                "ports": {k: [visit(p) for p in ps] for k, ps in item.ports.items()},
            }
        if isinstance(item, (MetadataPacket, ControlEvent, Latency, FlushResult, StreamContext)):
            # asdict cannot deepcopy the immutable MappingProxyType on metadata.
            return {
                "$": type(item).__name__,
                **{k: visit(getattr(item, k)) for k in item.__dataclass_fields__},
            }
        if isinstance(item, PrepareContext):
            return {
                "$": "PrepareContext",
                **{k: visit(getattr(item, k)) for k in item.__dataclass_fields__},
            }
        if hasattr(item, "items"):
            if any(type(k) is not str for k in item):
                raise ValueError("wire mapping keys must be strings")
            if "$" in item:
                return {"$": "map", "items": [[k, visit(v)] for k, v in item.items()]}
            return {k: visit(v) for k, v in item.items()}
        if isinstance(item, (tuple, list)):
            return [visit(v) for v in item]
        if item is None or type(item) in {str, int, float, bool}:
            return item
        raise ValueError("process/native capabilities must be serializable values")

    return visit(value)


def decode(value, buffer, *, copy_audio=True):
    def visit(item):
        if isinstance(item, list):
            return [visit(v) for v in item]
        if not isinstance(item, dict):
            return item
        tag = item.get("$")
        data = {k: visit(v) for k, v in item.items() if k != "$"}
        if tag is None:
            return data
        if tag == "fraction":
            return Fraction(data["n"], data["d"])
        if tag == "format":
            return AudioFormat(**data)
        if tag == "audio":
            begin, frames, fmt = data.pop("offset"), data.pop("frames"), data["format"]
            if type(begin) is not int or type(frames) is not int or min(begin, frames) < 0:
                raise ValueError("invalid PCM descriptor")
            end = begin + frames * fmt.channels
            if end > buffer.size:
                raise ValueError("PCM descriptor exceeds shared slot")
            samples = buffer[begin:end].reshape(frames, fmt.channels)
            if copy_audio:
                samples = samples.copy()
            data["flags"] = frozenset(data["flags"])
            return AudioPacket(samples, **data).readonly()
        if tag == "bundle":
            return PortBundle(data["ports"])
        if tag == "map":
            return dict(data["items"])
        constructors = {
            c.__name__: c
            for c in (
                MetadataPacket,
                ControlEvent,
                Latency,
                FlushResult,
                StreamContext,
                PrepareContext,
            )
        }
        if tag not in constructors:
            raise ValueError("unknown wire tag")
        return constructors[tag](**data)

    return visit(value)


def pcm_extent(value):
    if isinstance(value, list):
        return max((pcm_extent(v) for v in value), default=0)
    if isinstance(value, dict):
        if value.get("$") == "audio":
            return value["offset"] + value["frames"] * value["format"]["channels"]
        return max((pcm_extent(v) for v in value.values()), default=0)
    return 0


def read_frame(stream):
    def exact(size):
        result = bytearray()
        while len(result) < size:
            chunk = stream.read(size - len(result))
            if not chunk:
                raise EOFError("worker closed control channel")
            result.extend(chunk)
        return bytes(result)

    size = struct.unpack("!I", exact(4))[0]
    if not 0 < size <= MAX_JSON:
        raise ValueError("invalid IPC frame size")
    return loads(exact(size))


def write_frame(stream, value):
    data = dumps(value)
    stream.write(struct.pack("!I", len(data)) + data)
    stream.flush()

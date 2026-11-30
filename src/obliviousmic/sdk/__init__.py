"""Module API v1. Import implementations explicitly; manifests cannot execute code."""

from .contracts import (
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
from .errors import PublicModuleError
from .manifest import Manifest, ModuleRegistration, ModuleRegistry
from .requests import RequestStatus
from .text import TEXT_SCHEMA, TextSegment

__all__ = [
    "AudioFormat",
    "AudioPacket",
    "ControlEvent",
    "FlushResult",
    "Latency",
    "Manifest",
    "MetadataPacket",
    "ModuleRegistration",
    "ModuleRegistry",
    "PortBundle",
    "PublicModuleError",
    "PrepareContext",
    "RequestStatus",
    "StreamContext",
    "TEXT_SCHEMA",
    "TextSegment",
]

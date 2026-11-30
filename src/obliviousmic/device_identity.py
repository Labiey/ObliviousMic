"""Device identities independent of PortAudio's process-local enumeration indices."""

import hashlib
import json
import re
from collections import Counter

from .sdk import PublicModuleError
from .windows_device_identity import endpoint_ids

SELECTION_ERRORS = {"device_selection_required", "device_unavailable", "device_ambiguous"}
UNSELECTED = "unselected"


def valid_selection(value, *, allow_index=False):
    return (
        value is None
        or value == UNSELECTED
        or (allow_index and type(value) is int and value >= 0)
        or (isinstance(value, str) and re.fullmatch(r"audio:[a-f0-9]{64}", value) is not None)
    )


def validate_bindings(bindings, *, allow_index=False):
    if not isinstance(bindings, dict) or set(bindings) != {"inputs", "outputs"}:
        raise ValueError("device bindings require inputs and outputs")
    for side in bindings.values():
        if (
            not isinstance(side, dict)
            or len(side) > 256
            or any(
                not isinstance(key, str) or re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]*", key) is None
                for key in side
            )
        ):
            raise ValueError("invalid device bindings")
        if any(not valid_selection(value, allow_index=allow_index) for value in side.values()):
            raise PublicModuleError("device_selection_required")


def stable_id(device):
    identity = (
        ["wasapi-endpoint", device["endpoint_id"]]
        if device.get("endpoint_id")
        else [device[k] for k in ("host_api", "name", "input_channels", "output_channels")]
    )
    return (
        "audio:"
        + hashlib.sha256(
            json.dumps(identity, ensure_ascii=True, separators=(",", ":")).encode()
        ).hexdigest()
    )


def inventory(backend, *, stable=True):
    devices, apis = backend.query_devices(), backend.query_hostapis()
    rows = [
        {
            "id": i,
            "index": i,
            "name": d["name"],
            "input_channels": d["max_input_channels"],
            "output_channels": d["max_output_channels"],
            "default_sample_rate": d["default_samplerate"],
            "host_api": apis[d["hostapi"]]["name"],
        }
        for i, d in enumerate(devices)
    ]
    wasapi = [row["index"] for row in rows if row["host_api"] == "Windows WASAPI"]
    endpoints = endpoint_ids(backend, wasapi)
    for row in rows:
        if endpoints is not None and row["index"] in wasapi:
            row["endpoint_id"] = endpoints.get(row["index"])
            row["identity_available"] = bool(row["endpoint_id"])
    counts = Counter(stable_id(d) for d in rows)
    for row in rows:
        row["stable_id"] = stable_id(row)
        row["selectable"] = counts[row["stable_id"]] == 1 and row.get("identity_available", True)
        if stable:
            row["id"] = row["stable_id"]
    return rows


def resolve_device(backend, selection, direction, *, allow_index=False):
    if selection == UNSELECTED or not valid_selection(selection, allow_index=allow_index):
        raise PublicModuleError("device_selection_required")
    if selection is None:
        return None  # Explicit system-default selection, never an unavailable-device fallback.
    if type(selection) is int:
        return selection
    matches = [d for d in inventory(backend) if d["stable_id"] == selection]
    if not matches:
        raise PublicModuleError("device_unavailable")
    if len(matches) != 1:
        raise PublicModuleError("device_ambiguous")
    if not matches[0]["selectable"]:
        raise PublicModuleError("device_selection_required")
    if matches[0][direction + "_channels"] <= 0:
        raise PublicModuleError("device_unavailable")
    return matches[0]["index"]

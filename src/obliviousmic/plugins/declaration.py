"""Common declaration builder for explicit trusted built-ins, not an import loader."""

from obliviousmic.package_declaration import package_metadata


def audio(port="audio", rates=None, channels=None):
    return {
        "id": port,
        "kind": "audio",
        "sample_rates": rates or {"min": 8000, "max": 192000},
        "channels": channels or {"min": 1, "max": 8},
        "sample_format": "f32_interleaved",
    }


def data_port(port, kind="metadata", optional=False):
    return {"id": port, "kind": kind, "schema_version": 1, "optional": optional}


def manifest(module_id, inputs, outputs, **processing):
    return {
        **package_metadata("module"),
        "installation": {"direct": True},
        "module_id": module_id,
        "module_version": "1.0.0",
        "api": {"min": "1.0", "max_exclusive": "2.0"},
        "runtime": {"kind": "python", "entrypoint": module_id + ":Module"},
        "ports": {"inputs": inputs, "outputs": outputs},
        "processing": {
            "minimum_block_frames": 1,
            "preferred_block_frames": 160,
            "maximum_block_frames": 65536,
            "realtime_capable": True,
            "offline_capable": True,
            "stateful": True,
            "concurrent_process_calls": False,
            "max_tail_frames": 65536,
            "max_flush_calls": 4,
            "latency_mode": "reported_on_prepare",
            **processing,
        },
        "settings_schema": "settings.schema.json",
        "actions_schema": "actions.schema.json",
        "permissions": [],
        "resources": {"model_assets": []},
    }


def settings(properties):
    return {"type": "object", "additionalProperties": False, "properties": properties}


def parameter(kind, default, policy="reprepare", **constraints):
    return {"type": kind, "default": default, "apply_policy": policy, **constraints}

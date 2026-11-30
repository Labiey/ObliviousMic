"""Shared graph configuration validation, preferences and concurrency checks."""

import copy
import json

from .device_identity import valid_selection, validate_bindings
from .diagnostics import DEFAULT_LOG_RETENTION
from .sdk.manifest import schema, validate
from .storage import atomic_json, utc_now

LANGUAGES = [
    {"id": "zh-CN", "name": "简体中文"},
    {"id": "en", "name": "English"},
    {"id": "ja", "name": "日本語"},
]
DEFAULT_ROUTES = {
    "input_device": None,
    "output_device": None,
    "sample_rate": 16000,
    "output_sample_rate": 16000,
    "channels": 1,
    "output_channels": 1,
}
DEFAULT_GRAPH = {
    "graph_schema": 1,
    "graph_id": "main",
    "revision": 1,
    "execution": "dag",
    "failure_policy": "mute_for_private_route",
    "nodes": [
        {"id": "capture_1", "type": "core.capture"},
        {"id": "device_sink_1", "type": "core.device_sink"},
    ],
    "edges": [{"from": "capture_1.audio", "to": "device_sink_1.audio"}],
}


class ConfigurationConflict(ValueError):
    pass


class GraphConfiguration:
    """Common graph operations; storage is supplied by GraphStore."""

    def _records(self):
        return json.loads(self.index.read_text("utf-8"))

    def list(self):
        return [{"profile_id": r["profile_id"], "name": r["name"]} for r in self._records()]

    def active(self):
        if not self.pointer.exists():
            return None
        pid = json.loads(self.pointer.read_text("utf-8"))["profile_id"]
        self.get(pid)
        return pid

    def _validate(self, record, pid):
        if (
            set(record)
            != {
                "workspace_schema",
                "profile_id",
                "revision",
                "graph",
                "routes",
                "device_bindings",
                "updated_at",
            }
            or record["workspace_schema"] != 1
            or record["profile_id"] != pid
        ):
            raise ValueError("invalid workspace configuration")
        if type(record["revision"]) is not int or record["revision"] < 0:
            raise ValueError("invalid configuration revision")
        validate_bindings(record["device_bindings"])
        draft_schema = schema("graph-v1.json")
        # Storage accepts an unfinished canvas. The runtime compiler retains
        # the complete graph schema and connectivity checks before activation.
        for field in ("nodes", "edges"):
            draft_schema["properties"][field]["minItems"] = 0
        validate(record["graph"], draft_schema, "graph")
        routes = record["routes"]
        if not isinstance(routes, dict) or set(routes) != set(DEFAULT_ROUTES):
            raise ValueError("invalid configured routes")
        for key in ("sample_rate", "output_sample_rate"):
            if type(routes[key]) is not int or not 8000 <= routes[key] <= 192000:
                raise ValueError("invalid configured rate")
        for key in ("channels", "output_channels"):
            if type(routes[key]) is not int or not 1 <= routes[key] <= 8:
                raise ValueError("invalid configured channels")
        for key in ("input_device", "output_device"):
            if not valid_selection(routes[key]):
                raise ValueError("invalid configured device")

    def prepare(self, pid, change, *, expected_revision):
        if set(change) - {"graph", "routes", "device_bindings"}:
            raise ValueError("unknown configuration field")
        before = self.load(pid)
        if type(expected_revision) is not int or expected_revision != before["revision"]:
            raise ConfigurationConflict("configuration_revision_conflict")
        result = {
            **before,
            **copy.deepcopy(change),
            "revision": before["revision"] + 1,
            "updated_at": utc_now(),
        }
        self._validate(result, pid)
        return result

    def select(self, pid):
        self.load(pid)
        atomic_json(self.pointer, {"profile_id": pid})

    def preferences(self):
        return self.read_preferences(self.preferences_path)

    @classmethod
    def read_preferences(cls, path):
        result = {
            "language": "zh-CN",
            "undo_limit": 100,
            "show_all_devices": False,
            "search_page_size": 20,
            "log_retention": DEFAULT_LOG_RETENTION,
        }
        if path.exists():
            result = json.loads(path.read_text("utf-8"))
            if not isinstance(result, dict):
                raise ValueError("invalid software preferences")
            result.setdefault("log_retention", DEFAULT_LOG_RETENTION)
        cls._preferences(result)
        return result

    @staticmethod
    def _preferences(values):
        if set(values) != {
            "language",
            "undo_limit",
            "show_all_devices",
            "search_page_size",
            "log_retention",
        } or values["language"] not in {language["id"] for language in LANGUAGES}:
            raise ValueError("unsupported software preference/language")
        if type(values["undo_limit"]) is not int or not 1 <= values["undo_limit"] <= 500:
            raise ValueError("undo limit must be an integer from 1 to 500")
        if type(values["show_all_devices"]) is not bool:
            raise ValueError("show all devices must be a boolean")
        if type(values["search_page_size"]) is not int or values["search_page_size"] not in {
            10,
            20,
            50,
        }:
            raise ValueError("search page size must be 10, 20 or 50")
        if type(values["log_retention"]) is not int or values["log_retention"] < 1:
            raise ValueError("log retention must be a positive integer")

    def save_preferences(self, change):
        with self.lock:
            result = {**self.preferences(), **change}
            self._preferences(result)
            atomic_json(self.preferences_path, result)
            return result

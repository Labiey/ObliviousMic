"""Declarative, validated live control panels exposed by runtime modules.

Modules may optionally implement ``describe_live_controls() -> dict | None`` to
surface frequently adjusted hot parameters (mode switches, dynamic voice/model
choices, mute toggles, sliders) and read-only status badges in the host UI.

Security and lifecycle invariants:
- Pure declarative data only (no HTML, scripts, URLs, or arbitrary commands).
- Every control ``id`` must correspond to a declared ``apply_policy == "hot"``
  property in the module's ``settings_schema`` and must not be ``secret``.
- Strict bounds on counts, string lengths, and numeric finiteness prevent a
  faulty module from degrading the control plane.
"""

from __future__ import annotations

from collections.abc import Mapping
from math import isfinite
from typing import Any

SCHEMA_VERSION = 1
MAX_STATUS_ITEMS = 16
MAX_CONTROLS = 32
MAX_OPTIONS = 128
MAX_LOCALES = 16
MAX_ID_LEN = 64
MAX_TITLE_LEN = 120
MAX_TEXT_LEN = 240
MAX_UNIT_LEN = 16

VALID_STATES = frozenset({"ready", "starting", "idle", "warning", "error"})
VALID_KINDS = frozenset({"segmented", "select", "toggle", "range"})
VALID_TONES = frozenset({"default", "danger"})


def _localized_text(value: Any, *, max_len: int = MAX_TEXT_LEN) -> str | dict[str, str] | None:
    if isinstance(value, str):
        text = value.strip()
        return text[:max_len] if text else None
    if isinstance(value, Mapping):
        result: dict[str, str] = {}
        for key, item in value.items():
            if len(result) >= MAX_LOCALES:
                break
            if isinstance(key, str) and 1 <= len(key) <= 16 and isinstance(item, str):
                text = item.strip()
                if text:
                    result[key] = text[:max_len]
        return result or None
    return None


def _scalar_option_value(value: Any) -> str | int | float | bool | None:
    if type(value) is bool:
        return value
    if type(value) is int:
        return value
    if type(value) is float:
        return value if isfinite(value) else None
    if isinstance(value, str) and len(value) <= MAX_TEXT_LEN:
        return value
    return None


def _normalize_status(raw_status: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_status, (list, tuple)):
        return []
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in raw_status:
        if len(items) >= MAX_STATUS_ITEMS:
            break
        if not isinstance(entry, Mapping):
            continue
        item_id = entry.get("id")
        if not isinstance(item_id, str) or not (1 <= len(item_id) <= MAX_ID_LEN):
            continue
        if item_id in seen:
            continue
        state = entry.get("state", "idle")
        if state not in VALID_STATES:
            state = "idle"
        label = _localized_text(entry.get("label"), max_len=MAX_TITLE_LEN) or item_id
        normalized: dict[str, Any] = {
            "id": item_id,
            "label": label,
            "state": state,
        }
        text = _localized_text(entry.get("text"), max_len=MAX_TEXT_LEN)
        if text is not None:
            normalized["text"] = text
        seen.add(item_id)
        items.append(normalized)
    return items


def _normalize_options(raw_options: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_options, (list, tuple)):
        return []
    options: list[dict[str, Any]] = []
    seen: set[tuple[type, Any]] = set()
    for entry in raw_options:
        if len(options) >= MAX_OPTIONS:
            break
        if not isinstance(entry, Mapping):
            continue
        value = _scalar_option_value(entry.get("value"))
        if value is None:
            continue
        marker = (type(value), value)
        if marker in seen:
            continue
        label = _localized_text(entry.get("label"), max_len=MAX_TITLE_LEN) or str(value)
        item: dict[str, Any] = {"value": value, "label": label}
        if entry.get("disabled") is True:
            item["disabled"] = True
        seen.add(marker)
        options.append(item)
    return options


def _normalize_controls(
    raw_controls: Any,
    *,
    properties: Mapping[str, Any],
    settings: Mapping[str, Any],
) -> list[dict[str, Any]]:
    if not isinstance(raw_controls, (list, tuple)):
        return []
    controls: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in raw_controls:
        if len(controls) >= MAX_CONTROLS:
            break
        if not isinstance(entry, Mapping):
            continue
        control_id = entry.get("id")
        if not isinstance(control_id, str) or not (1 <= len(control_id) <= MAX_ID_LEN):
            continue
        if control_id in seen:
            continue
        prop = properties.get(control_id)
        if not isinstance(prop, Mapping):
            continue
        if prop.get("apply_policy") != "hot" or prop.get("secret") is True:
            continue
        kind = entry.get("kind")
        if kind not in VALID_KINDS:
            continue
        label = _localized_text(entry.get("label"), max_len=MAX_TITLE_LEN) or control_id
        tone = entry.get("tone", "default")
        if tone not in VALID_TONES:
            tone = "default"
        value = settings.get(control_id, entry.get("value", prop.get("default")))
        normalized: dict[str, Any] = {
            "id": control_id,
            "kind": kind,
            "label": label,
            "tone": tone,
            "disabled": bool(entry.get("disabled", False)),
            "value": value,
        }
        group = _localized_text(entry.get("group"), max_len=MAX_TITLE_LEN)
        if group is not None:
            normalized["group"] = group
        hint = _localized_text(entry.get("hint"), max_len=MAX_TEXT_LEN)
        if hint is not None:
            normalized["hint"] = hint

        if kind in {"segmented", "select"}:
            options = _normalize_options(entry.get("options"))
            if not options:
                continue
            normalized["options"] = options
        elif kind == "toggle":
            normalized["value"] = bool(value)
        elif kind == "range":
            minimum = entry.get("min", prop.get("minimum"))
            maximum = entry.get("max", prop.get("maximum"))
            if (
                type(minimum) not in (int, float)
                or type(maximum) not in (int, float)
                or not isfinite(minimum)
                or not isfinite(maximum)
                or maximum <= minimum
            ):
                continue
            step = entry.get("step", 1 if prop.get("type") == "integer" else 0.1)
            if type(step) not in (int, float) or not isfinite(step) or step <= 0:
                step = 1
            normalized["min"] = minimum
            normalized["max"] = maximum
            normalized["step"] = step
            unit = entry.get("unit")
            if isinstance(unit, str) and unit.strip():
                normalized["unit"] = unit.strip()[:MAX_UNIT_LEN]
            if type(value) in (int, float) and isfinite(value):
                normalized["value"] = value
            else:
                normalized["value"] = minimum

        seen.add(control_id)
        controls.append(normalized)
    return controls


def normalize_live_controls(
    raw: Any,
    *,
    node_id: str,
    registration: Any,
    settings: Mapping[str, Any],
    parameter_revision: int,
    pending: bool,
) -> dict[str, Any] | None:
    """Validate and normalize a module's declarative live controls descriptor."""
    if not isinstance(raw, Mapping):
        return None
    if raw.get("schema_version", SCHEMA_VERSION) != SCHEMA_VERSION:
        return None
    properties = registration.settings_schema.get("properties", {})
    status = _normalize_status(raw.get("status"))
    controls = _normalize_controls(raw.get("controls"), properties=properties, settings=settings)
    if not status and not controls:
        return None
    manifest = registration.manifest
    title = _localized_text(raw.get("title"), max_len=MAX_TITLE_LEN) or manifest.document.get(
        "name", manifest.module_id
    )
    panel: dict[str, Any] = {
        "node_id": node_id,
        "module_id": manifest.module_id,
        "module_version": manifest.document["module_version"],
        "parameter_revision": parameter_revision,
        "pending": bool(pending),
        "schema_version": SCHEMA_VERSION,
        "title": title,
        "status": status,
        "controls": controls,
    }
    subtitle = _localized_text(raw.get("subtitle"), max_len=MAX_TEXT_LEN)
    if subtitle is not None:
        panel["subtitle"] = subtitle
    return panel


def validate_live_control_change(
    panel: Mapping[str, Any],
    registration: Any,
    change: Any,
) -> dict[str, Any]:
    """Ensure a live control write only touches declared, enabled hot controls."""
    if not isinstance(change, Mapping) or not change or len(change) > MAX_CONTROLS:
        raise ValueError("live_controls_change_invalid")
    declared = {item["id"]: item for item in panel.get("controls", ())}
    properties = registration.settings_schema.get("properties", {})
    cleaned: dict[str, Any] = {}
    for key, value in change.items():
        if not isinstance(key, str) or key not in declared:
            raise ValueError("live_controls_unknown_control")
        control = declared[key]
        if control.get("disabled"):
            raise ValueError("live_controls_control_disabled")
        prop = properties.get(key)
        if (
            not isinstance(prop, Mapping)
            or prop.get("apply_policy") != "hot"
            or prop.get("secret") is True
        ):
            raise ValueError("live_controls_parameter_not_hot")
        if control["kind"] == "toggle":
            if type(value) is not bool:
                raise ValueError("live_controls_value_invalid")
        elif control["kind"] == "range":
            if type(value) not in (int, float) or not isfinite(value):
                raise ValueError("live_controls_value_invalid")
            if value < control["min"] or value > control["max"]:
                raise ValueError("live_controls_value_out_of_range")
            if prop.get("type") == "integer":
                value = int(round(value))
        elif control["kind"] in {"segmented", "select"}:
            allowed = [opt["value"] for opt in control.get("options", ()) if not opt.get("disabled")]
            if not any(type(opt) is type(value) and opt == value for opt in allowed):
                raise ValueError("live_controls_option_invalid")
        cleaned[key] = value
    return cleaned

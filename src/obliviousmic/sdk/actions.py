"""Control-plane action contracts; actions never run in the Graph/device callbacks."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class ModuleAction:
    name: str
    label: str
    settings_schema: Mapping[str, Any]
    permissions: tuple[str, ...]
    handler: Callable

    def describe(self):
        return {
            "id": self.name,
            "label": self.label,
            "settings_schema": dict(self.settings_schema),
            "permissions": list(self.permissions),
        }


@dataclass(frozen=True)
class ActionContext:
    module_id: str
    job: Any
    workdir: Path
    capabilities: Mapping[str, Callable]

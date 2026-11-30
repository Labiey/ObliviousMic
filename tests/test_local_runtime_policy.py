import importlib
import sys
from types import ModuleType

import pytest

from obliviousmic.resources import ResourcePool, configure_local_model_imports


def test_model_host_blocks_optional_conversion_telemetry_without_importing_openvino(monkeypatch):
    monkeypatch.delitem(sys.modules, "openvino_telemetry", raising=False)
    monkeypatch.setitem(sys.modules, "openvino", None)
    ResourcePool()
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("openvino_telemetry")
    # The application policy itself never imports the heavy inference backend.
    assert sys.modules["openvino"] is None


def test_embedding_caller_existing_telemetry_is_not_replaced_or_stopped(monkeypatch):
    existing = ModuleType("openvino_telemetry")
    monkeypatch.setitem(sys.modules, "openvino_telemetry", existing)
    configure_local_model_imports()
    assert importlib.import_module("openvino_telemetry") is existing

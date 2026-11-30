from types import SimpleNamespace
from unittest.mock import patch

import pytest

from obliviousmic.resources import default_memory_budget, reservation_bytes, session_key


def test_estimated_quantized_model_memory_and_identity(tmp_path):
    model = tmp_path / "model.bin"
    model.write_bytes(b"model")
    config = {
        "engine": "faster-whisper",
        "device": "cpu",
        "threads": 4,
        "compute_type": "int8",
        "memory_multiplier": 2,
    }
    assert reservation_bytes(model, config) == 10
    assert reservation_bytes(model, {}) == 20
    assert session_key(model, config) != session_key(model, {**config, "compute_type": "float32"})
    for invalid in (0, 17, True, 2.5):
        with pytest.raises(ValueError):
            reservation_bytes(model, {"memory_multiplier": invalid})


@pytest.mark.parametrize("ram,expected", [(32, 2), (4, 1), (1, 0.5)])
def test_auto_budget_is_bounded_by_machine_memory(ram, expected):
    with patch("psutil.virtual_memory", return_value=SimpleNamespace(total=int(ram * 1024**3))):
        assert default_memory_budget() == int(expected * 1024**3)

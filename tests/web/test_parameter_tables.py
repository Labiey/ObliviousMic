import numpy as np
import pytest

from obliviousmic.profiles import ProfileStore
from obliviousmic.web.service import WebService


def test_catalog_creates_normal_editable_defaults_and_new_tables_start_from_schema(tmp_path):
    service = WebService(tmp_path)
    try:
        catalog = service.catalog()
        assert all(item["default_preset_id"] for item in catalog)
        mid = "org.obliviousmic.loudness"
        first = service.presets.ensure_default(mid)
        assert first["name"] == "默认参数" and first["settings"]["max_gain_db"] == 12
        service.parameter_links.update(
            mid, first["preset_id"], {"name": "通话", "settings": {"max_gain_db": 3}}, 1
        )
        with pytest.raises(ValueError, match="preset_last_table"):
            service.presets.delete(mid, first["preset_id"], 2)
        second = service.presets.new_table(mid, "游戏")
        assert second["settings"]["max_gain_db"] == 12
        service.presets.delete(mid, first["preset_id"], 2)
        assert service.presets.ensure_default(mid)["preset_id"] == second["preset_id"]
        assert service.presets._path(mid, second["preset_id"]).is_relative_to(
            tmp_path / "modules" / mid / "presets"
        )
    finally:
        service.close()


def test_merge_accepts_only_the_current_version_and_automatic_mix_settings(tmp_path):
    service = WebService(tmp_path)
    module_id = "core.merge"
    try:
        with pytest.raises(ValueError, match="not registered"):
            service.presets.new_table(module_id, "旧图混音", version="1.0.0")
        previous = service.presets.create(
            module_id, "同步录音", {"gain": 0.4, "normalize": False}, version="1.1.0"
        )
        preset_id = previous["preset_id"]
        item = next(m for m in service.catalog() if m["manifest"]["module_id"] == module_id)
        assert item["default_preset_id"] == preset_id
        assert "mix_mode" not in item["settings_schema"]["properties"]
        assert service.presets.get(module_id, preset_id)["settings"] == previous["settings"]
        with pytest.raises(ValueError, match="preset_settings_incompatible"):
            service.presets.update(
                module_id, preset_id, {"settings": {"mix_mode": "aligned"}}, 1, "1.1.0"
            )
    finally:
        service.close()


def test_private_resources_live_in_version_independent_module_folder_and_survive_group_deletion(
    tmp_path,
):
    store = ProfileStore(tmp_path)
    pid = store.create("reference")["profile_id"]
    source = tmp_path / "fixture.npy"
    np.save(source, np.array([0.6, 0.8], np.float32))
    manifest = store.add_artifact(
        pid, "example.voice", "embedding", source, {}, "fixture", module_version="1.0.0"
    )
    model = store.artifact_path(manifest)
    assert model.is_relative_to(tmp_path / "modules/example.voice/resources/private")
    assert "1.0.0" not in str(model)
    np.testing.assert_array_equal(
        store.artifact(pid, "embedding", "example.voice"), np.array([0.6, 0.8], np.float32)
    )
    store.delete(pid)
    assert model.exists()

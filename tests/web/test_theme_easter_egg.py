import pytest

from obliviousmic.storage import atomic_json
from obliviousmic.web.themes import ThemeManager


def visible(manager):
    return {theme["id"] for theme in manager.list()["themes"]}


def test_first_install_hides_masquerade_until_unlocked_and_retains_it_after_restart(tmp_path):
    manager = ThemeManager(tmp_path)
    assert "obmic-masquerade" in {r["id"] for r in manager.records()}
    assert visible(manager) == {"obmic-day", "obmic-night"}
    assert "obmic-masquerade" not in visible(ThemeManager(tmp_path))
    result = manager.unlock_masquerade()
    assert result["selected"] == {"id": "obmic-masquerade", "version": "1.1.11"}
    assert "obmic-masquerade" in visible(manager)
    assert manager.unlock_masquerade() == result  # Repeated discovery is harmless.
    manager.select("obmic-day", "1.2.0")
    restored = ThemeManager(tmp_path)
    assert restored.selected()["id"] == "obmic-day"
    assert "obmic-masquerade" in visible(restored)


def test_existing_masquerade_selection_is_preserved_without_unlock_metadata(tmp_path):
    manager = ThemeManager(tmp_path)
    atomic_json(manager.pointer, {"id": "obmic-masquerade", "version": "1.1.11"})
    assert not manager.unlocks.exists()
    restored = ThemeManager(tmp_path)
    assert restored.selected()["id"] == "obmic-masquerade"
    assert "obmic-masquerade" in visible(restored)
    restored.select("obmic-night", "1.2.0")
    assert "obmic-masquerade" in visible(ThemeManager(tmp_path))


def test_damaged_hidden_theme_does_not_replace_current_selection_or_unlock(tmp_path):
    manager = ThemeManager(tmp_path)
    manager.path("obmic-masquerade", "1.1.11", "served.css").write_text("tampered", "utf-8")
    before = manager.selected()
    with pytest.raises(ValueError, match="integrity"):
        manager.unlock_masquerade()
    assert manager.selected() == before
    assert "obmic-masquerade" not in visible(manager)


def test_discovery_keeps_existing_theme_settings(tmp_path):
    manager = ThemeManager(tmp_path)
    manager.save_settings("obmic-masquerade", "1.1.11", {"font_size": 16}, 0)
    manager.unlock_masquerade()
    assert manager.configuration("obmic-masquerade", "1.1.11")["values"]["font_size"] == 16

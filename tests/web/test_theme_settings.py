import io
import json
import zipfile

import pytest

from obliviousmic.package_declaration import package_metadata
from obliviousmic.web.service import WebService
from obliviousmic.web.themes import ThemeManager
from tests.web.test_api import client, login
from tests.web.test_themes import package


def configurable(version="1.0.0", *, bad=None):
    manifest = {
        **package_metadata("theme"),
        "theme_api": 1,
        "id": "studio",
        "version": version,
        "name": "Studio",
        "author": "Tester",
        "license": "Apache-2.0",
        "mode": "light",
        "style": "style.css",
        "settings": "settings.json",
        "preview": "assets/preview.png",
        "display_names": {"en": "Studio", "zh-CN": "工作室"},
    }
    fields = [
        {
            "id": "logo_width",
            "label": {"en": "Logo width", "zh-CN": "标志宽度"},
            "type": "number",
            "variable": "--om-logo-width",
            "default": 40,
            "minimum": 20,
            "maximum": 100,
            "unit": "px",
        },
        {
            "id": "show_decoration",
            "label": "Decoration",
            "type": "toggle",
            "variable": "--om-decoration-opacity",
            "default": True,
        },
        {
            "id": "footer",
            "label": "Footer",
            "type": "text",
            "variable": "--om-footer",
            "default": "Studio",
        },
    ]
    if bad:
        fields[0].update(bad)
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr("obliviousmic.theme.json", json.dumps(manifest))
        z.writestr(
            "settings.json",
            json.dumps({"groups": [{"id": "studio", "label": "Studio", "fields": fields}]}),
        )
        z.writestr(
            "style.css",
            ":root{--om-background:#ffffff;} "
            '[data-ui="sidebar"]{border-radius:var(--om-logo-width);}',
        )
        z.writestr("LICENSE", "Apache-2.0")
        z.writestr("assets/preview.png", b"test passive image")
    data.seek(0)
    return data


def test_custom_controls_preview_persistence_version_sharing_and_reset(tmp_path):
    manager = ThemeManager(tmp_path)
    manager.install(configurable())
    config = manager.configuration("studio", "1.0.0")
    assert config["values"]["accent"] is None
    assert config["values"]["logo_width"] == 40
    before = manager.stylesheet("studio", "1.0.0")
    preview = manager.preview_css("studio", "1.0.0", {"accent": "#ff0088", "logo_width": 80})
    assert "--om-accent:#ff0088;" in preview and "--om-logo-width:80px;" in preview
    assert manager.stylesheet("studio", "1.0.0") == before
    saved = manager.save_settings(
        "studio",
        "1.0.0",
        {
            "accent": "#ff0088",
            "logo_width": 80,
            "background_image": "assets/preview.png",
            "show_decoration": False,
            "footer": 'Words ";} body{display:none}',
        },
        0,
    )
    assert saved["revision"] == 1
    with pytest.raises(ValueError, match="theme_settings_conflict"):
        manager.save_settings("studio", "1.0.0", {}, 0)
    restored = ThemeManager(tmp_path)
    assert restored.configuration("studio", "1.0.0")["values"]["logo_width"] == 80
    css = restored.stylesheet("studio", "1.0.0")
    assert "/api/v1/themes/studio/1.0.0/assets/preview.png" in css
    assert "--om-decoration-opacity:0;" in css
    assert r"Words \";} body{display:none}" in css
    assert restored.configuration("obmic-day", "1.2.0")["values"]["accent"] is None
    restored.install(configurable("1.1.0"))
    assert restored.configuration("studio", "1.1.0")["values"]["logo_width"] == 80
    reset = restored.save_settings("studio", "1.1.0", {}, 1)
    assert reset["values"]["logo_width"] == 40 and reset["values"]["accent"] is None


@pytest.mark.parametrize(
    "values",
    [
        {"accent": "red; } body {display:none}"},
        {"sidebar_width": 900},
        {"sidebar_width": 10**400},
        {"sidebar_width": True},
        {"font_size": float("nan")},
        {"background_image": "../secret.png"},
        {"font_family": "url(https://example.com)"},
        {"unexpected": "secret"},
        {"show_decoration": "true"},
        {"footer": "\n"},
    ],
)
def test_invalid_values_cannot_change_saved_or_served_theme(tmp_path, values):
    manager = ThemeManager(tmp_path)
    manager.install(configurable())
    before = manager.stylesheet("studio", "1.0.0")
    with pytest.raises(ValueError, match="theme_setting_invalid"):
        manager.save_settings("studio", "1.0.0", values, 0)
    assert manager.configuration("studio", "1.0.0")["revision"] == 0
    assert manager.stylesheet("studio", "1.0.0") == before


@pytest.mark.parametrize(
    "bad",
    [
        {"variable": "--outside-theme"},
        {"id": "accent"},
        {"default": 150},
        {"minimum": 150, "maximum": 20},
        {"type": "select", "options": [{"label": "Bad", "value": "url(https://bad)"}]},
    ],
)
def test_invalid_declarations_are_rejected_before_install(tmp_path, bad):
    manager = ThemeManager(tmp_path)
    before = manager.records()
    with pytest.raises(ValueError):
        manager.install(configurable(bad=bad))
    assert manager.records() == before


def test_settings_api_serves_saved_customization_at_first_paint_and_protects_mutations(tmp_path):
    service = WebService(tmp_path)
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text(
        '<html lang="en"><head></head><body></body></html>', encoding="utf-8"
    )
    with client(service, static_directory=static) as c:
        path = "/api/v1/themes/studio/1.0.0"
        assert c.put(path + "/settings", json={}).status_code == 401
        login(c)
        assert (
            c.post(
                "/api/v1/themes", files={"file": ("studio.zip", configurable().getvalue())}
            ).status_code
            == 200
        )
        config = c.get(path + "/settings").json()
        assert len(config["groups"]) == 4 and config["images"] == ["assets/preview.png"]
        response = c.put(
            path + "/settings", json={"values": {"accent": "#ff0088"}, "expected_revision": 0}
        )
        assert response.status_code == 200 and response.json()["revision"] == 1
        assert "#ff0088" in c.get(path + "/served.css").text
        c.put("/api/v1/themes/selected", json={"id": "studio", "version": "1.0.0"})
        assert "#ff0088" in c.get("/appearance.css").text
        assert 'data-settings-revision="1"' in c.get("/").text
        current = c.get("/api/v1/themes").json()["themes"][-1]
        assert current["preview"] == "assets/preview.png" and current["settings_revision"] == 1
        assert c.post(path + "/preview", json={"values": {"accent": "#00ffff"}}).status_code == 200
        assert "#00ffff" not in c.get(path + "/served.css").text
        c.delete("/api/session")
        assert c.get(path + "/settings").status_code == 401
        assert "#ff0088" in c.get("/appearance.css").text
        assert c.get(path + "/settings.json").status_code == 401


def test_existing_css_only_packages_gain_common_controls_without_reinstallation(tmp_path):
    manager = ThemeManager(tmp_path)
    manager.install(package())
    config = manager.configuration("test-theme", "1.0.0")
    assert len(config["groups"]) == 3
    manager.save_settings("test-theme", "1.0.0", {"font_size": 17}, 0)
    assert "--om-font-size:17px;" in manager.stylesheet("test-theme", "1.0.0")

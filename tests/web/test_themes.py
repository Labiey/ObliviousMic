import io
import json
import zipfile
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from obliviousmic.package_declaration import package_metadata
from obliviousmic.storage import atomic_json
from obliviousmic.web.api import create_app
from obliviousmic.web.service import WebService
from obliviousmic.web.themes import ThemeManager
from tests.web.test_api import client, login


def package(
    css=":root { --om-background: #fff; }", *, theme_id="test-theme", version="1.0.0", **extra
):
    data = io.BytesIO()
    manifest = {
        **package_metadata("theme"),
        "theme_api": 1,
        "id": theme_id,
        "version": version,
        "name": "Test theme",
        "author": "Tester",
        "license": "Apache-2.0",
        "style": "style.css",
        "mode": "light",
    }
    with zipfile.ZipFile(data, "w") as z:
        for name, content in {
            "obliviousmic.theme.json": json.dumps(manifest),
            "style.css": css,
            "LICENSE": "Apache-2.0 test fixture",
            **extra,
        }.items():
            z.writestr(name, content)
    data.seek(0)
    return data


@pytest.mark.parametrize(
    "theme_id,version,mode",
    [
        ("obmic-day", "1.2.0", "light"),
        ("obmic-masquerade", "1.1.11", "dark"),
        ("obmic-night", "1.2.0", "dark"),
    ],
)
def test_first_html_loads_selected_theme_before_paint_without_api_or_login(
    tmp_path, theme_id, version, mode
):
    service = WebService(tmp_path / "data")
    service.themes.select(theme_id, version)
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text(
        '<html lang="en"><head><link rel="stylesheet" href="base.css"></head>'
        '<body><div id="root"></div></body></html>',
        "utf-8",
    )
    with TestClient(
        create_app(service, token="test", static_directory=static), base_url="http://127.0.0.1"
    ) as c:
        assert c.get("/api/v1/themes").status_code == 401
        for url in ("/", "/index.html"):
            page = c.get(url)
            assert page.status_code == 200
            assert f'data-theme="{theme_id}"' in page.text
            assert f'data-theme-mode="{mode}"' in page.text
            assert page.text.index("base.css") < page.text.index('id="obmic-theme"')
            assert page.text.index('id="obmic-theme"') < page.text.index("</head>")
        css = c.get("/appearance.css")
        assert css.status_code == 200 and css.headers["cache-control"] == "no-store"
        assert css.text == service.themes.stylesheet(theme_id, version)


def test_install_select_restart_remove_integrity_and_css_assets(tmp_path):
    manager = ThemeManager(tmp_path)
    assert {r["id"] for r in manager.list()["themes"]} == {
        "obmic-night",
        "obmic-day",
    }
    assert manager.selected() == {"id": "obmic-night", "version": "1.2.0"}
    manager.select("obmic-masquerade", "1.1.11")
    stylesheet = manager.path("obmic-masquerade", "1.1.11", "served.css").read_text("utf-8")
    assert "spring-score.svg" in stylesheet and 'header[data-ui="header"]::after' in stylesheet
    assert "spring-score-gold.png" not in stylesheet
    assert "--om-brand-tile: #752643" in stylesheet
    assert "--om-brand-letter: #f5d89d" in stylesheet
    theme_files = manager._record("obmic-masquerade", "1.1.11")["hashes"]
    assert {name for name in theme_files if name.startswith("assets/")} == {
        "assets/preview.jpg",
        "assets/spring-score.svg",
    }
    assert ThemeManager(tmp_path).selected()["id"] == "obmic-masquerade"
    manager.select("obmic-night", "1.2.0")
    manager.install(
        package(
            'body { background: url("assets/picture.png"); }',
            **{"assets/picture.png": b"fake image bytes"},
        )
    )
    assert "/api/v1/themes/test-theme/1.0.0/assets/picture.png" in manager.path(
        "test-theme", "1.0.0", "served.css"
    ).read_text("utf-8")
    manager.select("test-theme", "1.0.0")
    restored = ThemeManager(tmp_path)
    assert restored.selected()["id"] == "test-theme"
    with pytest.raises(ValueError, match="another"):
        restored.uninstall("test-theme", "1.0.0")
    restored.select("obmic-day", "1.2.0")
    restored.uninstall("test-theme", "1.0.0")
    assert len(restored.records()) == 3
    with pytest.raises(ValueError, match="packaged"):
        restored.uninstall("obmic-day", "1.2.0")
    restored.install(package())
    restored.select("test-theme", "1.0.0")
    restored.path("test-theme", "1.0.0", "served.css").write_text("tampered", "utf-8")
    assert ThemeManager(tmp_path).selected()["id"] == "obmic-night"


@pytest.mark.parametrize(
    "old_id,old_version", [("obmic-night", "1.1.0"), ("obmic-ink-violet", "1.0.2")]
)
def test_former_dark_themes_upgrade_to_night_and_keep_supported_settings(
    tmp_path, old_id, old_version
):
    manager = ThemeManager(tmp_path)
    appearance = {"font_size": 16}
    assets = {}
    if old_id == "obmic-night":
        assets["assets/preview.jpg"] = b"former preview"
        appearance["background_image"] = "assets/preview.jpg"
    manager.install(
        package("body { color: red; }", theme_id=old_id, version=old_version, **assets),
        builtin=True,
    )
    manager.install(package())
    manager.save_settings(old_id, old_version, appearance, 0)
    atomic_json(manager.pointer, {"id": old_id, "version": old_version})

    night = {"id": "obmic-night", "version": "1.2.0"}
    restored = ThemeManager(tmp_path)
    assert restored.selected() == night
    assert json.loads(restored.pointer.read_text("utf-8")) == night
    assert {(t["id"], t["version"]) for t in restored.list()["themes"]} == {
        ("obmic-day", "1.2.0"),
        ("obmic-night", "1.2.0"),
        ("test-theme", "1.0.0"),
    }
    assert restored.select(old_id, old_version)["selected"] == night
    assert "color: red" in restored.path(old_id, old_version, "served.css").read_text("utf-8")
    assert "#101018" in restored.stylesheet(night["id"], night["version"])
    settings = restored.configuration(night["id"], night["version"])
    assert settings["revision"] == 1
    assert settings["values"]["font_size"] == 16
    assert settings["values"]["background_image"] is None
    restored.save_settings(night["id"], night["version"], {"font_size": 17}, 1)
    assert (
        ThemeManager(tmp_path).configuration(night["id"], night["version"])["values"]["font_size"]
        == 17
    )


@pytest.mark.parametrize(
    "old_version",
    [
        "1.0.0",
        "1.1.0",
        "1.1.1",
        "1.1.2",
        "1.1.3",
        "1.1.4",
        "1.1.5",
        "1.1.6",
        "1.1.7",
        "1.1.8",
        "1.1.9",
        "1.1.10",
    ],
)
def test_selected_packaged_theme_upgrades_without_changing_other_selections(tmp_path, old_version):
    manager = ThemeManager(tmp_path)
    # Recreate the on-disk state of an installation from the previous release.
    import shutil

    shutil.rmtree(manager.root / "obmic-masquerade" / "1.1.11")
    atomic_json(manager.index, [r for r in manager.records() if r["id"] != "obmic-masquerade"])
    old = io.BytesIO()
    manifest = {
        **package_metadata("theme"),
        "theme_api": 1,
        "id": "obmic-masquerade",
        "version": old_version,
        "name": "Masquerade",
        "author": "ObliviousMic contributors",
        "license": "Apache-2.0",
        "style": "style.css",
        "mode": "dark",
    }
    with zipfile.ZipFile(old, "w") as z:
        z.writestr("obliviousmic.theme.json", json.dumps(manifest))
        z.writestr("style.css", "body { color: red; }")
        z.writestr("LICENSE", "Apache-2.0")
    old.seek(0)
    manager.install(old, builtin=True)
    manager.select("obmic-masquerade", old_version)
    restored = ThemeManager(tmp_path)
    assert restored.selected() == {"id": "obmic-masquerade", "version": "1.1.11"}
    assert [r["version"] for r in restored.list()["themes"] if r["id"] == "obmic-masquerade"] == [
        "1.1.11"
    ]
    assert "color: red" in restored.path("obmic-masquerade", old_version, "served.css").read_text(
        "utf-8"
    )
    restored.select("obmic-day", "1.2.0")
    assert ThemeManager(tmp_path).selected() == {"id": "obmic-day", "version": "1.2.0"}


@pytest.mark.parametrize(
    "css,extra",
    [
        ('@import "https://evil.invalid/x.css";', {}),
        (r'@\69mport "x.css";', {}),
        ('@media screen { @import "x.css"; }', {}),
        ("body { background: url(https://evil.invalid/x); }", {}),
        ('body { background: url("../secret"); }', {}),
        ('body { background: image-set("https://evil.invalid/x" 1x); }', {}),
        ('body { background: url("assets/missing.png"); }', {}),
        ("body {}", {"script.js": "alert(1)"}),
        ("body {}", {"assets/code.svg": "<svg/>"}),
        ("body {}", {"../escaped.txt": "no"}),
    ],
)
def test_rejected_themes_do_not_change_installation(tmp_path, css, extra):
    manager = ThemeManager(tmp_path)
    before = manager.records()
    with pytest.raises(ValueError):
        manager.install(package(css, **extra))
    assert manager.records() == before
    assert not (tmp_path / "escaped.txt").exists()


def test_install_and_uninstall_disk_failure_roll_back(tmp_path):
    manager = ThemeManager(tmp_path)
    with patch("obliviousmic.web.themes.atomic_json", side_effect=OSError("disk")):
        with pytest.raises(OSError):
            manager.install(package())
    assert not (manager.root / "test-theme" / "1.0.0").exists()
    manager.install(package())
    with patch("obliviousmic.web.themes.atomic_json", side_effect=OSError("disk")):
        with pytest.raises(OSError):
            manager.uninstall("test-theme", "1.0.0")
    assert manager.path("test-theme", "1.0.0", "served.css").exists()


def test_authenticated_theme_api_and_japanese_preferences(tmp_path):
    service = WebService(tmp_path)
    with client(service) as c:
        assert c.get("/api/v1/themes").status_code == 401
        assert c.post("/api/v1/themes/unlock-masquerade").status_code == 401
        login(c)
        themes = c.get("/api/v1/themes").json()["themes"]
        assert len(themes) == 2
        unlocked = c.post("/api/v1/themes/unlock-masquerade")
        assert unlocked.status_code == 200
        assert unlocked.json()["selected"]["id"] == "obmic-masquerade"
        themes = unlocked.json()["themes"]
        assert {theme["id"] for theme in themes} == {
            "obmic-day",
            "obmic-night",
            "obmic-masquerade",
        }
        for theme in themes:
            preview = c.get(f"/api/v1/themes/{theme['id']}/{theme['version']}/{theme['preview']}")
            assert preview.status_code == 200
            assert 0 < len(preview.content) < 128 * 1024
            if theme["id"] == "obmic-night":
                assert theme["preview"] == "assets/preview.svg"
                assert preview.headers["content-type"] == "image/svg+xml"
                assert "sandbox" in preview.headers["content-security-policy"]
                assert preview.content.startswith(b"<svg")
            else:
                assert theme["preview"] == "assets/preview.jpg"
                assert preview.headers["content-type"] == "image/jpeg"
                assert preview.content.startswith(b"\xff\xd8\xff")
        assert c.put("/api/v1/preferences", json={"language": "ja"}).status_code == 200
        assert (
            c.post(
                "/api/v1/themes", files={"file": ("theme.zip", package().getvalue())}
            ).status_code
            == 200
        )
        assert (
            c.put(
                "/api/v1/themes/selected", json={"id": "test-theme", "version": "1.0.0"}
            ).status_code
            == 200
        )
        css = c.get("/api/v1/themes/test-theme/1.0.0/served.css")
        assert css.status_code == 200 and "text/css" in css.headers["content-type"]
        assert c.get("/api/v1/themes/test-theme/1.0.0/obliviousmic.theme.json").status_code == 404
        assert c.delete("/api/v1/themes/test-theme/1.0.0").status_code == 400
        c.put("/api/v1/themes/selected", json={"id": "obmic-night", "version": "1.2.0"})
        assert c.delete("/api/v1/themes/test-theme/1.0.0").status_code == 200
    restored = WebService(tmp_path)
    assert restored.workspaces.preferences()["language"] == "ja"
    restored.close()


def test_failed_theme_restore_keeps_recovery_package(tmp_path):
    manager = ThemeManager(tmp_path)
    manager.install(package())
    before = manager.records()
    import os

    rename = os.rename
    calls = 0

    def fail_restore(source, target):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("cannot restore yet")
        return rename(source, target)

    with (
        patch("obliviousmic.web.themes.atomic_json", side_effect=OSError("index")),
        patch("obliviousmic.web.themes.os.rename", side_effect=fail_restore),
    ):
        with pytest.raises(OSError, match="restore"):
            manager.uninstall("test-theme", "1.0.0")
    assert next(manager.root.glob(".removed-*/package/style.css")).is_file()
    assert manager.records() == before


def test_theme_publish_retries_transient_sharing_without_changing_index_early(
    tmp_path, monkeypatch
):
    import os

    manager = ThemeManager(tmp_path)
    before = manager.records()
    rename, calls = os.rename, []

    def temporarily_held(stage, destination):
        calls.append(1)
        if len(calls) < 3:
            assert stage.exists() and not destination.exists()
            assert manager.records() == before
            raise PermissionError("temporary Windows sharing conflict")
        return rename(stage, destination)

    monkeypatch.setattr("obliviousmic.web.themes.os.rename", temporarily_held)
    monkeypatch.setattr("obliviousmic.web.themes.sleep", lambda _: None)
    manager.install(package())
    assert len(calls) == 3 and len(manager.records()) == len(before) + 1
    assert manager.path("test-theme", "1.0.0", "served.css").is_file()


def test_theme_persistent_permission_denial_is_bounded_and_leaves_installation_unchanged(
    tmp_path, monkeypatch
):
    manager = ThemeManager(tmp_path)
    before = manager.records()
    calls = []

    def denied(*_):
        calls.append(1)
        raise PermissionError("persistent denial")

    monkeypatch.setattr("obliviousmic.web.themes.os.rename", denied)
    monkeypatch.setattr("obliviousmic.web.themes.sleep", lambda _: None)
    with pytest.raises(PermissionError, match="persistent denial"):
        manager.install(package())
    assert len(calls) == 40 and manager.records() == before
    assert not (manager.root / "test-theme" / "1.0.0").exists()
    assert not list(manager.root.glob(".theme-*"))

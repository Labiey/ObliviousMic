import io
import zipfile

import pytest

from obliviousmic.catalog import OfficialCatalog
from obliviousmic.plugin_manager import PluginManager
from obliviousmic.sdk import ModuleRegistry
from obliviousmic.web.themes import ThemeManager
from tests.web.test_api import bundle
from tests.web.test_themes import package


def rewrite(path, *, legacy=False, dual=False):
    with zipfile.ZipFile(path) as source:
        entries = {name: source.read(name) for name in source.namelist()}
    if legacy:
        entries["manifest.json"] = entries.pop("obliviousmic.module.json")
    if dual:
        entries["obliviousmic.theme.json"] = b"{}"
    with zipfile.ZipFile(path, "w") as destination:
        for name, data in entries.items():
            destination.writestr(name, data)


@pytest.mark.parametrize("invalid", ["legacy", "dual", "wrong_type"])
def test_module_and_theme_installers_reject_ambiguous_or_wrong_entries_before_code_load(
    tmp_path, monkeypatch, invalid
):
    manager = PluginManager(tmp_path, ModuleRegistry())
    themes = ThemeManager(tmp_path)
    before = themes.records()
    path = bundle(tmp_path / "test.zip")
    module_bytes = path.read_bytes()
    if invalid == "wrong_type":
        path.write_bytes(package().getvalue())
    else:
        rewrite(path, **{invalid: True})

    def never_import(*_):
        pytest.fail("invalid package imported code")

    monkeypatch.setattr(manager, "_load", never_import)
    with pytest.raises(ValueError):
        manager.install(path, trusted=True)
    with pytest.raises(ValueError):
        OfficialCatalog._identity(path)
    with pytest.raises(ValueError):
        themes.install(io.BytesIO(module_bytes if invalid == "wrong_type" else path.read_bytes()))
    assert manager.discover() == []
    assert themes.records() == before
    assert not list(manager.folder.glob(".install-*"))
    assert not list(themes.root.glob(".theme-*"))

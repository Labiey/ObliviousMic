import hashlib
import io
import json
import platform
import zipfile
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from obliviousmic import catalog as catalog_module
from obliviousmic.catalog import CATALOG_URL, OfficialCatalog
from tests.helpers import declaration


def environment(tmp_path, *, corrupt=False, wrong_source=False, full_binding=False):
    document = {**declaration("org.obliviousmic.campplus"), "module_version": "1.1.0"}
    if full_binding:
        document["repository"] = "https://github.com/Labiey/ObliviousMic-Modules"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "obliviousmic.module.json",
            json.dumps(document),
        )
    data = buffer.getvalue()
    item = {
        "module_id": "org.obliviousmic.campplus",
        "version": "1.1.0",
        "sha256": hashlib.sha256(data).hexdigest(),
        "bytes": len(data),
        "minimum_framework_version": "0.2.0",
        "download_url": "https://github.com/Labiey/ObliviousMic-Modules/releases/download/campplus-v1.1.0/campplus-1.1.0.obmic.zip",
    }
    if wrong_source:
        item["download_url"] = "https://github.com/other/modules/releases/download/x/x.zip"
    catalog = {"catalog_version": 1, "repository": "Labiey/ObliviousMic-Modules", "modules": [item]}
    if full_binding:
        catalog["repository_id"] = 1418766723
        item["declaration"] = {
            **document,
            "distribution": {
                "repository_id": 1418766723,
                "release_id": 1,
                "asset_id": 2,
                "release": "campplus-v1.1.0",
                "url": item["download_url"],
                "sha256": item["sha256"],
                "bytes": item["bytes"],
            },
        }
        item["declaration_path"] = "catalog/declarations/campplus/obliviousmic.module.json"
        item["source_commit"] = "a" * 40
    calls = []

    def install(path, *, job, **kwargs):
        def publish():
            calls.append(kwargs)
            return {"installed": True}

        return job.commit(publish)

    plugins = SimpleNamespace(
        discover=lambda: [], install=install, require_dependencies=lambda _: None
    )
    setup = SimpleNamespace(prepare=lambda *_: calls.append("prepared"))
    setup.installation = lambda *_: nullcontext(lambda: setup.prepare())

    def open_url(request, **kwargs):
        content = (
            json.dumps(catalog).encode()
            if request.full_url == CATALOG_URL
            else b"x" * len(data)
            if corrupt
            else data
        )
        response = io.BytesIO(content)
        response.geturl = lambda: request.full_url
        return response

    host = OfficialCatalog(tmp_path, plugins, setup, opener=open_url)
    job = SimpleNamespace(
        checkpoint=lambda: None, progress=lambda *_: None, commit=lambda operation: operation()
    )
    return host, job, item, calls


def test_catalog_installs_only_a_verified_official_identity_then_prepares_models(tmp_path):
    host, job, item, calls = environment(tmp_path)
    assert host.install(item["module_id"], job, item["sha256"]) == {"installed": True}
    assert calls == [{"trusted": True, "official": True}, "prepared"]
    assert not list((tmp_path / "state/module-downloads").iterdir())


def test_catalog_rejects_wrong_source_hash_and_changed_selection_before_loading_code(tmp_path):
    host, job, item, calls = environment(tmp_path, corrupt=True)
    with pytest.raises(ValueError, match="hash"):
        host.install(item["module_id"], job, item["sha256"])
    assert not calls
    with pytest.raises(ValueError, match="changed"):
        host.install(item["module_id"], job, "0" * 64)
    assert not calls
    other, job, item, calls = environment(tmp_path, wrong_source=True)
    with pytest.raises(ValueError, match="repository"):
        other.read()
    assert not calls


def test_full_external_runtime_declaration_is_checked_before_official_code_import(tmp_path):
    host, job, item, calls = environment(tmp_path, full_binding=True)
    item["declaration"]["runtime"] = {
        **item["declaration"]["runtime"],
        "entrypoint": "other:Module",
    }
    with pytest.raises(ValueError, match="declaration"):
        host.install(item["module_id"], job, item["sha256"])
    assert not calls


def test_licensed_weight_size_and_offline_verified_local_package(tmp_path, monkeypatch):
    host, job, item, calls = environment(tmp_path)
    package = tmp_path / "official.obmic.zip"
    package.write_bytes(host.opener(SimpleNamespace(full_url=item["download_url"])).read())
    data = {"catalog_version": 1, "repository": "Labiey/ObliviousMic-Modules", "modules": [item]}
    snapshot = tmp_path / "official-catalog.json"
    snapshot.write_text(json.dumps(data), "utf-8")
    monkeypatch.setattr(catalog_module, "__file__", str(tmp_path / "catalog.py"))

    def offline(*_a, **_k):
        raise OSError("offline")

    host.opener = offline
    assert host.read()["modules"][0]["compatible"]
    assert host.install_local(package, job, trusted=True) == {"installed": True}
    assert calls == [{"trusted": True, "official": True}, "prepared"]
    calls.clear()
    package.write_bytes(package.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="differs"):
        host.install_local(package, job, trusted=True)
    assert not calls
    item["bytes"] = 512 * 1024 * 1024
    snapshot.write_text(json.dumps(data), "utf-8")
    assert host.read()["modules"][0]["bytes"] == item["bytes"]
    item["bytes"] = 1024 * 1024 * 1024 + 1
    snapshot.write_text(json.dumps(data), "utf-8")
    with pytest.raises(ValueError, match="size"):
        host.read()


def test_legacy_official_installer_remains_trusted_offline(tmp_path, monkeypatch):
    host, job, item, _ = environment(tmp_path, full_binding=True)
    installer = tmp_path / "previous.obmic.zip"
    installer.write_bytes(host.opener(SimpleNamespace(full_url=item["download_url"])).read())
    current = {
        "catalog_version": 1,
        "repository": "Labiey/ObliviousMic-Modules",
        "repository_id": 1418766723,
        "modules": [],
    }
    (tmp_path / "official-catalog.json").write_text(json.dumps(current), "utf-8")
    (tmp_path / "official-catalog-legacy.json").write_text(
        json.dumps({**current, "modules": [item]}), "utf-8"
    )
    monkeypatch.setattr(catalog_module, "__file__", str(tmp_path / "catalog.py"))
    host.opener = lambda *_args, **_kwargs: pytest.fail("legacy import must work offline")

    assert host.install_local(installer, job, trusted=True) == {"installed": True}


@pytest.mark.parametrize("name", ["asr", "asr_api", "tts", "subtitles", "translate", "denoise"])
def test_new_official_module_names_still_use_verified_repository_metadata(tmp_path, name):
    host, _, item, _ = environment(tmp_path)
    item["module_id"] = "org.obliviousmic." + name
    assert host.read()["modules"][0]["module_id"] == item["module_id"]
    item["module_id"] = "org.obliviousmic.unapproved"
    with pytest.raises(ValueError, match="namespace"):
        host.read()


def test_packaged_recommendations_include_eight_modules_and_audited_model_payloads(tmp_path):
    def offline(*_args, **_kwargs):
        raise OSError("offline")

    catalog = OfficialCatalog(tmp_path, None, None, opener=offline).read()
    items = {item["name"]: item for item in catalog["modules"]}
    assert set(items) == {
        "campplus",
        "bsrnn",
        "asr",
        "asr_api",
        "tts",
        "subtitles",
        "translate",
        "denoise",
    }
    assert all(item["compatible"] for name, item in items.items() if name != "subtitles")
    assert items["subtitles"]["compatible"] is (platform.system().lower() == "windows")
    assert items["asr"]["bytes"] > 256 * 1024 * 1024
    assert [resource["id"] for resource in items["bsrnn"]["bundled_resources"]] == ["speaker"]
    assert len(items["asr"]["bundled_resources"]) == 4
    assert {r["id"] for r in items["denoise"]["bundled_resources"]} == {
        "light_weights",
        "enhanced_weights",
    }
    assert all(r["license"] == "Apache-2.0" for r in items["denoise"]["bundled_resources"])
    assert all(
        not items[name]["bundled_resources"]
        for name in ("asr_api", "tts", "subtitles", "translate")
    )


def test_withdrawn_broadcast_is_not_reintroduced_by_an_older_remote_catalog(tmp_path):
    host, _, item, calls = environment(tmp_path, full_binding=True)
    item["module_id"] = item["declaration"]["module_id"] = "org.obliviousmic.broadcast"
    assert host.read()["modules"] == []
    assert not calls

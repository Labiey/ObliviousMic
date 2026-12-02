import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from shutil import copyfile
from threading import Event

import pytest

from obliviousmic.profiles import AssetStore


@pytest.mark.parametrize(
    "kind,content",
    [
        ("binary", b"opaque-model-data"),
        ("json", b'{"vocabulary":1}'),
        ("text", "你好 world 日本語".encode()),
    ],
)
def test_explicit_non_onnx_assets_keep_verified_managed_paths(kind, content, tmp_path):
    source = tmp_path / "source"
    source.write_bytes(content)
    digest = hashlib.sha256(content).hexdigest()
    store = AssetStore(tmp_path / "data")
    result = store.import_public(
        source,
        expected_sha256=digest,
        module_id="example.asr",
        source_model_id="test",
        license="MIT",
        source_url="https://example.com/model",
        asset_format=kind,
    )
    assert result["asset_format"] == kind and not result["private"]
    assert store.resolve(digest).read_bytes() == content
    assert source.read_bytes() == content
    metadata = store.metadata_path(digest)
    value = json.loads(metadata.read_text())
    value["storage_file"] = "../outside"
    metadata.write_text(json.dumps(value))
    with pytest.raises(ValueError, match="storage file"):
        store.resolve(digest)


@pytest.mark.parametrize(
    "kind,content", [("json", b"not JSON"), ("text", b"bad\x00data"), ("pickle", b"data")]
)
def test_invalid_resource_data_cannot_publish(kind, content, tmp_path):
    source = tmp_path / "source"
    source.write_bytes(content)
    store = AssetStore(tmp_path / "data")
    with pytest.raises(ValueError):
        store.import_public(
            source,
            expected_sha256=hashlib.sha256(content).hexdigest(),
            module_id="example.asr",
            source_model_id="test",
            license="MIT",
            source_url="https://example.com/model",
            asset_format=kind,
        )
    assert not store.directory.exists()


def test_concurrent_imports_of_the_same_public_asset_use_separate_staging(tmp_path, monkeypatch):
    content = b"identical synthetic data"
    digest = hashlib.sha256(content).hexdigest()
    first, second = tmp_path / "first", tmp_path / "second"
    first.write_bytes(content)
    second.write_bytes(content)
    entered, release = Event(), Event()

    def paused_copy(source, destination):
        copyfile(source, destination)
        if source == first:
            entered.set()
            assert release.wait(6)

    def import_asset(path):
        return AssetStore(tmp_path / "data").import_public(
            path,
            expected_sha256=digest,
            module_id="example.asr",
            source_model_id="test",
            license="MIT",
            source_url="https://example.com/model",
            asset_format="binary",
        )

    monkeypatch.setattr("obliviousmic.profiles.shutil.copyfile", paused_copy)
    with ThreadPoolExecutor(2) as jobs:
        pending = jobs.submit(import_asset, first)
        try:
            assert entered.wait(3)
            assert jobs.submit(import_asset, second).result(timeout=3)["sha256"] == digest
        finally:
            release.set()
        assert pending.result(timeout=3)["sha256"] == digest
    stored = AssetStore(tmp_path / "data").resolve(digest)
    assert stored.read_bytes() == content
    assert not list(stored.parent.glob("*.partial"))

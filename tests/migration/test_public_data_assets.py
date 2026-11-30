import hashlib
import json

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

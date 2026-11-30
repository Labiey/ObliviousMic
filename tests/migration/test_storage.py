import json
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from obliviousmic.profiles import ProfileStore
from obliviousmic.resources import LockedSession, ResourceKey, ResourcePool
from obliviousmic.storage import StateStore, atomic_json, digest_file
from tests.graph.test_runtime import plan


def test_atomic_main_replace_failure_retains_previous_healthy_snapshot(tmp_path):
    store = StateStore(tmp_path)
    first = plan()
    store.save_stable(first)
    old = store.load_stable()
    from dataclasses import replace

    second = replace(first, revision=2, graph_hash="2" * 64)
    real = atomic_json

    def fail_pointer(path, payload):
        if Path(path).name == "main.json":
            raise OSError("disk unavailable")
        real(path, payload)

    with (
        patch("obliviousmic.storage.atomic_json", side_effect=fail_pointer),
        pytest.raises(OSError),
    ):
        store.save_stable(second)
    assert store.load_stable() == old
    assert store.next_graph_revision(first.graph_id) == 2
    location = store.main_path
    payload = json.loads(location.read_text())
    payload["graph"]["graph_id"] = "tampered"
    atomic_json(location, payload)
    with pytest.raises(ValueError, match="hash"):
        store.load_stable()


def test_snapshot_revision_allocation_is_read_only_and_scoped_to_the_graph(tmp_path):
    store = StateStore(tmp_path)
    assert store.next_graph_revision("main") == 1
    assert not store.state.exists()
    directory = store.state / "graphs/main"
    directory.mkdir(parents=True)
    for name in ["1.json", "9.json", "02.json", "notes.json", "100.partial"]:
        (directory / name).write_text("unreadable old snapshot", encoding="utf-8")
    before = {p.name: p.read_bytes() for p in directory.iterdir()}
    assert store.next_graph_revision("main", after=0) == 1
    assert store.next_graph_revision("main", after=20) == 21
    assert store.next_graph_revision("other", after=2) == 3
    assert {p.name: p.read_bytes() for p in directory.iterdir()} == before
    with pytest.raises(ValueError):
        store.next_graph_revision("../outside")
    with pytest.raises(ValueError):
        store.next_graph_revision("main", after=True)


def test_repeated_apply_and_live_updates_keep_one_main_without_revision_directories(tmp_path):
    from dataclasses import replace

    store = StateStore(tmp_path)
    original = plan()
    for revision in range(1, 11):
        document = original.definition
        document["revision"] = revision
        current = replace(
            original,
            revision=revision,
            graph_hash=str(revision) * 64,
            definition_json=json.dumps(document),
        )
        store.save_stable(current)
        assert store.save_parameters(
            current.graph_id, revision, "module", {"parameter_revision": 1}
        )
    assert [p.name for p in store.state.iterdir()] == ["main.json"]
    main = store.main_path.read_bytes()
    assert not store.save_parameters(current.graph_id, 9, "module", {"parameter_revision": 99})
    assert store.main_path.read_bytes() == main
    assert store.parameters(current.graph_id, 10, "module") == {"parameter_revision": 1}
    assert store.parameters(current.graph_id, 9, "module") is None


def test_reference_cache_budget_release_and_infer_output_ownership():
    pool = ResourcePool(100)
    key = ResourceKey("1" * 64, "onnxruntime", "CPU", "{}")
    calls = []
    first = pool.acquire(key, 80, lambda: calls.append(1) or object())
    second = pool.acquire(key, 80, lambda: None)
    assert first.value is second.value and calls == [1]
    assert pool.report()["resources"][0]["references"] == 2
    other = ResourceKey("2" * 64, "onnxruntime", "CPU", "{}")
    assert not pool.can_fit({other: 80})
    with pytest.raises(MemoryError):
        pool.acquire(other, 80, object)
    first.release()
    first.release()
    second.release()
    lease = pool.acquire(other, 80, object)
    assert pool.used_bytes == 80
    lease.release()
    pool.clear_unused()
    assert pool.used_bytes == 0

    class MutableSession:
        def __init__(self):
            self.buffer = np.zeros(2, np.float32)

        def run(self, *_):
            self.buffer += 1
            return [self.buffer]

    session = LockedSession(MutableSession())
    a = session.run(None, {})
    session.run(None, {})
    np.testing.assert_array_equal(a[0], 1)


@pytest.mark.parametrize("symbolic", [False, True])
def test_native_private_baked_core_storage_preserves_source(tmp_path, symbolic):
    import onnx
    from onnx import TensorProto, helper, numpy_helper

    source = tmp_path / "input"
    source.mkdir()
    store = ProfileStore(tmp_path / "new")
    record = store.create("Synthetic")
    inputs = [
        helper.make_tensor_value_info(name, TensorProto.FLOAT, [257, None])
        for name in ("mix_real", "mix_imag")
    ]
    outputs = [
        helper.make_tensor_value_info(name, TensorProto.FLOAT, [257, None])
        for name in ("est_real", "est_imag")
    ]
    nodes = [
        helper.make_node("Identity", [a], [b])
        for a, b in [("mix_real", "est_real"), ("mix_imag", "est_imag")]
    ]
    for index in range(12):
        inputs.append(helper.make_tensor_value_info(f"s{index}", TensorProto.FLOAT, [1, 32, 256]))
        outputs.append(
            helper.make_tensor_value_info(
                f"s{index}_out", TensorProto.FLOAT, [1, "LSTM_output" if symbolic else 32, 256]
            )
        )
        nodes.append(helper.make_node("Identity", [f"s{index}"], [f"s{index}_out"]))
    core = helper.make_model(
        helper.make_graph(
            nodes,
            "synthetic",
            inputs,
            outputs,
            [numpy_helper.from_array(np.zeros((1, 257, 376), np.float32), "enroll_mag")],
        )
    )
    path = source / "core.onnx"
    onnx.save(core, path)
    manifest = {
        "core_path": "core.onnx",
        "core_sha256": digest_file(path),
        "sample_rate": 16000,
        "hop_samples": 128,
        "block_samples": 640,
        "model_version": "synthetic",
        "engine_hint": "onnxruntime",
        "exported_with": "fixture",
    }
    atomic_json(source / "manifest.json", manifest)
    hashes = {p.name: digest_file(p) for p in source.iterdir()}
    store.add_artifact(
        record["profile_id"],
        "org.obliviousmic.bsrnn",
        "baked_core",
        path,
        {"sample_rate": 16000},
        "synthetic",
    )
    copied = store.artifact(record["profile_id"], "baked_core")
    assert digest_file(copied) == manifest["core_sha256"]
    assert hashes == {p.name: digest_file(p) for p in source.iterdir()}

    malformed = store.create("Invalid layout")["profile_id"]
    core.graph.input[0].type.tensor_type.shape.CopyFrom(
        helper.make_tensor_type_proto(TensorProto.FLOAT, [1, 257, None]).tensor_type.shape
    )
    onnx.save(core, path)
    with pytest.raises(ValueError, match="spectrum"):
        store.add_artifact(malformed, "org.obliviousmic.bsrnn", "baked_core", path, {}, "synthetic")
    assert store.get(malformed)["modules"] == {}


def test_native_embedding_roundtrip_validates_integrity_and_ownership(tmp_path):
    store = ProfileStore(tmp_path / "data")
    pid = store.create("A")["profile_id"]
    source = tmp_path / "embedding.npy"
    np.save(source, np.full(192, 1 / np.sqrt(192), dtype=np.float32))
    before = digest_file(source)
    manifest = store.add_artifact(
        pid,
        "org.obliviousmic.campplus",
        "embedding",
        source,
        {"dimension": 192},
        "synthetic",
        module_version="1.1.2",
    )
    assert manifest["module_version"] == "1.1.2"
    np.testing.assert_array_equal(store.artifact(pid, "embedding"), np.load(source))
    assert digest_file(source) == before
    destination = store.artifact_path(manifest)
    destination.write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="hash"):
        store.artifact(pid, "embedding")
    source.unlink()


@pytest.mark.parametrize(
    "vector",
    [np.zeros(192, np.float32), np.ones(192, np.float64), np.full(192, np.nan, np.float32)],
)
def test_native_embedding_rejects_invalid_vector_without_publishing(tmp_path, vector):
    store = ProfileStore(tmp_path / "data")
    pid = store.create("A")["profile_id"]
    source = tmp_path / "bad.npy"
    np.save(source, vector)
    with pytest.raises(ValueError):
        store.add_artifact(pid, "org.obliviousmic.campplus", "embedding", source, {}, "synthetic")
    assert store.get(pid)["modules"] == {}
    assert source.exists()

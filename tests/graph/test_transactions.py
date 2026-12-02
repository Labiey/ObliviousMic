from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from obliviousmic.__main__ import builtin_registry
from obliviousmic.sdk import AudioFormat, AudioPacket, ModuleRegistration, ModuleRegistry
from obliviousmic.transactions import SafeGraph, TransactionManager, adapters
from tests.helpers import Identity, declaration, registration


def graph(revision=1, kind="org.obliviousmic.loudness", config=None):
    return {
        "graph_schema": 1,
        "graph_id": "main",
        "revision": revision,
        "nodes": [
            {"id": "source", "type": "core.source"},
            {"id": "module", "type": kind, "settings": config or {}},
            {"id": "sink", "type": "core.sink"},
        ],
        "edges": [
            {"from": "source.audio", "to": "module.audio"},
            {"from": "module.audio", "to": "sink.audio"},
        ],
    }


def packet(index=0):
    return AudioPacket(
        np.full((160, 1), 0.1, np.float32), AudioFormat(16000), Fraction(index * 160, 16000)
    )


def test_ready_prepare_keeps_old_graph_then_commits_at_block_boundary(tmp_path):
    manager = TransactionManager(builtin_registry(), root=tmp_path)
    first = manager.stage(graph(), expected_revision=0)
    assert first.state == "READY" and isinstance(manager.active, SafeGraph)
    manager.request_commit(first.id)
    assert manager.revision == 0
    out = manager.process(packet())
    np.testing.assert_array_equal(out[0].samples, 0)
    assert manager.revision == 1 and first.state == "VERIFYING"
    manager.persistence.result(timeout=2)
    manager.process(packet(1))
    assert first.state == "COMMITTED"
    assert manager.store.load_stable()["graph"]["revision"] == 1
    bad = graph(2)
    bad["edges"][0]["to"] = "module.wrong"
    rejected = manager.stage(bad, expected_revision=1)
    assert rejected.state == "REJECTED" and manager.revision == 1
    manager.close()


def test_failed_candidate_rolls_back_with_old_state_and_private_mute(tmp_path):
    r = ModuleRegistry()
    old = declaration("test.old")
    bad = declaration("test.bad")

    class Bad(Identity):
        def process(self, bundle):
            if any(np.any(p.samples) for p in bundle.ports["audio"]):
                raise ValueError("failure")
            return super().process(bundle)

    r.register(registration(old))
    r.register(registration(bad, lambda: Bad(bad)))
    manager = TransactionManager(r, root=tmp_path)
    a = manager.stage(graph(kind="test.old"), expected_revision=0)
    manager.request_commit(a.id, idle=True)
    manager.process(packet())
    b = manager.stage(graph(2, "test.bad"), expected_revision=1)
    assert b.state == "READY"  # synthetic control-plane probe passed
    manager.request_commit(b.id)
    out = manager.process(packet(1))
    assert b.state == "ROLLED_BACK" and manager.revision == 1
    np.testing.assert_array_equal(out[0].samples, 0)
    resumed = manager.process(packet(2))
    np.testing.assert_array_equal(resumed[0].samples, np.float32(0.1))
    manager.close()


def test_persistence_failure_rolls_back_and_lkg_stays_old(tmp_path):
    manager = TransactionManager(builtin_registry(), root=tmp_path)
    a = manager.stage(graph(), expected_revision=0)
    manager.request_commit(a.id, idle=True)
    b = manager.stage(graph(2), expected_revision=1)
    with patch.object(manager.store, "save_stable", side_effect=OSError("disk failure")):
        manager.request_commit(b.id, idle=True)
    assert b.state == "ROLLED_BACK" and manager.revision == 1
    assert manager.store.load_stable()["graph"]["revision"] == 1
    manager.close()


def test_hot_parameter_boundaries_persist_and_restore_revision(tmp_path):
    manager = TransactionManager(builtin_registry(), root=tmp_path)
    a = manager.stage(graph(), expected_revision=0)
    manager.request_commit(a.id, idle=True)
    manager.update_parameters("module", {"target_lufs": -24}, expected_revision=0)
    assert adapters(manager.active)["module"].parameter_revision == 0
    manager.process(packet())
    manager.control.submit(lambda: None).result(timeout=2)
    record = manager.store.parameters("main", 1, "module")
    assert record["parameter_revision"] == 1 and record["effective_from"] == [0, 1]
    with pytest.raises(ValueError):
        manager.update_parameters("module", {"target_lufs": -25}, expected_revision=0)
    manager.close()
    restored = TransactionManager(builtin_registry(), root=tmp_path)
    restored.restore()
    assert adapters(restored.active)["module"].settings["target_lufs"] == -24
    assert adapters(restored.active)["module"].parameter_revision == 1
    restored.process(packet())
    assert not isinstance(restored.active, SafeGraph)
    restored.close()


@pytest.mark.parametrize("execution", [None, "dag"])
def test_workbench_control_annotations_keep_applied_snapshot_compatible(tmp_path, execution):
    registry = builtin_registry()
    module = registry.get("org.obliviousmic.loudness")
    schema = module.settings_schema
    del schema["properties"]["target_lufs"]["workbench_control"]
    legacy = ModuleRegistry()
    legacy.register(ModuleRegistration(module.manifest, schema, module.factory))
    before = TransactionManager(legacy, root=tmp_path)
    current = TransactionManager(registry, root=tmp_path)
    try:
        document = graph()
        if execution:
            document["execution"] = execution
        tx = before.stage(document, expected_revision=0)
        before.request_commit(tx.id, idle=True)
        assert tx.state == "COMMITTED"
        assert current.restore().graph_hash == tx.compiled.graph_hash
        assert (
            adapters(current.active)["module"].hot_settings_schema()["target_lufs"][
                "workbench_control"
            ]
            == "knob"
        )
    finally:
        before.close()
        current.close()


def test_cancel_draft_and_revision_conflicts(tmp_path):
    manager = TransactionManager(builtin_registry(), root=tmp_path)
    tx = manager.stage(graph(), expected_revision=0)
    with pytest.raises(ValueError):
        manager.stage(graph(), expected_revision=0)
    manager.cancel(tx.id)
    assert tx.state == "CANCELLED"
    with pytest.raises(ValueError):
        manager.request_commit(tx.id)
    tx = manager.stage(graph(), expected_revision=0)
    manager.request_commit(tx.id, idle=True)
    with pytest.raises(ValueError):
        manager.stage(graph(2), expected_revision=0)
    manager.close()


def test_explicit_cold_swap_frees_old_reservation_while_warm_rejects(tmp_path):
    from obliviousmic.plugins.declaration import parameter, settings
    from obliviousmic.sdk import Manifest, ModuleRegistration

    config = settings(
        {
            "model_path": parameter("string", ""),
            "engine": parameter("string", "onnxruntime"),
            "device": parameter("string", "CPU"),
            "threads": parameter("integer", 1),
            "gain": parameter("number", 1, "hot"),
        }
    )
    d = declaration("test.resource")
    d["permissions"] = ["resource.acquire"]

    class Session:
        def run(self, *_):
            return []

    class Resource(Identity):
        def prepare(self, context, config):
            super().prepare(context, config)
            self.lease = context.capabilities["resource.acquire"](
                Path(config["model_path"]), config, Session
            )

        def dispose(self):
            if hasattr(self, "lease"):
                self.lease.release()

    r = ModuleRegistry()
    r.register(ModuleRegistration(Manifest(d), config, lambda: Resource(d)))
    a, b = tmp_path / "a.onnx", tmp_path / "b.onnx"
    a.write_bytes(b"a" * 80)
    b.write_bytes(b"b" * 80)
    manager = TransactionManager(r, root=tmp_path / "data", resource_budget=400)
    first = manager.stage(
        graph(kind="test.resource", config={"model_path": str(a)}), expected_revision=0
    )
    manager.request_commit(first.id, idle=True)
    rejected = manager.stage(graph(2, "test.resource", {"model_path": str(b)}), expected_revision=1)
    assert rejected.error == "no_memory_for_warm_swap"
    cold = manager.stage(
        graph(2, "test.resource", {"model_path": str(b)}), expected_revision=1, policy="cold"
    )
    assert cold.state == "READY" and cold.runtime is None
    manager.request_commit(cold.id, idle=True)
    assert cold.state == "COMMITTED" and manager.revision == 2
    assert manager.pool.used_bytes == 320
    manager.close()

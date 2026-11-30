from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from threading import Lock
from time import sleep

import numpy as np
import pytest

from obliviousmic.adapters import LifecycleError, ModuleExecutionError, PythonAdapter, State
from obliviousmic.sdk import (
    AudioFormat,
    AudioPacket,
    ControlEvent,
    FlushResult,
    Manifest,
    MetadataPacket,
    ModuleRegistration,
    ModuleRegistry,
    PortBundle,
    PrepareContext,
    StreamContext,
)
from tests.helpers import Identity, declaration, registration


def packet():
    return AudioPacket(np.ones((160, 1), np.float32), AudioFormat(16000))


def prepared(factory=None, manifest=None):
    adapter = PythonAdapter(registration(manifest, factory), "node")
    fmt = AudioFormat(16000)
    adapter.prepare(PrepareContext("node", {"audio": fmt}, {"audio": fmt}), {})
    return adapter


@pytest.mark.parametrize(
    "mutation",
    [
        lambda d: d.update(schema_version=2),
        lambda d: d["api"].update(min="2.0", max_exclusive="3.0"),
        lambda d: d["ports"]["inputs"].append(dict(d["ports"]["inputs"][0])),
        lambda d: d["ports"]["inputs"][0].update(sample_rates=[0]),
        lambda d: d["ports"]["inputs"][0].update(sample_rates={"min": 48000, "max": 16000}),
        lambda d: d["processing"].update(minimum_block_frames=1000),
    ],
)
def test_manifest_rejects_incompatible_or_ambiguous_declarations(mutation):
    manifest = declaration()
    mutation(manifest)
    with pytest.raises(ValueError):
        Manifest(manifest)


def test_registry_is_explicit_and_declarations_are_copied():
    registry = ModuleRegistry()
    module = registration()
    registry.register(module)
    doc = module.manifest.document
    doc["ports"]["inputs"].clear()
    assert module.manifest.ports("inputs")
    with pytest.raises(ValueError, match="duplicate"):
        registry.register(module)
    with pytest.raises(ValueError, match="not registered"):
        registry.get("unknown.code")


def test_lifecycle_hot_revision_and_epoch_contract():
    adapter = prepared()
    with pytest.raises(LifecycleError):
        adapter.process(PortBundle.audio(packet()))
    adapter.start(StreamContext())
    adapter.update_parameters({"gain": 0.5}, expected_revision=0)
    assert adapter.parameter_revision == 0
    with pytest.raises(ValueError, match="conflict"):
        adapter.update_parameters({"gain": 1}, expected_revision=0)
    out = adapter.process(PortBundle.audio(packet())).ports["audio"][0]
    assert adapter.parameter_revision == 1
    np.testing.assert_array_equal(out.samples, 0.5)
    with pytest.raises(ValueError, match="reprepare"):
        adapter.update_parameters({"block": 80}, expected_revision=1)
    with pytest.raises(ValueError, match="settings"):
        adapter.update_parameters({"gain": 100}, expected_revision=1)
    other = packet().with_samples(packet().samples, epoch_id=1)
    with pytest.raises(ValueError, match="epoch"):
        adapter.process(PortBundle.audio(other))
    assert adapter.flush().drained
    assert adapter.flush().outputs.ports == {}
    with pytest.raises(LifecycleError):
        adapter.process(PortBundle.audio(packet()))
    adapter.reset("new epoch")
    adapter.start(StreamContext(epoch_id=1))
    adapter.process(PortBundle.audio(other))
    adapter.stop()
    adapter.dispose()
    adapter.dispose()
    assert adapter.state == State.DISPOSED


def test_failure_is_explicit_and_input_not_mutated():
    class Bad(Identity):
        def process(self, bundle):
            bundle.ports["audio"][0].samples[0] = 0

    adapter = prepared(Bad)
    adapter.start(StreamContext())
    original = packet()
    with pytest.raises(ModuleExecutionError):
        adapter.process(PortBundle.audio(original))
    assert adapter.state == State.FAILED
    assert original.samples.flags.writeable
    np.testing.assert_array_equal(original.samples, 1)


def test_output_type_and_bounded_eos_are_enforced():
    class Wrong(Identity):
        def process(self, bundle):
            return PortBundle({"missing": ()})

    adapter = prepared(Wrong)
    adapter.start(StreamContext())
    with pytest.raises(ModuleExecutionError, match="invalid outputs"):
        adapter.process(PortBundle.audio(packet()))

    class Endless(Identity):
        def flush(self):
            return FlushResult(drained=False)

    adapter = prepared(Endless)
    adapter.start(StreamContext())
    assert not adapter.flush().drained
    assert not adapter.flush().drained
    with pytest.raises(ModuleExecutionError, match="max_flush_calls"):
        adapter.flush()


def test_nonreentrant_module_is_serialized():
    active = 0
    maximum = 0
    guard = Lock()

    class Slow(Identity):
        def process(self, bundle):
            nonlocal active, maximum
            with guard:
                active += 1
                maximum = max(maximum, active)
            sleep(0.01)
            with guard:
                active -= 1
            return super().process(bundle)

    adapter = prepared(Slow)
    adapter.start(StreamContext())
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(lambda _: adapter.process(PortBundle.audio(packet())), range(6)))
    assert maximum == 1


def test_packet_rational_media_and_format_validation():
    x = packet()
    assert x.media_end == Fraction(1, 100)
    with pytest.raises(ValueError):
        AudioFormat(True)
    with pytest.raises(ValueError):
        AudioPacket(np.ones((1, 2), np.float32), AudioFormat(16000))
    with pytest.raises(ValueError):
        AudioPacket(x.samples, x.format, media_start=0.1)


def test_metadata_only_module_and_control_timing_are_typed():
    manifest = declaration("test.analysis")
    manifest["ports"]["outputs"] = [{"id": "decision", "kind": "metadata", "schema_version": 1}]

    class Analysis(Identity):
        def process(self, bundle):
            p = bundle.ports["audio"][0]
            metadata = MetadataPacket(
                p.media_start, p.media_end, 1.0, 1, "node", {"score": 0.7}, p.stream_id, p.epoch_id
            )
            return PortBundle({"decision": (metadata,)})

    instance = PythonAdapter(registration(manifest, lambda: Analysis(manifest)), "node")
    instance.prepare(PrepareContext("node", {"audio": AudioFormat(16000)}, {}), {})
    instance.start(StreamContext())
    out = instance.process(PortBundle.audio(packet()))
    assert set(out.ports) == {"decision"}
    assert out.ports["decision"][0].observed_end == Fraction(1, 100)
    event = ControlEvent("gate.control", Fraction(1), False, "main", 0)
    assert event.late_policy == "mute"
    with pytest.raises(ValueError, match="late_policy"):
        ControlEvent("gate.control", Fraction(1), True, "main", 0, late_policy="unknown")
    with pytest.raises(ValueError, match="observed"):
        MetadataPacket(Fraction(1), Fraction(0), 1.0, 1, "node", {}, "main", 0)


def test_settings_schema_annotations_and_registration_snapshot():
    original = registration()
    exported = original.settings_schema
    exported["properties"]["gain"]["default"] = 100
    assert original.settings({})["gain"] == 1
    exported["properties"]["gain"]["secret"] = "yes"
    with pytest.raises(ValueError, match="settings_schema"):
        ModuleRegistration(original.manifest, exported, Identity)


def test_flush_tail_bound_rejects_extra_audio():
    class TooMuchTail(Identity):
        def flush(self):
            return FlushResult(PortBundle.audio(packet()))

    instance = prepared(TooMuchTail)
    instance.start(StreamContext())
    with pytest.raises(ModuleExecutionError, match="invalid flush"):
        instance.flush()

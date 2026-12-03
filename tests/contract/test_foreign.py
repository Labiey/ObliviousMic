import io
import json
import os
import queue
import shutil
import subprocess
import sys
import time
import zipfile
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest

from obliviousmic.adapters import State, create_adapter
from obliviousmic.adapters.process import ProcessModule, python_worker_command
from obliviousmic.adapters.wire import decode, dumps, encode, loads
from obliviousmic.graph.execution import compile_graph, create_runtime
from obliviousmic.plugin_manager import PluginManager
from obliviousmic.sdk import (
    AudioFormat,
    AudioPacket,
    ControlEvent,
    MetadataPacket,
    ModuleRegistry,
    PortBundle,
    PrepareContext,
    StreamContext,
)
from tests.helpers import registration

EXAMPLES = Path(__file__).resolve().parents[2] / "examples" / "modules"


@pytest.fixture(scope="session")
def native_library(tmp_path_factory):
    import importlib.util

    root = tmp_path_factory.mktemp("native-build")
    compiler = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")
    if compiler:
        command = [compiler]
    elif importlib.util.find_spec("ziglang"):
        command = [sys.executable, "-m", "ziglang", "cc"]
    else:
        pytest.skip("native contract tests require a C compiler or optional ziglang tool")
    suffix = ".dll" if os.name == "nt" else ".so"
    library = root / ("gain" + suffix)
    subprocess.run(
        [*command, "-shared", "-O2", str(EXAMPLES / "gain-native" / "gain.c"), "-o", str(library)],
        check=True,
        timeout=120,
        capture_output=True,
    )
    return library


def bundle(kind, library=None):
    data = io.BytesIO()
    folder = EXAMPLES / ("gain-" + kind)
    with zipfile.ZipFile(data, "w") as z:
        for name in (
            "obliviousmic.module.json",
            "settings.schema.json",
            "actions.schema.json",
            "LICENSE",
        ):
            content = (folder / name).read_bytes()
            if name == "obliviousmic.module.json" and library:
                doc = json.loads(content)
                doc["runtime"]["entrypoint"] = library.name
                content = json.dumps(doc).encode()
            z.writestr(name, content)
        if library:
            z.writestr(library.name, library.read_bytes())
        else:
            z.writestr("runtime.py", (folder / "runtime.py").read_bytes())
    data.seek(0)
    return data


def install(tmp_path, kind, library=None):
    registry = ModuleRegistry()
    manager = PluginManager(tmp_path, registry)
    archive = tmp_path / (kind + ".zip")
    archive.write_bytes(bundle(kind, library).getvalue())
    manager.install(archive, trusted=True)
    return manager, registry.get("example.gain_" + kind)


@pytest.mark.parametrize("kind", ["python", "native", "process"])
def test_three_adapters_lifecycle_hot_eos_epoch_and_owned_outputs(tmp_path, native_library, kind):
    if kind == "python":
        reg = registration()
    else:
        _, reg = install(tmp_path, kind, native_library if kind == "native" else None)
    adapter = create_adapter(reg, "gain")
    fmt = AudioFormat(16000)
    try:
        adapter.prepare(PrepareContext("gain", {"audio": fmt}, {"audio": fmt}), {"gain": 0.5})
        adapter.start(StreamContext("test", 3))
        source = AudioPacket(
            np.linspace(-1, 1, 77, dtype=np.float32).reshape(-1, 1),
            fmt,
            Fraction(9, 10),
            "test",
            3,
            8,
            frozenset({"eos_partial"}),
        )
        first = adapter.process(PortBundle.audio(source)).ports["audio"][0]
        np.testing.assert_array_equal(first.samples, source.samples * 0.5)
        assert (first.media_start, first.sequence, first.flags) == (
            source.media_start,
            8,
            source.flags,
        )
        assert not first.samples.flags.writeable
        adapter.update_parameters({"gain": 1.5}, expected_revision=0)
        second = adapter.process(PortBundle.audio(source)).ports["audio"][0]
        np.testing.assert_array_equal(second.samples, source.samples * 1.5)
        np.testing.assert_array_equal(first.samples, source.samples * 0.5)
        assert (
            adapter.parameter_revision == 1 and adapter.last_parameter_media == source.media_start
        )
        assert adapter.report_latency().seconds == 0
        assert adapter.flush().drained and adapter.flush().drained
        adapter.reset("new epoch")
        adapter.start(StreamContext("test", 4))
        with pytest.raises(ValueError, match="epoch"):
            adapter.process(PortBundle.audio(source))
        adapter.stop()
    finally:
        adapter.dispose()
    assert adapter.state == State.DISPOSED


@pytest.mark.parametrize("kind", ["native", "process"])
@pytest.mark.parametrize("execution", ["serial", "dag"])
def test_foreign_install_restore_and_streaming_graph(tmp_path, native_library, kind, execution):
    manager, reg = install(tmp_path, kind, native_library if kind == "native" else None)
    registry = ModuleRegistry()
    assert PluginManager(tmp_path, registry).restore() == []
    graph = {
        "graph_schema": 1,
        "graph_id": "foreign",
        "revision": 1,
        "failure_policy": "stop_route",
        "nodes": [
            {"id": "source", "type": "core.source"},
            {"id": "gain", "type": reg.manifest.module_id, "settings": {"gain": 0.25}},
            {"id": "sink", "type": "core.sink"},
        ],
        "edges": [
            {"from": "source.audio", "to": "gain.audio"},
            {"from": "gain.audio", "to": "sink.audio"},
        ],
    }
    if execution == "dag":
        graph["execution"] = "dag"
    compiled = compile_graph(graph, registry, AudioFormat(16000))
    with create_runtime(compiled) as runtime:
        outputs = []
        for start in range(0, 1611, 160):
            p = AudioPacket(
                np.full((min(160, 1611 - start), 1), 0.2, np.float32),
                AudioFormat(16000),
                Fraction(start, 16000),
            )
            outputs.extend(runtime.process(p))
        outputs.extend(runtime.flush())
    samples = np.concatenate([p.samples for p in outputs])
    assert samples.shape == (1611, 1)
    np.testing.assert_allclose(samples, 0.05)
    manager.uninstall(reg.manifest.module_id)
    # Windows DLL handles must be released so code can be deleted and reinstalled.
    assert not (manager.folder / reg.manifest.module_id / "1.0.0").exists()
    assert not list(manager.folder.glob(".uninstall-*"))
    assert not (tmp_path / "backups/modules").exists()
    manager.install(tmp_path / (kind + ".zip"), trusted=True)


def test_wire_all_packet_kinds_and_descriptor_validation():
    pcm = np.empty(100, np.float32)
    p = AudioPacket(np.ones((20, 2), np.float32), AudioFormat(48000, 2), Fraction(1, 3), "x", 2, 3)
    metadata = MetadataPacket(
        Fraction(0), Fraction(1), 2.0, 1, "m", {"$": "user value"}, "x", 2, private=True
    )
    control = ControlEvent("gain", Fraction(3, 2), {"allow": False}, "x", 2, 3, "mute")
    doc = encode(PortBundle({"audio": (p,), "decision": (metadata,), "control": (control,)}), pcm)
    assert "samples" not in dumps(doc).decode()
    restored = decode(loads(dumps(doc)), pcm)
    assert restored.ports["decision"][0].value == metadata.value
    assert restored.ports["control"][0] == control
    np.testing.assert_array_equal(restored.ports["audio"][0].samples, p.samples)
    pcm[:] = 0
    assert restored.ports["audio"][0].samples.sum() == 40
    doc["ports"]["audio"][0]["offset"] = 1000
    with pytest.raises(ValueError, match="slot"):
        decode(doc, pcm)
    with pytest.raises(ValueError, match="capacity"):
        encode(p, np.empty(2, np.float32))
    with pytest.raises(ValueError, match="serializable"):
        encode({"cap": lambda: None}, pcm)


@pytest.mark.parametrize("failure", ["exit", "hang"])
def test_worker_failure_deadline_dispose_and_explicit_restart(tmp_path, failure):
    folder = tmp_path / "worker"
    folder.mkdir()
    for name in ("obliviousmic.module.json", "runtime.py"):
        shutil.copy(EXAMPLES / "gain-process" / name, folder / name)
    path = folder / "runtime.py"
    body = "raise SystemExit(7)" if failure == "exit" else "import time; time.sleep(10)"
    text = path.read_text("utf-8").replace("return PortBundle({", "return PortBundle({")
    # Replace only the process body; lifecycle and describe still complete normally.
    pos = text.index("    def process(")
    end = text.index("    def update_parameters(", pos)
    path.write_text(
        text[:pos] + f"    def process(self,bundle):\n        {body}\n\n" + text[end:], "utf-8"
    )
    command = python_worker_command(folder, "runtime:Gain")
    worker = ProcessModule(command, timeout=1, max_samples=1000, startup_timeout=6)
    name = worker.shm.name
    started = time.monotonic()
    with pytest.raises((EOFError, TimeoutError, queue.Empty, BrokenPipeError)):
        worker.process(
            PortBundle.audio(AudioPacket(np.ones((10, 1), np.float32), AudioFormat(16000)))
        )
    assert time.monotonic() - started < 2.5
    assert worker.worker.poll() is not None
    worker.dispose()
    worker.dispose()
    assert not worker.reader.is_alive() and not worker.heartbeat.is_alive()
    assert not worker.writer.is_alive()
    from multiprocessing.shared_memory import SharedMemory

    with pytest.raises(FileNotFoundError):
        SharedMemory(name=name)
    shutil.copy(EXAMPLES / "gain-process" / "runtime.py", path)
    restarted = ProcessModule(command, timeout=2, max_samples=1000, startup_timeout=6)
    try:
        assert restarted.describe()["runtime"]["kind"] == "process"
    finally:
        restarted.dispose()


def test_process_preserves_metadata_controls_and_prepare_values(tmp_path):
    path = tmp_path / "echo.py"
    path.write_text(
        "class Echo:\n    def process(self,bundle): return bundle\n"
        "    def prepare(self,context,settings): self.context=context\n"
        "    def dispose(self): pass\n",
        "utf-8",
    )
    worker = ProcessModule(python_worker_command(tmp_path, "echo:Echo"), timeout=2, max_samples=100)
    try:
        worker.prepare(
            PrepareContext("n", {}, {}, capabilities={"test.read": {"path": "value"}}), {}
        )
        meta = MetadataPacket(
            Fraction(1, 3),
            Fraction(2, 3),
            1.0,
            1,
            "n",
            {"$": "opaque", "score": 0.7},
            "s",
            4,
            private=True,
        )
        ctrl = ControlEvent("allow", Fraction(2, 3), False, "s", 4, late_policy="mute")
        result = worker.process(PortBundle({"meta": (meta,), "ctrl": (ctrl,)}))
        assert result.ports["meta"][0] == meta and result.ports["ctrl"][0] == ctrl
    finally:
        worker.dispose()


def test_idle_worker_heartbeat_detects_exit_and_no_thread_leak(tmp_path):
    path = tmp_path / "echo.py"
    path.write_text("class Echo:\n    def dispose(self): pass\n", "utf-8")
    worker = ProcessModule(python_worker_command(tmp_path, "echo:Echo"), timeout=1, max_samples=10)
    worker.worker.kill()
    worker.worker.wait(timeout=2)
    end = time.monotonic() + 3
    while worker.failure is None and time.monotonic() < end:
        time.sleep(0.05)
    assert worker.failure
    worker.dispose()
    assert not worker.reader.is_alive() and not worker.heartbeat.is_alive()


def test_worker_protocol_mismatch_releases_shared_memory():
    script = (
        "import sys; from obliviousmic.adapters.wire import read_frame,write_frame; "
        "r=read_frame(sys.stdin.buffer); "
        "write_frame(sys.stdout.buffer,{'protocol':999,'sequence':r['sequence'],'result':None})"
    )
    with pytest.raises(ValueError, match="protocol"):
        ProcessModule([sys.executable, "-c", script], timeout=2, max_samples=10)


def test_blocked_worker_stdin_write_is_bounded_and_writer_reused():
    script = (
        "import sys,time; from obliviousmic.adapters.wire import read_frame,write_frame; "
        "r=read_frame(sys.stdin.buffer); "
        "write_frame(sys.stdout.buffer,{'protocol':1,'sequence':r['sequence'],'result':None}); "
        "time.sleep(10)"
    )
    worker = ProcessModule([sys.executable, "-c", script], timeout=1, max_samples=10)
    started = time.monotonic()
    with pytest.raises(TimeoutError, match="write"):
        worker.prepare({}, {"large": "x" * 500000})
    assert time.monotonic() - started < 2.5
    worker.dispose()
    assert not worker.writer.is_alive()


@pytest.mark.parametrize(
    "version,platform,options,unregister",
    [
        ((3, 12), "posix", {}, True),
        ((3, 14), "posix", {"track": False}, False),
        ((3, 12), "nt", {}, False),
    ],
)
def test_worker_shared_memory_ownership_compatibility(
    monkeypatch, version, platform, options, unregister
):
    from multiprocessing import resource_tracker
    from types import SimpleNamespace

    from obliviousmic.adapters import worker

    attachments = []
    releases = []
    monkeypatch.setattr(
        worker,
        "SharedMemory",
        lambda **kwargs: attachments.append(kwargs) or SimpleNamespace(_name="fake"),
    )
    monkeypatch.setattr(worker.sys, "version_info", version)
    monkeypatch.setattr(worker, "os", SimpleNamespace(name=platform))
    monkeypatch.setattr(resource_tracker, "unregister", lambda *args: releases.append(args))
    worker.attach_shared("fake")
    assert attachments == [{"name": "fake", **options}]
    assert bool(releases) == unregister

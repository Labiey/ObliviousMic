import json
from datetime import datetime

import numpy as np

from obliviousmic import diagnostics
from obliviousmic.diagnostics import (
    DEFAULT_LOG_RETENTION,
    diagnostic_log,
    log_history,
    prune_logs,
    record,
)
from obliviousmic.endpoint_devices import EndpointDeviceHost
from tests.graph.test_endpoints import graph
from tests.web.test_endpoint_devices import Backend, manager, until


def test_diagnostic_log_creates_distinct_timestamped_files(tmp_path, monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 11, 19, 9, 43, 12, 5)

    monkeypatch.setattr(diagnostics, "datetime", Clock)
    files = []
    for index in range(2):
        with diagnostic_log(tmp_path) as path:
            files.append(path)
            record("start", index=index)
            assert log_history(tmp_path)["current"] == path.name
    assert [path.name for path in files] == [
        "backend-2026-11-19_09-43-12.000005.log",
        "backend-2026-11-19_09-43-12.000005_0001.log",
    ]
    assert [json.loads(path.read_text(encoding="utf-8"))["index"] for path in files] == [0, 1]


def test_log_retention_keeps_current_and_newest_history(tmp_path):
    with diagnostic_log(tmp_path) as current:
        older = []
        for second in range(22):
            # The current run must survive even if the system clock has been set back.
            path = current.parent / f"backend-2099-01-01_00-00-{second:02d}.000000.log"
            path.touch()
            older.append(path)
        unrelated = current.parent / "notes.txt"
        unrelated.touch()
        prune_logs(tmp_path, DEFAULT_LOG_RETENTION)
        assert len(log_history(tmp_path)["files"]) == 20
        assert all(not path.exists() for path in older[:3])
        prune_logs(tmp_path, 2)
        assert set(log_history(tmp_path)["files"]) == {current.name, older[-1].name}
        assert unrelated.exists()


def test_failed_log_write_does_not_interrupt_audio(tmp_path, monkeypatch, capsys):
    def cannot_write(text):
        raise PermissionError("private file path")

    document = graph(
        [("mic", "core.capture"), ("out", "core.device_sink")],
        [("mic.audio", "out.audio")],
    )
    with diagnostic_log(tmp_path):
        monkeypatch.setattr(diagnostics._writer.stream, "write", cannot_write)
        control = manager(tmp_path, document)
        host = EndpointDeviceHost(control, Backend())
        try:
            assert (
                host.start({"inputs": {"mic": None}, "outputs": {"out": None}})["state"]
                == "running"
            )
            stream = host.inputs["mic"]["stream"]
            stream.options["callback"](np.full((480, 1), 0.1, np.float32), 480, None, None)
            until(lambda: host.outputs["out"]["enqueued"] > 0)
            assert host.state == "running" and host.error is None
        finally:
            host.stop()
            control.close()
    err = capsys.readouterr().err
    assert err.count("Diagnostic log write failed") == 1
    assert "private file path" not in err

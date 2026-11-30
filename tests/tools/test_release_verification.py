"""Release checks must fail closed on installation and data-preservation errors."""

import importlib
import json
import sys
from pathlib import Path

import pytest


@pytest.fixture
def verifier(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "tools"))
    return importlib.import_module("verify_release")


def test_failed_install_command_is_not_silently_accepted(verifier, tmp_path):
    with pytest.raises(RuntimeError, match="exit 3.*fixture-install-failure"):
        verifier.checked(
            [
                sys.executable,
                "-c",
                "import sys; sys.stderr.write('fixture-install-failure'); exit(3)",
            ],
            cwd=tmp_path,
            timeout=10,
        )


@pytest.mark.parametrize("failure", ["malformed_phase", "changed_resource"])
def test_release_report_fails_on_invalid_child_or_changed_resources(
    verifier,
    tmp_path,
    monkeypatch,
    failure,
):
    wheel = tmp_path / "candidate.whl"
    wheel.write_bytes(b"synthetic wheel; audit mocked for coordinator failure checks")
    report = tmp_path / "report.json"
    monkeypatch.setattr(verifier, "audit", lambda _: True)
    monkeypatch.setattr(verifier, "install", lambda *args: Path(sys.executable))

    def child(command, *, cwd, timeout):
        data, phase = Path(command[-2]), command[-1]
        data.mkdir(exist_ok=True)
        (data / "fixture.json").write_text('{"value":1}', "utf-8")
        return json.dumps(
            {
                "ok": True,
                "graph_state": "applied",
                "phase": "wrong_phase" if failure == "malformed_phase" else phase,
                "resource_hashes": {"fixture": "changed" if phase == "upgrade" else "original"},
            }
        )

    monkeypatch.setattr(verifier, "checked", child)
    expected = "invalid smoke phase" if failure == "malformed_phase" else "resources changed"
    with pytest.raises(RuntimeError, match=expected):
        verifier.verify(None, wheel, report)
    result = json.loads(report.read_text("utf-8"))
    assert result["ok"] is False
    assert expected in result["error"]
    assert result["distinct_wheels"] is False

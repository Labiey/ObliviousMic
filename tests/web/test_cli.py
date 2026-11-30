import json
import os
import tempfile
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
import uvicorn

from obliviousmic.__main__ import main
from obliviousmic.storage import backend_data_lock
from obliviousmic.web import api


@pytest.mark.parametrize(
    ("prefix", "options"),
    [
        ([], []),
        ([], ["--token"]),
        ([], ["--token", "example+token/with=chars"]),
        (["--graph-runtime-v1"], []),
    ],
)
def test_serve_token_is_opt_in(prefix, options, monkeypatch, capsys, tmp_path):
    created = []
    served = []

    def create(**kwargs):
        created.append(kwargs)
        return SimpleNamespace(state=SimpleNamespace(access_token=kwargs["token"]))

    monkeypatch.setattr(api, "create_app", create)
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: served.append(kwargs))
    assert main([*prefix, "serve", "--data-dir", str(tmp_path), *options]) == 0
    token = created[0]["token"]
    link = capsys.readouterr().out.splitlines()[-1].removeprefix("Local WebUI: ")
    parsed = urlparse(link)
    assert created[0]["root"] == tmp_path
    assert served[0]["host"] == "127.0.0.1"
    assert served[0]["ws_ping_timeout"] is None
    if not options:
        assert token is None and link == "http://127.0.0.1:8765/"
    else:
        assert parse_qs(parsed.fragment)["token"] == [token]
        if len(options) == 1:
            assert isinstance(token, str) and len(token) >= 32
        else:
            assert token == options[1]


@pytest.mark.parametrize("custom", [False, True])
def test_serve_diagnostics_use_selected_directory_and_exclude_token(
    tmp_path, monkeypatch, capsys, custom
):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local-app-data"))
    original_temp = str(tmp_path)
    monkeypatch.setenv("TEMP", original_temp)
    monkeypatch.delenv("TMPDIR", raising=False)
    monkeypatch.setattr(tempfile, "tempdir", original_temp)
    root = (tmp_path / ("custom-data" if custom else "data")).resolve()
    temporary_directory = root / "tmp"

    def create(**kwargs):
        assert kwargs["root"] == root
        assert all(
            Path(os.environ[name]) == temporary_directory for name in ("TMPDIR", "TEMP", "TMP")
        )
        with tempfile.NamedTemporaryFile() as temporary:
            assert Path(temporary.name).parent == temporary_directory
        return SimpleNamespace(state=SimpleNamespace(access_token=kwargs["token"]))

    monkeypatch.setattr(api, "create_app", create)
    monkeypatch.setattr(uvicorn, "run", lambda *args, **kwargs: None)
    args = ["serve", "--token", "private-token"]
    if custom:
        args.extend(["--data-dir", root.name])
    assert main(args) == 0
    assert tempfile.tempdir == os.environ["TEMP"] == original_temp
    assert "TMPDIR" not in os.environ
    (path,) = (root / "logs").glob("backend-*.log")
    assert f"Diagnostic log: {path}" in capsys.readouterr().out
    content = path.read_text(encoding="utf-8")
    assert "private-token" not in content
    assert [json.loads(line)["event"] for line in content.splitlines()] == [
        "backend_start",
        "backend_stop",
    ]


def test_serve_prunes_using_saved_retention_and_records_startup_failure(tmp_path, monkeypatch):
    logs = tmp_path / "logs"
    logs.mkdir()
    (logs / "backend-2026-01-01_00-00-00.000000.log").touch()
    state = tmp_path / "state"
    state.mkdir()
    (state / "preferences.json").write_text(
        json.dumps(
            {
                "language": "ja",
                "undo_limit": 100,
                "show_all_devices": False,
                "search_page_size": 20,
                "log_retention": 1,
            }
        ),
        encoding="utf-8",
    )

    def fail(**kwargs):
        raise RuntimeError("private startup details")

    monkeypatch.setattr(api, "create_app", fail)
    assert main(["serve", "--data-dir", str(tmp_path)]) == 1
    (path,) = logs.iterdir()
    content = path.read_text(encoding="utf-8")
    assert "private startup details" not in content
    assert [json.loads(line)["event"] for line in content.splitlines()] == [
        "backend_start",
        "backend_failed",
        "backend_stop",
    ]


def test_serve_records_stop_on_keyboard_interrupt(tmp_path, monkeypatch):
    def stop(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(
        api,
        "create_app",
        lambda **kwargs: SimpleNamespace(state=SimpleNamespace(access_token=None)),
    )
    monkeypatch.setattr(uvicorn, "run", stop)
    assert main(["serve", "--data-dir", str(tmp_path)]) == 0
    (path,) = (tmp_path / "logs").glob("backend-*.log")
    assert [
        json.loads(line)["event"] for line in path.read_text(encoding="utf-8").splitlines()
    ] == [
        "backend_start",
        "backend_stop",
    ]


def test_serve_rejects_a_second_writer_before_creating_logs(tmp_path, capsys):
    with backend_data_lock(tmp_path, host="::1", port=8042):
        metadata = json.loads((tmp_path / "state" / "server.json").read_text("utf-8"))
        assert metadata == {"pid": os.getpid(), "host": "::1", "port": 8042}
        assert main(["serve", "--data-dir", str(tmp_path), "--port", "8043"]) == 1
        assert "data_directory_in_use" in capsys.readouterr().err
        assert not (tmp_path / "logs").exists()

    with backend_data_lock(tmp_path, host="127.0.0.1", port=8043):
        assert (tmp_path / "state" / "server.lock").exists()

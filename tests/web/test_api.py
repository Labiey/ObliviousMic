import io
import json
import zipfile
from threading import Event

import numpy as np
import pytest
import soundfile as sf
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from obliviousmic.jobs import JobManager
from obliviousmic.plugin_manager import PluginManager
from obliviousmic.sdk import ModuleRegistry
from obliviousmic.web.api import create_app
from obliviousmic.web.service import WebService
from tests.graph.test_transactions import graph
from tests.helpers import SETTINGS, declaration


def client(service, *, static_directory=None):
    return TestClient(
        create_app(service, token="test-token", static_directory=static_directory),
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 50000),
    )


def login(c):
    assert c.post("/api/session", headers={"Authorization": "Bearer test-token"}).status_code == 200


def wait(service, record):
    service.jobs.futures[record["job_id"]].result(timeout=10)
    return service.jobs.get(record["job_id"])


def wav():
    output = io.BytesIO()
    sf.write(output, np.full(1601, 0.03, np.float32), 16000, format="WAV", subtype="FLOAT")
    return output.getvalue()


@pytest.mark.parametrize(
    ("suffix", "channels", "expected"),
    [
        ("wav", (0.5,), 0.5),
        ("wav", (0.0, 0.5), 0.25),
        ("flac", (0.5, -0.25), 0.125),
    ],
)
def test_enrollment_audio_downmixes_uploaded_channels(tmp_path, suffix, channels, expected):
    path = tmp_path / f"enrollment.{suffix}"
    samples = np.tile(channels, (1600, 1))
    sf.write(path, samples, 16000, subtype="PCM_16")
    service = WebService(tmp_path / "data")
    try:
        mono = service._audio(service.register_upload(path))
        np.testing.assert_array_equal(mono, np.full(1600, expected, np.float32), strict=True)
    finally:
        service.close()


def test_enrollment_audio_rejects_invalid_samples_in_either_channel(tmp_path):
    path = tmp_path / "enrollment.wav"
    sf.write(path, np.tile((0.0, 1.5), (1600, 1)), 16000, subtype="FLOAT")
    service = WebService(tmp_path / "data")
    try:
        with pytest.raises(ValueError, match="invalid enrollment PCM"):
            service._audio(service.register_upload(path))
    finally:
        service.close()


def test_setup_import_rejects_unknown_resource_without_creating_a_job(tmp_path):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        response = c.post(
            "/api/v1/modules/org.obliviousmic.loudness/setup/import",
            json={"role": "unknown", "authorized": True, "file_id": "missing"},
        )
        assert response.status_code == 400
        assert "unknown module resource role" in response.json()["error"]
        assert service.jobs.list() == []


def test_loopback_auth_csrf_host_and_no_arbitrary_file_api(tmp_path):
    service = WebService(tmp_path)
    with client(service) as c:
        assert c.get("/api/v1/modules").status_code == 401
        login(c)
        assert c.get("/api/v1/modules").status_code == 200
        assert (
            c.post(
                "/api/v1/workspaces",
                json={"name": "Example"},
                headers={"Origin": "https://attacker.invalid"},
            ).status_code
            == 403
        )
        assert c.get("/api/v1/modules", headers={"Host": "attacker.invalid"}).status_code == 403
        assert c.get("/api/v1/downloads/unknown").status_code == 404
        assert c.post("/api/v1/profiles/migrate", json={"file_id": "removed"}).status_code in {
            404,
            405,
        }
        assert c.get("/api/v1/metrics").headers["X-Content-Type-Options"] == "nosniff"


def test_default_access_without_token_keeps_origin_and_host_checks(tmp_path):
    with TestClient(create_app(root=tmp_path), base_url="http://127.0.0.1") as c:
        assert c.app.state.access_token is None
        assert c.get("/api/v1/modules").status_code == 200
        # Existing browser startup handshake enters the workbench with no token.
        c.cookies.set("obmic_session", "stale-token", domain="127.0.0.1", path="/")
        assert c.post("/api/session").json() == {"authenticated": True}
        assert "obmic_session" not in c.cookies
        assert c.get("/api/v1/workspace").status_code == 200
        with c.websocket_connect("ws://127.0.0.1/ws/v1/events") as ws:
            assert ws.receive_json()["type"] == "metrics"
        assert (
            c.post("/api/session", headers={"Origin": "https://attacker.invalid"}).status_code
            == 403
        )
        assert c.get("/api/v1/metrics", headers={"Host": "attacker.invalid"}).status_code == 403
        for headers in ({"Origin": "https://attacker.invalid"}, {"Host": "attacker.invalid"}):
            with (
                pytest.raises(WebSocketDisconnect),
                c.websocket_connect("ws://127.0.0.1/ws/v1/events", headers=headers),
            ):
                pass


def test_optional_token_still_protects_http_and_websocket_after_logout(tmp_path):
    with client(WebService(tmp_path)) as c:
        assert c.post("/api/session").status_code == 401
        assert (
            c.get("/api/v1/metrics", headers={"Authorization": "Bearer wrong-token"}).status_code
            == 401
        )
        with pytest.raises(WebSocketDisconnect), c.websocket_connect("ws://127.0.0.1/ws/v1/events"):
            pass
        login(c)
        assert c.cookies.get("obmic_session") == "test-token"
        assert c.get("/api/v1/metrics").status_code == 200
        assert c.delete("/api/session").status_code == 200
        assert c.get("/api/v1/metrics").status_code == 401


@pytest.mark.parametrize("token", ["", "has space", "line\nfeed", "中文"])
def test_invalid_explicit_token_is_rejected_before_service_start(token, tmp_path):
    with pytest.raises(ValueError, match="access token must be"):
        create_app(root=tmp_path, token=token)
    assert not list(tmp_path.iterdir())


def test_backend_revalidates_connections_and_graph_transaction(tmp_path):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        bad = graph()
        bad["edges"][0]["to"] = "module.missing"
        assert c.post("/api/v1/graphs/main/validate", json=bad).status_code == 400
        assert service.manager.revision == 0
        staged = c.post(
            "/api/v1/graphs/main/transactions", json={"graph": graph(), "expected_revision": 0}
        ).json()
        complete = wait(service, staged)
        assert complete["state"] == "completed" and complete["result"]["state"] == "COMMITTED"
        assert c.get("/api/v1/graphs/main").json()["active_revision"] == 1
        result = c.patch(
            "/api/v1/nodes/module/parameters",
            json={"change": {"target_lufs": -24}, "expected_revision": 0},
        )
        assert result.status_code == 200
        assert (
            c.patch(
                "/api/v1/nodes/module/parameters",
                json={"change": {"lookahead_ms": 5}, "expected_revision": 0},
            ).status_code
            == 400
        )


def test_audio_upload_offline_download_and_source_copy_cleanup(tmp_path):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        upload = c.post(
            "/api/v1/uploads",
            files={"file": ("source.wav", wav(), "audio/wav")},
            data={"kind": "audio"},
        ).json()
        job = c.post(
            "/api/v1/offline-jobs",
            json={"file_id": upload["file_id"], "graph": graph(), "format": "wav"},
        ).json()
        complete = wait(service, job)
        assert complete["state"] == "completed"
        result = complete["result"]
        assert result["frames"] == 1601
        downloaded = c.get("/api/v1/downloads/" + result["output_id"])
        assert downloaded.status_code == 200 and downloaded.content[:4] == b"RIFF"
        report = c.get("/api/v1/downloads/" + result["report_id"]).json()
        assert report["output"]["frames"] == 1601
        assert not list((tmp_path / "state/uploads").iterdir())


def test_bounded_jobs_cancel_before_commit_and_progress():
    jobs = JobManager(workers=1, max_active=1)
    release = Event()
    entered = Event()

    def task(ctx):
        ctx.progress(0.2, "prepare")
        entered.set()
        release.wait(2)
        ctx.checkpoint()
        return ctx.commit(lambda: {"saved": True})

    first = jobs.submit("sample", task)
    assert entered.wait(2)
    with pytest.raises(ValueError):
        jobs.submit("too_many", task)
    jobs.cancel(first["job_id"])
    release.set()
    jobs.futures[first["job_id"]].result(timeout=2)
    assert jobs.get(first["job_id"])["state"] == "cancelled"
    assert not jobs.get(first["job_id"])["committed"]
    jobs.close()


def bundle(path, version="1.0.0", bad_path=False):
    manifest = declaration("example.gain")
    manifest["module_version"] = version
    manifest["runtime"]["entrypoint"] = "runtime:Module"
    code = """import json
from pathlib import Path
from obliviousmic.sdk import FlushResult, Latency
class Module:
 def describe(self):
  return json.loads(Path(__file__).with_name("obliviousmic.module.json").read_text())
 def prepare(self,*a): pass
 def start(self,*a): pass
 def process(self,b): return b
 def update_parameters(self,*a): pass
 def report_latency(self): return Latency()
 def flush(self): return FlushResult()
 def reset(self,*a): pass
 def stop(self): pass
 def dispose(self): pass
def echo(context, args):
 return {"value": args["value"]}
"""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("obliviousmic.module.json", json.dumps(manifest))
        z.writestr("settings.schema.json", json.dumps(SETTINGS))
        z.writestr(
            "actions.schema.json",
            json.dumps(
                {
                    "actions": {
                        "echo": {
                            "label": "Echo",
                            "handler": "echo",
                            "settings_schema": {
                                "type": "object",
                                "properties": {"value": {"type": "integer"}},
                                "required": ["value"],
                                "additionalProperties": False,
                            },
                            "permissions": [],
                        }
                    }
                }
            ),
        )
        z.writestr("runtime.py", code)
        if bad_path:
            z.writestr("../escape.txt", "bad")
    return path


@pytest.mark.parametrize("active_version", ["1.0.0", "2.0.0"])
def test_trusted_plugin_versions_discovery_integrity_and_uninstall_preserve_profiles(
    tmp_path, active_version
):
    registry = ModuleRegistry()
    plugins = PluginManager(tmp_path / "data", registry)
    first = bundle(tmp_path / "first.zip")
    second = bundle(tmp_path / "second.zip", "2.0.0")
    with pytest.raises(ValueError, match="trusted"):
        plugins.install(first)
    plugins.install(first, trusted=True)
    plugins.install(second, trusted=True)
    assert registry.get("example.gain").manifest.document["module_version"] == "2.0.0"
    assert registry.get("example.gain", "1.0.0").manifest.document["module_version"] == "1.0.0"
    profiles = tmp_path / "data/profiles/private"
    profiles.mkdir(parents=True)
    (profiles / "keep.txt").write_text("keep")
    plugins.activate("example.gain", active_version)
    plugins.uninstall("example.gain", "2.0.0")
    assert registry.get("example.gain").manifest.document["module_version"] == "1.0.0"
    assert (profiles / "keep.txt").exists()
    assert (plugins.folder / "example.gain/1.0.0/runtime.py").is_file()
    assert not (plugins.folder / "example.gain/2.0.0").exists()
    assert not (plugins.root / "backups/modules").exists()
    assert not list(plugins.folder.glob(".uninstall-*"))
    restored = PluginManager(tmp_path / "data", ModuleRegistry())
    assert restored.restore() == []
    (tmp_path / "data/plugins-data/example.gain/1.0.0/runtime.py").write_text("corrupt")
    assert PluginManager(tmp_path / "data", ModuleRegistry()).restore()[0]["error"] == "ValueError"
    with pytest.raises(ValueError):
        PluginManager(tmp_path / "other", ModuleRegistry()).install(
            bundle(tmp_path / "bad.zip", bad_path=True), trusted=True
        )


def test_module_delete_removes_all_code_versions_and_can_repeat_after_reinstall(tmp_path):
    service = WebService(tmp_path / "data")
    first = bundle(tmp_path / "one.zip")
    second = bundle(tmp_path / "two.zip", "2.0.0")
    service.plugins.install(first, trusted=True)
    service.plugins.install(second, trusted=True)
    profile = service.create_workspace("Keep")
    with client(service) as c:
        login(c)
        assert c.delete("/api/v1/modules/org.obliviousmic.loudness").status_code == 400
        assert (
            c.delete(
                "/api/v1/modules/example.gain", headers={"X-Workspace-Id": "stale"}
            ).status_code
            == 409
        )
        assert len(service.plugins.discover()) == 2
        confirmation = c.get("/api/v1/modules/example.gain/removal-preview").json()["confirmation"]
        response = c.request(
            "DELETE", "/api/v1/modules/example.gain", json={"confirmation": confirmation}
        )
        assert response.json()["removed"] == ["1.0.0", "2.0.0"]
        assert service.plugins.discover() == []
        with pytest.raises(ValueError):
            service.registry.get("example.gain")
        assert service.workspaces.get(profile["profile_id"])["name"] == "Keep"
        service.plugins.install(first, trusted=True)
        confirmation = c.get("/api/v1/modules/example.gain/removal-preview").json()["confirmation"]
        assert (
            c.request(
                "DELETE", "/api/v1/modules/example.gain", json={"confirmation": confirmation}
            ).status_code
            == 200
        )
        assert not (service.plugins.root / "backups/modules").exists()
        assert not list(service.plugins.folder.glob(".uninstall-*"))
        assert not (service.plugins.folder / "example.gain").exists()


@pytest.mark.parametrize("failure", ["index", "second_move"])
def test_all_version_delete_failure_rolls_back_code_and_registry(tmp_path, monkeypatch, failure):
    import os

    from obliviousmic import plugin_manager

    manager = PluginManager(tmp_path / "data", ModuleRegistry())
    manager.install(bundle(tmp_path / "one.zip"), trusted=True)
    manager.install(bundle(tmp_path / "two.zip", "2.0.0"), trusted=True)
    before = manager.discover()
    old_index = manager.index.read_bytes()
    rename = os.rename

    def move(source, destination):
        if failure == "second_move" and source.name == "2.0.0":
            raise OSError("injected move failure")
        return rename(source, destination)

    if failure == "index":

        def write(*_):
            raise OSError("injected index failure")

        monkeypatch.setattr(plugin_manager, "atomic_json", write)
    monkeypatch.setattr(plugin_manager.os, "rename", move)
    with pytest.raises(OSError):
        manager.uninstall("example.gain")
    assert manager.discover() == before
    assert manager.index.read_bytes() == old_index
    assert manager.registry.get("example.gain").manifest.document["module_version"] == "2.0.0"
    assert all((manager.folder / "example.gain" / item["version"]).is_dir() for item in before)
    assert not list(manager.folder.glob(".uninstall-*"))
    assert not (manager.root / "backups/modules").exists()


def test_all_version_delete_checks_every_reference_before_moving_code(tmp_path):
    manager = PluginManager(
        tmp_path / "data", ModuleRegistry(), in_use=lambda _id, version: version == "2.0.0"
    )
    manager.install(bundle(tmp_path / "one.zip"), trusted=True)
    manager.install(bundle(tmp_path / "two.zip", "2.0.0"), trusted=True)
    with pytest.raises(ValueError, match="used"):
        manager.uninstall("example.gain")
    assert len(manager.discover()) == 2
    assert (manager.folder / "example.gain/1.0.0").is_dir()
    assert not list(manager.folder.glob(".uninstall-*"))


def test_installed_module_actions_and_authenticated_metrics_websocket(tmp_path):
    service = WebService(tmp_path / "data")
    service.plugins.install(bundle(tmp_path / "example.zip"), trusted=True)
    with client(service) as c:
        login(c)
        catalog = c.get("/api/v1/modules").json()["modules"]
        assert (
            next(m for m in catalog if m["manifest"]["module_id"] == "example.gain")["actions"][0][
                "id"
            ]
            == "echo"
        )
        result = c.post("/api/v1/modules/example.gain/actions/echo", json={"value": 12})
        assert wait(service, result.json())["result"] == {"value": 12}
        assert (
            c.post("/api/v1/modules/example.gain/actions/echo", json={"value": "bad"}).status_code
            == 400
        )
        with c.websocket_connect(
            "ws://127.0.0.1/ws/v1/events", headers={"Origin": "http://127.0.0.1"}
        ) as ws:
            report = ws.receive_json()
            assert report["type"] == "metrics" and "modules" not in report["data"]["runtime"]

"""Child of verify_release.py; run with an installed wheel's isolated Python (-I).

Only synthetic fixtures inside the caller's temporary directory are created.
"""

import copy
import json
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import numpy as np
import uvicorn
from websockets.sync.client import connect

import obliviousmic
from obliviousmic.storage import digest_file
from obliviousmic.web.api import create_app
from obliviousmic.web.service import WebService

MODULE = "core.volume"
VOICE_MODULE = "org.obliviousmic.campplus"
ACCESS_TOKEN = "release-synthetic-access-token"


class Client:
    def __init__(self, port, token):
        self.port, self.token = port, token

    def request(self, path, payload=None, *, method=None, authenticate=True):
        headers = {"Content-Type": "application/json"}
        if self.token and authenticate:
            headers["Authorization"] = "Bearer " + self.token
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=json.dumps(payload).encode() if payload is not None else None,
            headers=headers,
            method=method,
        )
        with urllib.request.urlopen(req, timeout=20) as response:
            data = response.read()
            return json.loads(data) if "json" in response.headers.get("Content-Type", "") else data

    def apply(self, service, graph, *, success=True):
        workspace = self.request("/api/v1/workspace")
        result = self.request(
            "/api/v1/processing-graphs/save-apply",
            {
                "change": {"graph": graph},
                "expected_revision": workspace["configuration"]["revision"],
                "runtime_revision": service.manager.revision,
            },
        )
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            job = self.request("/api/v1/jobs/" + result["job"]["job_id"])
            if job["state"] in {"completed", "failed", "cancelled"}:
                assert job["state"] == ("completed" if success else "failed"), job
                if success:
                    assert job["result"]["state"] == "COMMITTED", job
                return
            time.sleep(0.05)
        raise TimeoutError("graph apply job did not finish")


def fixtures(service, root):
    entry = service.create_workspace("Release QA")
    service.activate_profile(entry["profile_id"])
    table = service.presets.new_table(MODULE, "Release volume")
    settings = {**table["settings"], "volume": 1.25}
    service.presets.update(MODULE, table["preset_id"], {"settings": settings}, table["revision"])
    graph = service.workspace()["configuration"]["graph"]
    graph["nodes"].insert(
        1,
        {
            "id": "volume_1",
            "type": MODULE,
            "module_version": table["module_version"],
            "preset_id": table["preset_id"],
        },
    )
    graph["edges"] = [
        {"from": "capture_1.audio", "to": "volume_1.audio"},
        {"from": "volume_1.audio", "to": "device_sink_1.audio"},
    ]
    voice = service.manager.profiles.create("Release synthetic voice", module_id=VOICE_MODULE)
    source = root / "synthetic-embedding.npy"
    np.save(source, np.ones(192, dtype=np.float32) / np.sqrt(np.float32(192)))
    service.manager.profiles.add_artifact(
        voice["profile_id"],
        VOICE_MODULE,
        "embedding",
        source,
        {"sample_rate": 16000},
        "release-synthetic-fixture",
    )
    source.unlink()
    source = root / "synthetic-public.json"
    source.write_text('{"release_fixture":true}', "utf-8")
    service.manager.assets.import_public(
        source,
        expected_sha256=digest_file(source),
        module_id=VOICE_MODULE,
        source_model_id="release-synthetic-fixture",
        license="Apache-2.0",
        source_url="https://example.invalid/synthetic-fixture",
        asset_format="json",
    )
    source.unlink()
    service.workspaces.save_preferences({"language": "en", "undo_limit": 25})
    return graph


def resource_hashes(service):
    paths = list((service.root / "profiles").rglob("*"))
    paths += list((service.root / "modules").glob("*/resources/**/*"))
    hashes = {p.relative_to(service.root).as_posix(): digest_file(p) for p in paths if p.is_file()}
    assert any(p.endswith(".npy") for p in hashes), "missing synthetic private resource"
    assert any(p.endswith("asset.json") for p in hashes), "missing synthetic public resource"
    return hashes


def check_state(service, *, upgraded):
    assert not service.startup_errors, service.startup_errors
    assert service.workspaces.get(service.active_profile)["name"] == "Release QA"
    assert service.graph_status()["state"] == "applied", service.graph_status()
    config = service.workspace()["configuration"]
    node = next(n for n in config["graph"]["nodes"] if n["id"] == "volume_1")
    expected = 2.0 if upgraded else 1.25
    table = service.presets.get(MODULE, node["preset_id"])
    assert table["settings"]["volume"] == expected
    assert service.manager.parameter_state("volume_1")["settings"]["volume"] == expected
    assert service.workspaces.preferences()["language"] == ("ja" if upgraded else "en")
    raw = json.loads(service.workspaces.path_for(service.active_profile).read_text("utf-8"))
    assert raw["processing_graph_schema"] == 1
    saved = next(n for n in raw["graph"]["nodes"] if n["id"] == "volume_1")
    assert "settings" not in saved and saved["preset_id"] == node["preset_id"]
    assert service.manager.store.main_path.name == "main.json"
    assert not (service.manager.store.state / "graphs").exists()
    if upgraded:
        assert service.themes.selected()["id"] == "obmic-day"
    return config["graph"]


def smoke(root, phase):
    package = Path(obliviousmic.__file__).resolve()
    assert sys.flags.isolated and sys.prefix != sys.base_prefix
    assert package.is_relative_to(Path(sys.prefix).resolve()), "imported source instead of wheel"
    assert root.is_relative_to(Path.cwd())
    assert not root.exists() if phase == "initial" else root.is_dir()
    service = WebService(root)
    server = None
    thread = None
    listener = None
    checks = []
    try:
        assert not service.startup_errors, service.startup_errors
        if phase == "initial":
            default = service.workspace()["configuration"]["graph"]
            assert [n["type"] for n in default["nodes"]] == ["core.capture", "core.device_sink"]
            graph = fixtures(service, root)
        else:
            graph = check_state(service, upgraded=phase == "restart")
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(128)
        port = listener.getsockname()[1]
        token = ACCESS_TOKEN if phase in {"restart", "restore"} else None
        server = uvicorn.Server(
            uvicorn.Config(
                create_app(service, token=token),
                host="127.0.0.1",
                port=port,
                log_level="error",
            )
        )
        thread = threading.Thread(target=lambda: server.run(sockets=[listener]), daemon=True)
        thread.start()
        deadline = time.monotonic() + 20
        while not server.started:
            assert thread.is_alive() and time.monotonic() < deadline, "HTTP startup failed"
            time.sleep(0.05)
        client = Client(port, token)
        html = client.request("/").decode("utf-8")
        assets = re.findall(r'"(/assets/[^" ]+)"', html)
        assert len(assets) == 2
        for asset in assets:
            assert client.request(asset)
        assert b"MIT License" in client.request("/THIRD_PARTY_LICENSES.txt")
        assert client.request("/api/v1/modules")
        assert client.request("/api/v1/themes")
        headers = {"Authorization": "Bearer " + token} if token else None
        with connect(
            f"ws://127.0.0.1:{port}/ws/v1/events",
            additional_headers=headers,
            open_timeout=10,
        ) as ws:
            assert json.loads(ws.recv(timeout=10))
        checks.append("http_ui_assets_websocket")
        if token:
            try:
                client.request("/api/v1/workspace", authenticate=False)
            except urllib.error.HTTPError as error:
                assert error.code == 401
            else:
                raise AssertionError("API accepted missing access token")
            checks.append("optional_token_rejects_unauthorized_api")
        if phase in {"upgrade", "reupgrade"}:
            node = next(n for n in graph["nodes"] if n["id"] == "volume_1")
            table = service.presets.get(MODULE, node["preset_id"])
            settings = {**table["settings"], "volume": 2.0}
            service.presets.update(
                MODULE,
                node["preset_id"],
                {"settings": settings},
                table["revision"],
            )
            service.workspaces.save_preferences({"language": "ja"})
            theme = next(t for t in service.themes.records() if t["id"] == "obmic-day")
            service.themes.select(theme["id"], theme["version"])
            graph = service.workspace()["configuration"]["graph"]
        if phase != "restart":
            client.apply(service, graph)
        check_state(service, upgraded=phase in {"upgrade", "reupgrade", "restart"})
        checks.append("named_graph_parameter_table_and_main_restored")
        # Saved but invalid preview must not replace the applied main.
        main_hash = digest_file(service.manager.store.main_path)
        revision = service.manager.revision
        invalid = copy.deepcopy(graph)
        invalid["edges"] = []
        current = service.workspace()["configuration"]
        client.request(
            "/api/v1/workspace/configuration",
            {
                "change": {"graph": invalid},
                "expected_revision": current["revision"],
            },
            method="PUT",
        )
        assert service.manager.revision == revision
        assert digest_file(service.manager.store.main_path) == main_hash
        client.apply(service, invalid, success=False)
        assert service.manager.revision == revision
        assert digest_file(service.manager.store.main_path) == main_hash
        assert service.workspace()["configuration"]["graph"]["edges"] == []
        client.apply(service, graph)
        checks.append("save_preview_and_failed_apply_preserve_main")
        return {
            "ok": True,
            "phase": phase,
            "version": obliviousmic.__version__,
            "checks": checks,
            "resource_hashes": resource_hashes(service),
            "graph_state": service.graph_status()["state"],
        }
    finally:
        if server:
            server.should_exit = True
        if thread:
            thread.join(timeout=20)
            assert not thread.is_alive(), "HTTP shutdown timeout"
        if listener:
            listener.close()
        service.close()


if __name__ == "__main__":
    folder, stage = sys.argv[1:3]
    assert stage in {"initial", "upgrade", "restart", "restore", "reupgrade"}
    print(json.dumps(smoke(Path(folder).resolve(), stage)))

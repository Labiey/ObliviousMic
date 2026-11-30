import importlib
import json
import zipfile
from unittest.mock import patch

import pytest

from obliviousmic.__main__ import builtin_registry
from obliviousmic.jobs import JobManager
from obliviousmic.plugin_manager import PluginManager
from obliviousmic.sdk import ModuleRegistry
from obliviousmic.web.service import WebService
from tests.graph.test_transactions import graph
from tests.web.test_api import bundle, wait, wav


def test_offline_job_and_downloads_survive_server_restart(tmp_path):
    service = WebService(tmp_path)
    path = tmp_path / "input.wav"
    path.write_bytes(wav())
    # This is the server's synthetic upload copy, not a user's source file.
    file_id = service.register_upload(path)
    complete = wait(service, service.offline(file_id, graph()))
    assert complete["state"] == "completed"
    output_id = complete["result"]["output_id"]
    service.close()
    recovered = WebService(tmp_path)
    assert recovered.jobs.get(complete["job_id"])["state"] == "completed"
    assert recovered.downloads[output_id].is_file()
    assert recovered.downloads[output_id + "-report"].is_file()
    recovered.close()
    folder = tmp_path / "state/job-records"
    (folder / "interrupted.json").write_text(
        json.dumps({"job_id": "interrupted", "state": "running", "committed": False})
    )
    manager = JobManager(root=tmp_path)
    assert manager.get("interrupted")["error"] == "ServerRestarted"
    manager.close()


def test_plugin_index_failure_restores_registry_and_bundle(tmp_path):
    plugins = PluginManager(tmp_path / "data", ModuleRegistry())
    plugins.install(bundle(tmp_path / "a.zip"), trusted=True)
    before = plugins.discover()
    with patch("obliviousmic.plugin_manager.atomic_json", side_effect=OSError("disk full")):
        with pytest.raises(OSError):
            plugins.install(bundle(tmp_path / "b.zip", "2.0.0"), trusted=True)
        assert plugins.discover() == before
        assert plugins.registry.get("example.gain").manifest.document["module_version"] == "1.0.0"
        with pytest.raises(OSError):
            plugins.uninstall("example.gain")
        assert (plugins.folder / "example.gain/1.0.0/runtime.py").exists()
        assert plugins.discover() == before


def test_bundle_namespaces_and_builtin_entrypoints(tmp_path):
    def install(root, value):
        archive = bundle(tmp_path / (str(value) + ".zip"))
        with zipfile.ZipFile(archive) as source:
            contents = {n: source.read(n) for n in source.namelist()}
        contents["runtime.py"] = contents["runtime.py"].replace(
            b'return {"value": args["value"]}', f'return {{"value": {value}}}'.encode()
        )
        with zipfile.ZipFile(archive, "w") as output:
            for name, data in contents.items():
                output.writestr(name, data)
        registry = ModuleRegistry()
        manager = PluginManager(root, registry)
        manager.install(archive, trusted=True)
        return registry.get("example.gain").actions[0].handler(None, {"value": 0})["value"]

    assert install(tmp_path / "one", 1) == 1
    assert install(tmp_path / "two", 2) == 2
    for document in builtin_registry().describe():
        module, name = document["runtime"]["entrypoint"].split(":")
        assert getattr(importlib.import_module(module), name)().describe() == document

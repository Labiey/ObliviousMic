from types import SimpleNamespace
from unittest.mock import patch

import pytest

from obliviousmic.web.service import WebService
from obliviousmic.workspaces import ConfigurationConflict
from tests.graph.test_transactions import graph
from tests.web.test_api import client, login, wait


def test_complete_configuration_and_lkg_are_isolated_per_profile_and_restore(tmp_path):
    service = WebService(tmp_path)
    a, b = (service.create_workspace(name)["profile_id"] for name in ("A", "B"))
    assert service.workspaces.path_for(a) != service.workspaces.path_for(b)
    service.activate_profile(a)
    saved = service.save_configuration(
        {
            "graph": graph(config={"target_lufs": -24}),
        },
        0,
    )
    assert saved["revision"] == 1
    complete = wait(service, service.graph_transaction(saved["graph"], 0, "warm"))
    assert complete["result"]["state"] == "COMMITTED"
    service.activate_profile(b)
    assert service.manager.revision == 0 and service.manager.active.report()["state"] == "safe"
    assert "module_settings" not in service.workspace()["configuration"]
    before = service.workspace()["configuration"]
    with patch("obliviousmic.graph_store.atomic_json", side_effect=OSError("disk full")):
        with pytest.raises(OSError):
            service.save_configuration({"graph": graph(config={"target_lufs": -30})}, 0)
    assert service.workspace()["configuration"] == before
    service.activate_profile(a)
    assert service.manager.revision == 1
    assert service.manager.snapshot_definition()["nodes"][1]["settings"]["target_lufs"] == -24
    service.close()
    restored = WebService(tmp_path)
    assert restored.active_profile == a and restored.manager.revision == 1
    assert "module_settings" not in restored.workspace()["configuration"]
    assert any(
        p["settings"]["target_lufs"] == -24
        for p in restored.presets.list("org.obliviousmic.loudness")
    )
    restored.close()


def test_switch_checks_running_jobs_and_stale_workspace_cas(tmp_path):
    service = WebService(tmp_path)
    a = service.create_workspace("A")["profile_id"]
    b = service.create_workspace("B")["profile_id"]
    service.activate_profile(a)
    service.devices = SimpleNamespace(state="running", stop=lambda: None)
    with pytest.raises(ValueError, match="stop devices"):
        service.activate_profile(b)
    service.devices = None
    with patch.object(service.jobs, "list", return_value=[{"state": "running"}]):
        with pytest.raises(ValueError, match="job"):
            service.activate_profile(b)
    service.save_configuration({}, 0)
    with pytest.raises(ConfigurationConflict):
        service.save_configuration({}, 0)
    service.activate_profile(b)
    with pytest.raises(ConfigurationConflict, match="workspace_changed"):
        service.graph_transaction(graph(), 0, "warm", a)
    with patch("obliviousmic.workspaces.atomic_json", side_effect=OSError("disk")):
        with pytest.raises(OSError):
            service.activate_profile(a)
    assert service.active_profile == b and not service.manager.closed
    service.close()


def test_preferences_languages_and_workspace_api_survive_restart(tmp_path):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        a = c.post("/api/v1/workspaces", json={"name": "A"}).json()["profile_id"]
        assert c.post("/api/v1/workspace/activate", json={"profile_id": a}).status_code == 200
        c.headers["X-Workspace-Id"] = a
        config = c.get("/api/v1/workspace").json()["configuration"]
        saved = c.put(
            "/api/v1/workspace/configuration",
            json={"change": {"graph": graph()}, "expected_revision": config["revision"]},
        )
        assert saved.status_code == 200
        assert (
            c.put(
                "/api/v1/workspace/configuration",
                json={"change": {"graph": graph()}, "expected_revision": 0},
            ).status_code
            == 409
        )
        c.headers["X-Workspace-Id"] = "stale"
        assert (
            c.post(
                "/api/v1/graphs/main/transactions", json={"graph": graph(), "expected_revision": 0}
            ).status_code
            == 409
        )
        assert c.get("/api/v1/workspace").status_code == 200
        assert (
            c.put("/api/v1/preferences", json={"language": "en", "undo_limit": 50}).status_code
            == 200
        )
        assert c.put("/api/v1/preferences", json={"undo_limit": 0}).status_code == 400
        assert c.put("/api/v1/preferences", json={"language": "unsupported"}).status_code == 400
        system = c.get("/api/v1/system").json()
        assert system["version"] and system["os"] and system["module_api"] == "1.0"
    restored = WebService(tmp_path)
    assert restored.active_profile == a
    assert restored.workspaces.preferences() == {
        "language": "en",
        "undo_limit": 50,
        "show_all_devices": False,
        "search_page_size": 20,
        "log_retention": 20,
    }
    restored.close()


def test_device_list_preference_requires_current_settings_and_persists(tmp_path):
    service = WebService(tmp_path)
    path = service.workspaces.preferences_path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"language":"ja","undo_limit":25}', encoding="utf-8")
    with client(service) as c:
        login(c)
        assert c.get("/api/v1/preferences").status_code == 400
        path.unlink()
        assert c.get("/api/v1/preferences").json()["show_all_devices"] is False
        path.write_text(
            '{"language":"ja","undo_limit":25,"show_all_devices":false,"search_page_size":20}',
            encoding="utf-8",
        )
        previous = c.get("/api/v1/preferences").json()
        assert previous["language"] == "ja" and previous["log_retention"] == 20
        for value in (1, "true", None):
            assert c.put("/api/v1/preferences", json={"show_all_devices": value}).status_code == 400
        result = c.put(
            "/api/v1/preferences",
            json={"show_all_devices": True, "language": "ja", "undo_limit": 25},
        )
        assert result.status_code == 200
        assert result.json() == {
            "language": "ja",
            "undo_limit": 25,
            "show_all_devices": True,
            "search_page_size": 20,
            "log_retention": 20,
        }
    restored = WebService(tmp_path)
    assert restored.workspaces.preferences()["show_all_devices"] is True
    restored.workspaces.save_preferences({"show_all_devices": False})
    assert restored.workspaces.preferences()["show_all_devices"] is False
    restored.close()


def test_inactive_default_workspace_protects_its_lkg_module_version(tmp_path):
    service = WebService(tmp_path)
    assert (
        wait(service, service.graph_transaction(graph(), 0, "warm"))["result"]["state"]
        == "COMMITTED"
    )
    pid = service.create_workspace("New empty workspace")["profile_id"]
    service.activate_profile(pid)
    assert service.manager.compiled is None
    assert service._in_use("org.obliviousmic.loudness", "1.0.0")
    assert not service._in_use("org.obliviousmic.loudness", "nonexistent")
    service.close()

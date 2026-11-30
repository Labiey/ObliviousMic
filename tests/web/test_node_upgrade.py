import copy
import json

import pytest
from fastapi.testclient import TestClient

from obliviousmic.sdk import Manifest, ModuleRegistration
from obliviousmic.sdk.declaration import audio, manifest, parameter, settings
from obliviousmic.web.api import create_app
from obliviousmic.web.service import WebService

MID = "example.speech"


@pytest.fixture
def setup(tmp_path):
    service = WebService(tmp_path)
    for version in ["1.1.1", "1.2.0"]:
        document = manifest(MID, [audio()], [audio()])
        document["module_version"] = version
        properties = {
            "provider": parameter("string", "azure", enum=["azure", "qwen"]),
            "pitch": parameter("number", 1, minimum=0.5, maximum=2),
            "api_key": parameter("string", "", secret=True),
        }
        if version == "1.1.1":
            properties["provider"]["enum"].append("gpt_sovits")
        else:
            properties["rate"] = parameter("number", 1, minimum=0.5, maximum=2)
        service.registry.register(
            ModuleRegistration(Manifest(document), settings(properties), lambda: None)
        )
    created = service.presets.create(
        MID, "Azure", {"pitch": 1.35, "api_key": "fixture-private-key"}, "1.1.1"
    )
    table = service.presets.get(MID, created["preset_id"], "1.1.1", private=True)
    with TestClient(
        create_app(service, token="fixture"),
        base_url="http://127.0.0.1",
        client=("127.0.0.1", 50000),
    ) as client:
        yield service, client, table
    service.close()


def upgrade(client, table, **extra):
    return client.post(
        f"/api/v1/modules/{MID}/presets/{table['preset_id']}/upgrade",
        json={"version": "1.2.0", "expected_revision": table["revision"], **extra},
    )


def test_node_upgrade_forks_current_table_preserving_values_and_credentials(setup):
    service, client, table = setup
    path = service.presets._path(MID, table["preset_id"])
    before = path.read_bytes()
    workspace = copy.deepcopy(service.workspace())
    assert upgrade(client, table).status_code == 401
    client.headers["Authorization"] = "Bearer fixture"
    assert (
        client.get(f"/api/v1/modules/{MID}/presets/{table['preset_id']}?version=1.2.0").status_code
        == 200
    )
    response = upgrade(client, table)
    assert response.status_code == 200
    migrated = response.json()
    assert migrated["preset_id"] != table["preset_id"]
    assert migrated["module_version"] == "1.2.0"
    assert migrated["name"] == "Azure · v1.2.0"
    assert migrated["settings"] == {
        "provider": "azure",
        "pitch": 1.35,
        "rate": 1,
        "api_key": "fixture-private-key",
    }
    assert migrated["compatible"] and migrated["table_schema"] == 2
    assert path.read_bytes() == before
    assert service.workspace() == workspace  # No implicit apply or other graph edits.
    assert service.presets.get(MID, table["preset_id"], "1.1.1", private=True) == table
    public = client.get(f"/api/v1/modules/{MID}/presets/{migrated['preset_id']}").json()
    assert "fixture-private-key" not in json.dumps(public)
    saved = json.loads(service.presets._path(MID, migrated["preset_id"]).read_text("utf-8"))
    assert "api_key" not in saved["settings"]
    assert saved["private_settings"] == {"api_key": "fixture-private-key"}
    # The upgraded node can be saved and resolved under its new pin; the old
    # version still resolves its own unchanged table.
    definition = {
        **workspace["configuration"]["graph"],
        "nodes": [
            {
                "id": "speech",
                "type": MID,
                "module_version": "1.2.0",
                "preset_id": migrated["preset_id"],
                "settings": migrated["settings"],
            }
        ],
        "edges": [],
    }
    resolved = service.presets.resolve_graph(definition)
    assert resolved["nodes"][0]["settings"] == migrated["settings"]
    payload = {"revision": migrated["revision"], "version": "1.2.0"}
    service.parameter_links.update(
        MID,
        migrated["preset_id"],
        {"settings": {**migrated["settings"], "pitch": 1.5}},
        payload["revision"],
        payload["version"],
    )
    assert service.presets.get(MID, migrated["preset_id"])["settings"]["pitch"] == 1.5
    assert path.read_bytes() == before


def test_upgrade_consumes_draft_values_but_keeps_existing_private_key_and_unique_names(setup):
    service, client, table = setup
    client.headers["Authorization"] = "Bearer fixture"
    first = upgrade(client, table, settings={"pitch": 1.75, "api_key": ""})
    assert first.status_code == 200
    assert first.json()["settings"]["pitch"] == 1.75
    assert first.json()["settings"]["api_key"] == "fixture-private-key"
    second = upgrade(client, table)
    assert second.status_code == 200
    assert second.json()["name"] == "Azure · v1.2.0 (2)"
    assert second.json()["settings"]["pitch"] == 1.35
    assert service.presets.get(MID, table["preset_id"], "1.1.1")["settings"]["pitch"] == 1.35


@pytest.mark.parametrize(
    "change, status",
    [
        ({"settings": {"provider": "gpt_sovits"}}, 400),
        ({"settings": {"local_endpoint": "retired"}}, 400),
        ({"settings": {"pitch": 9}}, 400),
        ({"settings": {"api_key": 99}}, 400),
        ({"settings": []}, 400),
        ({"expected_revision": 99}, 409),
        ({"version": "9.9.9"}, 400),
    ],
)
def test_failed_upgrade_does_not_write_or_silently_reset_invalid_values(setup, change, status):
    service, client, table = setup
    client.headers["Authorization"] = "Bearer fixture"
    before = {str(p): p.read_bytes() for p in service.presets.directory.glob("*/presets/*.json")}
    response = upgrade(client, table, **change)
    assert response.status_code == status
    if "settings" in change and isinstance(change["settings"], dict):
        assert response.json()["error"] == "preset_upgrade_incompatible"
    assert "fixture-private-key" not in response.text
    assert {
        str(p): p.read_bytes() for p in service.presets.directory.glob("*/presets/*.json")
    } == before

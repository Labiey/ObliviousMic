from obliviousmic.plugins.declaration import parameter, settings
from obliviousmic.reporting import export_report
from obliviousmic.sdk import Manifest, ModuleRegistration, ModuleRegistry
from tests.helpers import Identity, declaration


def test_report_redacts_private_settings_without_mutating_graph_or_hash():
    registry = ModuleRegistry()
    manifest = declaration("test.private")
    registry.register(
        ModuleRegistration(
            Manifest(manifest),
            settings(
                {
                    "token": parameter("string", "", secret=True),
                    "path": parameter("string", "", private=True),
                    "gain": parameter("number", 1),
                }
            ),
            lambda: Identity(manifest),
        )
    )
    config = {"token": "synthetic-secret", "path": "synthetic-path", "gain": 1}
    report = {
        "graph_snapshot": {"nodes": [{"id": "p", "type": "test.private", "settings": config}]},
        "compiled_graph": {"hash": "a" * 64, "modules": [{"instance_id": "p", "settings": config}]},
    }
    result = export_report(report, registry)
    assert result["private_settings_redacted"]
    assert result["graph_snapshot"]["nodes"][0]["settings"] == {
        "token": "<secret>",
        "path": "<private>",
        "gain": 1,
    }
    assert result["compiled_graph"]["modules"][0]["settings"]["token"] == "<secret>"
    assert result["compiled_graph"]["hash"] == report["compiled_graph"]["hash"]
    assert config["token"] == "synthetic-secret"

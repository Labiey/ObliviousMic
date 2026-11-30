"""Processing exports retain reproducibility hashes without private paths/secrets."""

import copy

from .graph.endpoints import ENDPOINT_TYPES


def export_report(report, registry):
    result = copy.deepcopy(report)
    declarations = {}
    for node in result["graph_snapshot"]["nodes"]:
        if node["type"] in ENDPOINT_TYPES:
            continue
        registration = registry.get(node["type"], node.get("module_version"))
        declarations[node["id"]] = registration.settings_schema.get("properties", {})

    redacted = False

    def settings(node_id, values):
        nonlocal redacted
        for key, prop in declarations.get(node_id, {}).items():
            if key in values and (prop.get("secret") or prop.get("private")):
                values[key] = "<secret>" if prop.get("secret") else "<private>"
                redacted = True

    for node in result["graph_snapshot"]["nodes"]:
        settings(node["id"], node.get("settings", {}))
    for field in ("compiled_graph", "runtime"):
        for node in result.get(field, {}).get("modules", []):
            settings(node["instance_id"], node.get("settings", {}))
    if redacted:
        result["private_settings_redacted"] = True
    return result

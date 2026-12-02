"""Read, switch and save parameters for a running endpoint session."""

from obliviousmic.transactions import adapters
from obliviousmic.workspaces import ConfigurationConflict


def require_session(service, session_id=None):
    host = service.endpoint_devices
    if (
        host is None
        or host.state != "running"
        or not host.session_id
        or host.stop_event.is_set()
        or host.session_runtime is not service.manager.active
        or (session_id is not None and session_id != host.session_id)
    ):
        raise ConfigurationConflict("live_workbench_session_changed")
    if service.manager.pending or service.manager.verifying:
        raise ValueError("live_parameters_graph_switching")
    return host.session_id


def _matches_node(service, node, running):
    module_id = running.manifest.module_id
    version = running.manifest.document["module_version"]
    if not node or node["type"] != module_id:
        return False
    try:
        registration = service.registry.get(module_id, node.get("module_version"))
    except ValueError:
        return False
    return registration.manifest.document["module_version"] == version


def _save_target(service, node, running, preset_id):
    if not _matches_node(service, node, running) or node.get("preset_id") != preset_id:
        return None, {}
    if not preset_id:
        return {"kind": "graph"}, node.get("settings", {})
    try:
        table = service.presets.get(
            running.manifest.module_id,
            preset_id,
            running.manifest.document["module_version"],
            private=True,
        )
    except (KeyError, ValueError):
        return None, {}
    return {
        "kind": "preset",
        "preset_id": preset_id,
        "name": table["name"],
        "revision": table["revision"],
    }, table["settings"]


def _preview_nodes(configuration, graph_id):
    graph = configuration["graph"]
    return {n["id"]: n for n in graph["nodes"]} if graph["graph_id"] == graph_id else {}


def _unsaved_secrets(properties, settings, saved):
    return [
        key
        for key, prop in properties.items()
        if prop.get("secret")
        and settings.get(key, prop.get("default")) != saved.get(key, prop.get("default"))
    ]


def _supports_preset_selection(target, properties):
    return target.manifest.module_id == "org.obliviousmic.tts" and "provider" in properties


def _matches_prepared_settings(target, settings):
    return all(
        prop["apply_policy"] == "hot" or settings.get(key) == target.settings.get(key)
        for key, prop in target.registration.settings_schema["properties"].items()
    )


def _preset_option(target, table, properties):
    settings = table.get("settings", {})
    compatible = table.get("compatible", False)
    return {
        "preset_id": table["preset_id"],
        "name": table["name"],
        "revision": table["revision"],
        "compatible": compatible,
        "switchable": compatible and _matches_prepared_settings(target, settings),
        "settings": {
            key: settings[key]
            for key, prop in properties.items()
            if key in settings and not prop.get("secret")
        },
    }


def _selected_preset(service, target, item):
    if not isinstance(item["preset_id"], str) or not _supports_preset_selection(
        target, target.hot_settings_schema()
    ):
        raise ValueError("live_workbench_invalid_change")
    try:
        table = service.presets.get(
            target.manifest.module_id,
            item["preset_id"],
            target.manifest.document["module_version"],
            private=True,
        )
    except KeyError:
        raise ValueError("preset_link_unavailable") from None
    except ValueError:
        raise ValueError("preset_link_incompatible") from None
    revision = item.get("preset_revision")
    if type(revision) is not int or table["revision"] != revision:
        raise ConfigurationConflict("preset_revision_conflict")
    table["settings"] = target.registration.settings(table["settings"])
    if not _matches_prepared_settings(target, table["settings"]):
        raise ValueError("live_preset_requires_reprepare")
    return table


def snapshot(service):
    manager = service.manager
    with manager.lock:
        session_id = require_session(service)
        graph_id = manager.compiled.graph_id
        running = []
        for node_id, target in adapters(manager.active).items():
            properties = target.hot_settings_schema()
            if not properties:
                continue
            parameters = target.parameter_snapshot()
            change = manager.hot.get(target)
            preset_id = (
                (change and change.preset_id)
                or target.parameter_preset_id
                or manager.parameter_state(node_id)["preset_id"]
            )
            running.append(
                (
                    node_id,
                    target,
                    properties,
                    parameters,
                    preset_id,
                    manager.temporary_baselines.get(target),
                    manager.temporary_presets.get(target),
                )
            )
    configuration = service.workspaces.load(service.active_profile)
    preview = _preview_nodes(configuration, graph_id)
    nodes = []
    for node_id, target, properties, parameters, preset_id, baseline, temporary_preset in running:
        manifest = target.manifest.document
        schema = target.registration.settings_schema
        context_keys = {key for prop in properties.values() for key in prop.get("visible_when", {})}
        if any(prop.get("format") == "asset_id" for prop in properties.values()):
            context_keys.add("profile_id")
        settings = parameters.pop("settings")
        safe_settings = {
            key: value
            for key, value in settings.items()
            if (key in properties or key in context_keys)
            and not schema["properties"].get(key, {}).get("secret")
        }
        node = preview.get(node_id)
        saved_preset_id = node.get("preset_id") if node else None
        stored_target, saved = _save_target(service, node, target, saved_preset_id)
        save_target = stored_target if preset_id == saved_preset_id else None
        if stored_target is None:
            saved = settings if baseline is None else baseline
        selection = {}
        if _supports_preset_selection(target, properties):
            options = service.presets.list(manifest["module_id"], manifest["module_version"])
            selection = {
                "preset_selection": {
                    "options": [_preset_option(target, table, properties) for table in options],
                    "running_id": preset_id,
                    "temporary": temporary_preset,
                    **(
                        {"saved_id": node.get("preset_id")}
                        if _matches_node(service, node, target)
                        else {}
                    ),
                }
            }
        if temporary_preset is not None:
            baseline = temporary_preset["settings"]
        # A tab reload can still save temporary values accepted in this session.
        temporary = [
            key
            for key, value in safe_settings.items()
            if baseline is not None and key in properties and value != baseline.get(key)
        ]
        nodes.append(
            {
                **parameters,
                **selection,
                "id": node_id,
                "module_id": manifest["module_id"],
                "module_version": manifest["module_version"],
                "name": manifest.get("name"),
                "display_names": manifest.get("display_names"),
                "group": "speech"
                if any(
                    port["kind"] == "metadata"
                    for direction in ("inputs", "outputs")
                    for port in target.manifest.ports(direction).values()
                )
                else "audio",
                "settings_schema": {
                    "properties": properties,
                    "required": [key for key in schema.get("required", ()) if key in properties],
                },
                "settings": safe_settings,
                "saved_settings": {
                    key: saved.get(key, prop.get("default"))
                    for key, prop in properties.items()
                    if not prop.get("secret") and (key in saved or "default" in prop)
                },
                "save_target": save_target,
                "unsaved_secrets": _unsaved_secrets(properties, settings, saved),
                "temporary": temporary,
            }
        )
    return {
        "session_id": session_id,
        "graph_id": graph_id,
        "configuration_revision": configuration["revision"],
        "nodes": nodes,
    }


def check_change(target, change, *, allow_empty=False):
    if (
        not isinstance(change, dict)
        or (not change and not allow_empty)
        or not change.keys() <= target.hot_settings_schema().keys()
    ):
        raise ValueError("parameter requires reprepare/restart or is unknown")


def apply(service, node_id, payload):
    session_id = payload["session_id"]
    if not isinstance(session_id, str):
        raise ValueError("live_workbench_invalid_change")
    require_session(service, session_id)
    manager = service.manager
    target = manager._parameter_target(node_id)
    change = payload.get("change")
    select = "preset_id" in payload
    check_change(target, change, allow_empty=select)
    if select:
        table = _selected_preset(service, target, payload)
        hot = {
            key: table["settings"][key]
            for key in target.hot_settings_schema()
            if key in table["settings"]
        }
        change = {**hot, **change}
    manager.update_parameters(
        node_id, change, expected_revision=payload["expected_revision"], persist=False
    )
    if select:
        manager.temporary_presets[target] = _preset_option(
            target, table, target.hot_settings_schema()
        )


def save(service, payload):
    session_id = payload.get("session_id")
    changes = payload.get("changes")
    if not isinstance(session_id, str) or not isinstance(changes, list) or not changes:
        raise ValueError("live_workbench_invalid_change")
    manager = service.manager
    with manager.lock:
        require_session(service, session_id)
        graph_id = manager.compiled.graph_id
        targets = {}
        for item in changes:
            if not isinstance(item, dict) or not isinstance(item.get("node_id"), str):
                raise ValueError("live_workbench_invalid_change")
            node_id = item["node_id"]
            if node_id in targets:
                raise ValueError("live_workbench_invalid_change")
            target = manager._parameter_target(node_id)
            check_change(target, item.get("change"), allow_empty="preset_id" in item)
            change = manager.hot.get(target)
            preset_id = (change and change.preset_id) or manager.parameter_state(node_id)[
                "preset_id"
            ]
            targets[node_id] = (item, target, preset_id)

    configuration = service.workspaces.load(service.active_profile)
    if configuration["revision"] != payload.get("configuration_revision"):
        raise ConfigurationConflict("configuration_revision_conflict")
    preview = _preview_nodes(configuration, graph_id)
    updates = {}
    saved_presets = set()
    for node_id, (item, target, preset_id) in targets.items():
        node = preview.get(node_id)
        change = item["change"]
        if "preset_id" in item:
            if not _matches_node(service, node, target):
                raise ConfigurationConflict("live_workbench_save_target_changed")
            table = _selected_preset(service, target, item)
            preset_id, settings = table["preset_id"], table["settings"]
            node["preset_id"] = preset_id
            node.pop("settings", None)
            saved_presets.add(preset_id)
        else:
            save_target, settings = _save_target(service, node, target, preset_id)
            if save_target is None:
                raise ConfigurationConflict("live_workbench_save_target_changed")
            if preset_id and save_target["revision"] != item.get("preset_revision"):
                raise ConfigurationConflict("preset_revision_conflict")
        if not preset_id:
            node["settings"] = target.registration.settings({**settings, **change})
            continue
        if not change:
            continue
        saved_presets.add(preset_id)
        version = target.manifest.document["module_version"]
        update, patch = updates.setdefault(
            preset_id,
            (
                {
                    "module_id": node["type"],
                    "preset_id": preset_id,
                    "version": version,
                    "expected_revision": item["preset_revision"],
                    "settings": settings,
                },
                {},
            ),
        )
        if update["version"] != version or any(
            key in patch and patch[key] != value for key, value in change.items()
        ):
            raise ConfigurationConflict("live_workbench_shared_preset_conflict")
        patch.update(change)

    saved = service.save_configuration(
        {"graph": configuration["graph"]},
        configuration["revision"],
        preset_updates=[
            {**update, "settings": {**update["settings"], **patch}}
            for update, patch in updates.values()
        ],
    )
    stored_nodes = _preview_nodes(saved, graph_id)
    with manager.lock:
        unsaved_secrets = {
            node_id: _unsaved_secrets(
                target.hot_settings_schema(),
                target.parameter_snapshot()["settings"],
                node.get("settings", {}),
            )
            for node_id, target in adapters(manager.active).items()
            if (node := stored_nodes.get(node_id)) and _matches_node(service, node, target)
        }
    return {
        "configuration": saved,
        "unsaved_secrets": unsaved_secrets,
        "saved_presets": [
            record
            for record in service.parameter_links.linked_records(saved)
            if record["preset_id"] in saved_presets
        ],
    }

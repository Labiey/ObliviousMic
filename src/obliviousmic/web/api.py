"""Loopback API with optional token auth; files use upload/job IDs, never arbitrary paths."""

import asyncio
import hmac
import html
import json
import logging
import platform
import sys
import uuid
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from urllib.parse import urlparse

from fastapi import FastAPI, File, Form, Request, UploadFile, WebSocket
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.websockets import WebSocketDisconnect

from obliviousmic import __version__
from obliviousmic.device_identity import validate_bindings
from obliviousmic.devices import DeviceHost
from obliviousmic.diagnostics import prune_logs, record
from obliviousmic.discovery.github import CatalogUnavailable
from obliviousmic.graph.execution import compile_graph
from obliviousmic.package_declaration import DECLARATIONS, package_kind, validate_declaration
from obliviousmic.sdk.errors import PublicModuleError
from obliviousmic.storage import contained
from obliviousmic.workspaces import LANGUAGES, ConfigurationConflict

from . import live_parameters
from .health import add_health_routes
from .service import WebService

LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def create_app(service=None, *, token=None, root=None, static_directory=None, allowed_origins=()):
    if token is not None and (
        not isinstance(token, str)
        or not token
        or not token.isascii()
        or any(ord(c) < 33 or ord(c) > 126 for c in token)
    ):
        raise ValueError("access token must be nonempty printable ASCII without spaces")
    service = service or WebService(root)
    for origin in allowed_origins:
        if urlparse(origin).hostname not in LOOPBACK:
            raise ValueError("only loopback dev origins allowed")

    @asynccontextmanager
    async def lifespan(_):
        yield
        await asyncio.to_thread(service.close)

    app = FastAPI(
        title="ObliviousMic", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan
    )
    app.state.service = service
    app.state.access_token = token

    def authorized(headers, cookies):
        if token is None:
            return True
        supplied = headers.get("authorization", "")
        value = supplied[7:] if supplied.startswith("Bearer ") else cookies.get("obmic_session", "")
        return hmac.compare_digest(value.encode("utf-8"), token.encode("ascii"))

    def valid_origin(origin, host):
        if not origin:
            return True
        parsed = urlparse(origin)
        return origin in allowed_origins or (
            parsed.hostname in LOOPBACK
            and parsed.netloc == host
            and parsed.scheme in {"http", "https"}
        )

    @app.middleware("http")
    async def security(request: Request, call_next):
        if request.url.hostname not in LOOPBACK or not valid_origin(
            request.headers.get("origin"), request.headers.get("host")
        ):
            return JSONResponse({"error": "origin_or_host_rejected"}, status_code=403)
        if request.url.path.startswith("/api/") and not authorized(
            request.headers, request.cookies
        ):
            return JSONResponse({"error": "authentication_required"}, status_code=401)
        scoped = (
            request.url.path.startswith(
                ("/api/v1/graphs/", "/api/v1/nodes/", "/api/v1/devices/", "/api/v1/workspace/")
            )
            or "/actions/" in request.url.path
        )
        if scoped and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            try:
                service.expect_workspace(request.headers.get("X-Workspace-Id"))
            except ConfigurationConflict as exc:
                return JSONResponse({"error": str(exc)}, status_code=409)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = (
            "no-store"
            if request.url.path.startswith("/api/") or request.url.path == "/appearance.css"
            else "no-cache"
        )
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; sandbox"
            if request.url.path.startswith("/api/v1/themes/")
            and response.headers.get("content-type", "").startswith("image/svg+xml")
            else "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'"
        )
        return response

    @app.exception_handler(ValueError)
    async def invalid(_, exc):
        return JSONResponse({"error": str(exc)}, status_code=400)

    @app.exception_handler(CatalogUnavailable)
    async def catalog_unavailable(_, exc):
        return JSONResponse({"error": exc.code, "retry_after": exc.retry_after}, status_code=503)

    @app.exception_handler(ConfigurationConflict)
    async def workspace_conflict(_, exc):
        return JSONResponse({"error": str(exc)}, status_code=409)

    @app.exception_handler(KeyError)
    async def missing(_, exc):
        return JSONResponse({"error": "requested_record_not_found"}, status_code=404)

    @app.exception_handler(FileExistsError)
    async def conflict(_, exc):
        return JSONResponse({"error": "already_exists"}, status_code=409)

    @app.post("/api/session")
    def login(request: Request):
        response = JSONResponse({"authenticated": True})
        if token is not None:
            response.set_cookie(
                "obmic_session", token, httponly=True, samesite="strict", secure=False, path="/"
            )
        else:
            response.delete_cookie("obmic_session")
        return response

    @app.delete("/api/session")
    def logout():
        response = JSONResponse({"authenticated": False})
        response.delete_cookie("obmic_session")
        return response

    @app.post("/api/v1/hotkey-recordings")
    def start_hotkey_recording():
        return service.hotkey_recordings.start()

    @app.get("/api/v1/hotkey-recordings/{identifier}")
    def hotkey_recording_status(identifier: str):
        return service.hotkey_recordings.report(identifier)

    @app.post("/api/v1/hotkey-recordings/{identifier}/reset")
    def reset_hotkey_recording(identifier: str):
        return service.hotkey_recordings.reset(identifier)

    @app.post("/api/v1/hotkey-recordings/{identifier}/cancel")
    def cancel_hotkey_recording(identifier: str):
        return service.hotkey_recordings.cancel(identifier)

    def soundboard_locked():
        host = service.endpoint_devices
        return bool(
            service.manager.compiled
            and (
                host
                and host.state in {"starting", "running", "stopping"}
                or any(
                    job["kind"] in {"endpoint_device_start", "endpoint_device_stop"}
                    and job["state"] in {"queued", "running"}
                    for job in service.jobs.list()
                )
            )
            and any(
                n["type"] == "core.soundboard" for n in service.manager.compiled.definition["nodes"]
            )
        )

    @app.get("/api/v1/soundboard")
    def soundboard_library():
        return {**service.soundboard.load(), "locked": soundboard_locked()}

    @app.put("/api/v1/soundboard")
    def save_soundboard(payload: dict):
        with service.control_lock:
            if soundboard_locked():
                raise ValueError("soundboard_stop_before_edit")
            if (
                not {"entries", "revision"}
                <= set(payload)
                <= {"entries", "revision", "overlap", "fade_ms"}
            ):
                raise ValueError("soundboard_entries_invalid")
            return {
                **service.soundboard.save(
                    payload["entries"],
                    payload["revision"],
                    overlap=payload.get("overlap", False),
                    fade_ms=payload.get("fade_ms", 0),
                ),
                "locked": False,
            }

    @app.post("/api/v1/soundboard/pick-audio")
    def pick_soundboard_audio():
        return service.soundboard_picker.pick()

    @app.get("/api/v1/modules")
    def modules():
        catalog = service.catalog()
        return {"modules": catalog, "installed_packages": service.module_packages(catalog)}

    @app.get("/api/v1/themes")
    def themes():
        return service.themes.list()

    @app.post("/api/v1/themes")
    async def install_theme(file: UploadFile):
        import io

        data = await file.read(8 * 1024 * 1024 + 1)
        if len(data) > 8 * 1024 * 1024:
            raise ValueError("theme archive exceeds size limit")
        return await asyncio.to_thread(service.themes.install, io.BytesIO(data))

    @app.put("/api/v1/themes/selected")
    def select_theme(payload: dict):
        return service.themes.select(payload["id"], payload["version"])

    @app.post("/api/v1/themes/unlock-masquerade")
    def unlock_masquerade():
        return service.themes.unlock_masquerade()

    @app.delete("/api/v1/themes/{theme_id}/{version}")
    def delete_theme(theme_id: str, version: str):
        return service.themes.uninstall(theme_id, version)

    @app.get("/api/v1/themes/{theme_id}/{version}/settings")
    def theme_settings(theme_id: str, version: str):
        return service.themes.configuration(theme_id, version)

    @app.put("/api/v1/themes/{theme_id}/{version}/settings")
    def save_theme_settings(theme_id: str, version: str, payload: dict):
        if set(payload) != {"values", "expected_revision"}:
            raise ValueError("theme_setting_invalid")
        return service.themes.save_settings(
            theme_id, version, payload["values"], payload["expected_revision"]
        )

    @app.post("/api/v1/themes/{theme_id}/{version}/preview")
    def preview_theme_settings(theme_id: str, version: str, payload: dict):
        if set(payload) != {"values"}:
            raise ValueError("theme_setting_invalid")
        return {"css": service.themes.preview_css(theme_id, version, payload["values"])}

    @app.get("/api/v1/themes/{theme_id}/{version}/{asset:path}")
    def theme_file(theme_id: str, version: str, asset: str):
        if asset == "served.css":
            return Response(service.themes.stylesheet(theme_id, version), media_type="text/css")
        return FileResponse(service.themes.path(theme_id, version, asset))

    @app.get("/api/v1/workspace")
    def workspace():
        return service.workspace()

    @app.get("/api/v1/processing-graphs")
    def processing_graphs():
        return {"graphs": service.workspaces.list(), "active_id": service.active_profile}

    @app.post("/api/v1/processing-graphs")
    def create_processing_graph(payload: dict):
        return service.create_workspace(payload["name"])

    @app.get("/api/v1/processing-graphs/status")
    def processing_graph_status():
        return service.graph_status()

    @app.patch("/api/v1/processing-graphs/{key}")
    def rename_processing_graph(key: str, payload: dict):
        with service.control_lock:
            pid = None if key == "default" else key
            graph = service.workspaces.rename(pid, payload["name"])
            if pid == service.active_profile:
                service.manager.graph_name = graph["name"]
            return graph

    @app.post("/api/v1/processing-graphs/{key}/copy")
    def copy_processing_graph(key: str):
        return service.duplicate_graph(None if key == "default" else key)

    @app.delete("/api/v1/processing-graphs/{key}")
    def delete_processing_graph(key: str):
        with service.control_lock:
            return service.workspaces.delete(None if key == "default" else key)

    @app.post("/api/v1/processing-graphs/save-apply")
    def save_apply_processing_graph(request: Request, payload: dict):
        return service.save_apply_graph(
            payload["change"],
            payload["expected_revision"],
            payload["runtime_revision"],
            payload.get("policy", "warm"),
            payload.get("preset_updates", []),
            request.headers.get("X-Workspace-Id"),
        )

    @app.get("/api/v1/module-catalog")
    def official_catalog():
        return service.official.read()

    @app.post("/api/v1/packages/search")
    def search_packages(payload: dict):
        if "cursor" in payload:
            if set(payload) != {"cursor"} or not isinstance(payload["cursor"], str):
                raise ValueError("invalid package search cursor")
            return service.package_search.page(payload["cursor"])
        if (
            set(payload) - {"query", "kind", "refresh", "local_first"}
            or type(payload.get("refresh", False)) is not bool
            or type(payload.get("local_first", False)) is not bool
        ):
            raise ValueError("invalid package search")
        return service.package_search.start(
            payload.get("query", ""),
            payload.get("kind", "module"),
            service.workspaces.preferences()["search_page_size"],
            refresh=payload.get("refresh", False),
            local_first=payload.get("local_first", False),
        )

    @app.post("/api/v1/packages/install")
    def install_package(payload: dict):
        if "selection_id" in payload:
            selection = service.package_search.selection(payload["selection_id"])
            return service.jobs.submit(
                "package_install",
                lambda job: service.package_installer.install(
                    payload["selection_id"], job, trusted=payload.get("trusted", False)
                ),
                target={key: selection[key] for key in ("package_type", "package_id", "version")},
            )
        source = service.upload_path(payload["file_id"])
        with zipfile.ZipFile(source) as archive:
            kind = package_kind(archive.namelist())
            name = DECLARATIONS[kind]
            if archive.getinfo(name).file_size > 1024 * 1024:
                raise ValueError("package declaration exceeds size limit")
            declaration = validate_declaration(json.loads(archive.read(name)), kind)
        target = {
            "package_type": kind,
            "package_id": declaration["module_id" if kind == "module" else "id"],
            "version": declaration["module_version" if kind == "module" else "version"],
            "upload_id": payload["file_id"],
        }

        def operation(job):
            try:
                if kind == "theme":
                    return job.commit(lambda: service.themes.install(source))
                return service.official.install_local(
                    source, job, trusted=payload.get("trusted", False)
                )
            finally:
                service.release_upload(payload["file_id"])

        job = service.jobs.submit("package_install", operation, target=target)
        # A duplicate request reuses the first job, which owns its own upload.
        if job["target"].get("upload_id") != payload["file_id"]:
            service.release_upload(payload["file_id"])
        return job

    @app.post("/api/v1/modules/update-all")
    def update_all_modules(payload: dict):
        if payload.get("trusted") is not True:
            raise ValueError("official code installation requires trust confirmation")
        with service.control_lock:
            if any(
                j["kind"] == "module_update_all" and j["state"] in {"queued", "running"}
                for j in service.jobs.list()
            ):
                raise PublicModuleError("module_maintenance_busy")
            return service.jobs.submit("module_update_all", service.official.update_installed)

    @app.post("/api/v1/modules/cleanup-old")
    def cleanup_old_modules(payload: dict):
        return service.cleanup_old_modules(payload.get("protected_versions", []))

    @app.post("/api/v1/module-catalog/{module_id}/install")
    def install_official(module_id: str, payload: dict):
        if payload.get("trusted") is not True:
            raise ValueError("official code installation requires trust confirmation")
        return service.jobs.submit(
            "module_install",
            lambda job: service.official.install(module_id, job, payload["sha256"]),
            target={"package_type": "module", "package_id": module_id},
        )

    @app.get("/api/v1/modules/{module_id}/setup")
    def module_setup(module_id: str, profile_id: str | None = None):
        with service.control_lock:
            return service.setup.status(module_id, profile_id)

    @app.get("/api/v1/modules/{module_id}/initialized-resources")
    def initialized_module_resources(module_id: str, version: str | None = None):
        with service.control_lock:
            return {"resources": service.setup.initialized_resources(module_id, version)}

    @app.get("/api/v1/modules/{module_id}/model-archives")
    def module_model_archives(module_id: str, version: str | None = None):
        with service.control_lock:
            return {"archives": service.setup.model_archives(module_id, version)}

    @app.post("/api/v1/modules/{module_id}/model-archives")
    def create_module_archive(module_id: str, payload: dict):
        with service.control_lock:
            setup = service.registry.get(module_id).setup
            if not (setup.get("artifacts") or setup.get("initialize_action")):
                raise ValueError("module has no initialized model archives")
            record = service.manager.profiles.create(payload["name"], module_id=module_id)
            return {"owner_id": record["profile_id"], "name": record["name"]}

    @app.patch("/api/v1/modules/{module_id}/model-archives/{owner_id}")
    def rename_module_archive(module_id: str, owner_id: str, payload: dict):
        with service.control_lock:
            if owner_id not in {r["owner_id"] for r in service.setup.model_archives(module_id)}:
                raise ValueError("model archive does not belong to module")
            record = service.manager.profiles.rename_archive(owner_id, module_id, payload["name"])
            return {"owner_id": owner_id, "name": record["archive_names"][module_id]}

    @app.get("/api/v1/modules/{module_id}/model-archives/{owner_id}/references")
    def module_archive_references(module_id: str, owner_id: str):
        with service.control_lock:
            service.registry.get(module_id)
            return {"references": service.model_archive_references(module_id, owner_id)}

    @app.delete("/api/v1/modules/{module_id}/model-archives/{owner_id}")
    def delete_module_archive(module_id: str, owner_id: str):
        return service.delete_model_archive(module_id, owner_id)

    @app.get("/api/v1/modules/{module_id}/asset-options")
    def module_asset_options(
        module_id: str,
        profile_id: str | None = None,
        action: str | None = None,
        version: str | None = None,
        shared: bool = False,
    ):
        with service.control_lock:
            return service.setup.asset_options(
                module_id, profile_id or None, action=action, version=version, shared=shared
            )

    @app.post("/api/v1/modules/{module_id}/setup/check")
    def check_module_setup(module_id: str, request: Request, payload: dict):
        with service.control_lock:
            service.expect_workspace(request.headers.get("X-Workspace-Id"))
            # Unsaved provider settings (including secrets) stay in the request body.
            return service.setup.status(
                module_id,
                payload.get("profile_id"),
                payload.get("settings", {}),
            )

    @app.post("/api/v1/modules/{module_id}/setup/prepare")
    def prepare_module(module_id: str, request: Request):
        with service.control_lock:
            service.expect_workspace(request.headers.get("X-Workspace-Id"))
            return service.jobs.submit(
                "module_resources", lambda job: service.setup.prepare(module_id, job)
            )

    @app.post("/api/v1/modules/{module_id}/setup/import")
    def import_module_resource(module_id: str, request: Request, payload: dict):
        with service.control_lock:
            service.expect_workspace(request.headers.get("X-Workspace-Id"))
            registration = service.registry.get(module_id)
            item = next((x for x in registration.resources if x["id"] == payload.get("role")), None)
            if item is None:
                raise ValueError("unknown module resource role")
            if not item.get("local_import") or payload.get("authorized") is not True:
                raise ValueError("local model import requires confirmed usage authorization")
            source = service.upload_path(payload["file_id"])

            def operation(job):
                from obliviousmic.storage import digest_file

                try:

                    def publish():
                        artifact = service.manager.assets.import_public(
                            source,
                            expected_sha256=digest_file(source),
                            module_id=item["module_id"],
                            source_model_id=item["source_model_id"],
                            license="User-supplied; redistribution rights unverified",
                            source_url="user-selected-local-file",
                        )
                        service.setup.bind(module_id, item["id"], artifact["sha256"])
                        return artifact

                    return job.commit(publish)
                finally:
                    service.release_upload(payload["file_id"])

            return service.jobs.submit("module_resource_import", operation)

    @app.put("/api/v1/workspace/configuration")
    def save_configuration(request: Request, payload: dict):
        return service.save_configuration(
            payload["change"],
            payload["expected_revision"],
            request.headers.get("X-Workspace-Id"),
            payload.get("preset_updates", []),
        )

    @app.post("/api/v1/workspace/activate")
    def activate_workspace(request: Request, payload: dict):
        return service.activate_profile(
            payload["profile_id"], request.headers.get("X-Workspace-Id")
        )

    @app.get("/api/v1/preferences")
    def preferences():
        return {**service.workspaces.preferences(), "languages": LANGUAGES}

    @app.put("/api/v1/preferences")
    def update_preferences(payload: dict):
        if "log_retention" in payload:
            with service.workspaces.lock:
                saved = service.workspaces.save_preferences(payload)
                prune_logs(service.root, saved["log_retention"])
                return saved
        return service.workspaces.save_preferences(payload)

    @app.get("/api/v1/system")
    def system_info():
        return {
            "version": __version__,
            "module_api": "1.0",
            "python": sys.version.split()[0],
            "os": platform.platform(),
            "architecture": platform.machine(),
            "processor": platform.processor(),
            "logical_cpus": len(process.cpu_affinity())
            if process and hasattr(process, "cpu_affinity")
            else None,
        }

    @app.post("/api/v1/modules/install")
    def install(payload: dict):
        source = service.upload_path(payload["file_id"])

        def operation(ctx):
            try:
                ctx.progress(0.2, "validating_package")
                return service.official.install_local(
                    source, ctx, trusted=payload.get("trusted", False)
                )
            finally:
                service.release_upload(payload["file_id"])

        return service.jobs.submit("module_install", operation)

    @app.post("/api/v1/modules/{module_id}/versions/{version}/activate")
    def activate(module_id: str, version: str):
        service.plugins.activate(module_id, version)
        return {"active": version}

    @app.delete("/api/v1/modules/{module_id}/versions/{version}")
    def uninstall(module_id: str, version: str, request: Request):
        with service.control_lock:
            service.expect_workspace(request.headers.get("X-Workspace-Id"))
            service.plugins.uninstall(module_id, version)
        return {"removed": version}

    @app.get("/api/v1/modules/{module_id}/removal-preview")
    def module_removal_preview(module_id: str):
        return service.module_removal_preview(module_id)

    @app.delete("/api/v1/modules/{module_id}")
    def remove_module(module_id: str, request: Request, payload: dict | None = None):
        return service.remove_module(
            module_id, (payload or {}).get("confirmation"), request.headers.get("X-Workspace-Id")
        )

    @app.get("/api/v1/graphs/{graph_id}")
    def get_graph(graph_id: str):
        graph = service.workspace()["configuration"]["graph"]
        return {
            "graph": graph,
            "compiled": service.manager.compiled.report() if service.manager.compiled else None,
            "active_revision": service.manager.revision,
            "last_known_good_revision": service.manager.stable_revision,
        }

    @app.put("/api/v1/graphs/{graph_id}/draft")
    def draft(graph_id: str, request: Request, payload: dict):
        if payload.get("graph_id") != graph_id:
            raise ValueError("graph ID mismatch")
        from obliviousmic.sdk.manifest import schema, validate

        validate(payload, schema("graph-v1.json"), "graph")
        with service.control_lock:
            service.expect_workspace(request.headers.get("X-Workspace-Id"))
            service.save_draft(payload)
        return {"saved": True}

    @app.post("/api/v1/graphs/{graph_id}/validate")
    def validate_graph(graph_id: str, payload: dict):
        if payload.get("graph_id") != graph_id:
            raise ValueError("graph ID mismatch")
        compiled = compile_graph(
            service.setup.graph(payload, None),
            service.registry,
            service.manager.input_format,
            negotiated_output_format=service.manager.output_format,
        )
        return {"valid": True, "compiled": compiled.report()}

    @app.post("/api/v1/graphs/{graph_id}/formats")
    def graph_formats(graph_id: str, request: Request, payload: dict):
        from obliviousmic.graph.format_report import format_report
        from obliviousmic.sdk import AudioFormat

        definition = payload["graph"]
        if definition.get("graph_id") != graph_id:
            raise ValueError("graph ID mismatch")
        with service.control_lock, service.presets.lock:
            service.expect_workspace(request.headers.get("X-Workspace-Id"))
            resolved = service.setup.graph(definition, None)
            plan = service.manager.compiled
            applied = bool(
                payload.get("prefer_applied") is True
                and plan
                and service._graph_content(resolved) == service._graph_content(plan.definition)
            )
            if not applied:
                routes = (
                    payload.get("routes")
                    or service.workspaces.load(service.active_profile)["routes"]
                )
                plan = compile_graph(
                    resolved,
                    service.registry,
                    AudioFormat(routes["sample_rate"], routes["channels"]),
                    negotiated_output_format=AudioFormat(
                        routes["output_sample_rate"], routes["output_channels"]
                    ),
                )
            return {"scope": "applied" if applied else "preview", **format_report(plan)}

    @app.post("/api/v1/graphs/{graph_id}/transactions")
    def transaction(graph_id: str, request: Request, payload: dict):
        if payload["graph"]["graph_id"] != graph_id:
            raise ValueError("graph ID mismatch")
        return service.graph_transaction(
            payload["graph"],
            payload["expected_revision"],
            payload.get("policy", "warm"),
            request.headers.get("X-Workspace-Id"),
        )

    @app.get("/api/v1/transactions/{transaction_id}")
    def transaction_status(transaction_id: str):
        return service.manager.transactions[transaction_id].report()

    @app.delete("/api/v1/transactions/{transaction_id}")
    def cancel_transaction(transaction_id: str):
        return service.manager.cancel(transaction_id).report()

    @app.patch("/api/v1/nodes/{node_id}/parameters")
    def parameters(node_id: str, request: Request, payload: dict):
        with service.control_lock:
            service.expect_workspace(request.headers.get("X-Workspace-Id"))
            session_only = "session_id" in payload
            with service.manager.lock:
                if session_only:
                    live_parameters.apply(service, node_id, payload)
                else:
                    service.manager.update_parameters(
                        node_id,
                        payload["change"],
                        expected_revision=payload["expected_revision"],
                    )
        return {"pending": True}

    @app.get("/api/v1/nodes/{node_id}/parameters")
    def get_parameters(node_id: str, request: Request):
        with service.control_lock:
            service.expect_workspace(request.headers.get("X-Workspace-Id"))
            return service.manager.parameter_state(node_id)

    @app.post("/api/v1/nodes/{node_id}/preset")
    def live_preset(node_id: str, request: Request, payload: dict):
        return service.update_live_preset(node_id, payload, request.headers.get("X-Workspace-Id"))

    @app.get("/api/v1/workspaces")
    def workspace_list():
        return {"workspaces": service.workspaces.list()}

    @app.post("/api/v1/workspaces")
    def new_workspace(payload: dict):
        return service.create_workspace(payload["name"])

    @app.get("/api/v1/voices")
    def profiles():
        return {"voices": service.manager.profiles.list()}

    @app.post("/api/v1/voices")
    def new_profile(payload: dict):
        return service.create_voice(payload["name"])

    @app.patch("/api/v1/voices/{pid}")
    def rename_voice(pid: str, payload: dict):
        with service.control_lock:
            record = service.manager.profiles.rename(pid, payload["name"])
            return {"profile_id": pid, "name": record["name"]}

    @app.get("/api/v1/voices/{pid}/references")
    def voice_references(pid: str):
        with service.control_lock:
            return {"references": service.voice_references(pid)}

    @app.delete("/api/v1/voices/{pid}")
    def delete_voice(pid: str):
        return service.delete_voice(pid)

    @app.get("/api/v1/presets")
    def all_presets():
        with service.control_lock:
            return {"presets": service.presets.list()}

    @app.get("/api/v1/modules/{module_id}/presets")
    def module_presets(module_id: str, version: str | None = None):
        with service.control_lock:
            service.presets.ensure_default(module_id, version)
            return {"presets": service.presets.list(module_id, version)}

    @app.post("/api/v1/modules/{module_id}/presets")
    def new_preset(module_id: str, payload: dict):
        with service.control_lock:
            return service.presets.new_table(module_id, payload["name"], payload.get("version"))

    @app.get("/api/v1/modules/{module_id}/presets/{preset_id}")
    def get_preset(
        module_id: str, preset_id: str, version: str | None = None, private: bool = False
    ):
        with service.control_lock:
            return service.presets.get(module_id, preset_id, version, private=private)

    @app.post("/api/v1/modules/{module_id}/presets/{preset_id}/upgrade")
    def upgrade_preset(module_id: str, preset_id: str, payload: dict):
        with service.control_lock:
            return service.presets.upgrade_table(
                module_id,
                preset_id,
                payload["expected_revision"],
                payload["version"],
                payload.get("settings"),
            )

    @app.patch("/api/v1/modules/{module_id}/presets/{preset_id}")
    def update_preset(module_id: str, preset_id: str, payload: dict):
        with service.control_lock:
            return service.parameter_links.update(
                module_id,
                preset_id,
                payload["change"],
                payload["expected_revision"],
                payload.get("version"),
            )

    @app.delete("/api/v1/modules/{module_id}/presets/{preset_id}")
    def delete_preset(module_id: str, preset_id: str, payload: dict):
        with service.control_lock:
            return service.parameter_links.delete(
                module_id, preset_id, payload["expected_revision"]
            )

    @app.post("/api/v1/modules/{module_id}/actions/{action}")
    def action(module_id: str, action: str, request: Request, payload: dict):
        return service.module_action(
            module_id, action, payload, request.headers.get("X-Workspace-Id")
        )

    @app.get("/api/v1/assets")
    def assets():
        return {
            "assets": list(
                {
                    r["sha256"]: r
                    for r in [
                        json.loads(p.read_text("utf-8"))
                        for p in service.manager.assets.metadata_paths()
                    ]
                }.values()
            )
        }

    @app.post("/api/v1/assets")
    def import_asset(payload: dict):
        source = service.upload_path(payload["file_id"])

        def run(ctx):
            try:
                return ctx.commit(
                    lambda: service.manager.assets.import_public(
                        source,
                        expected_sha256=payload["sha256"],
                        module_id=payload["module_id"],
                        source_model_id=payload["source_model_id"],
                        license=payload["license"],
                        source_url=payload["source_url"],
                    )
                )
            finally:
                service.release_upload(payload["file_id"])

        return service.jobs.submit("asset_import", run)

    @app.post("/api/v1/uploads")
    async def upload(file: Annotated[UploadFile, File()], kind: Annotated[str, Form()] = "audio"):
        permitted = {"audio": {".wav", ".flac"}, "model": {".onnx"}, "bundle": {".zip"}}
        suffix = Path(file.filename or "").suffix.lower()
        if kind not in permitted or suffix not in permitted[kind]:
            raise ValueError("unsupported upload kind/format")
        directory = contained(service.root, "state", "uploads")
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / (uuid.uuid4().hex + suffix)
        size = 0
        try:
            with path.open("xb") as handle:
                while data := await file.read(1024 * 1024):
                    size += len(data)
                    limit = 1024 * 1024 * 1024 if kind == "bundle" else 256 * 1024 * 1024
                    if size > limit:
                        raise ValueError("upload exceeds size limit")
                    handle.write(data)
            return {"file_id": service.register_upload(path), "bytes": size, "kind": kind}
        except Exception:
            path.unlink(missing_ok=True)
            raise
        finally:
            await file.close()

    @app.delete("/api/v1/uploads/{file_id}")
    def discard_upload(file_id: str):
        service.release_upload(file_id)
        return {"discarded": True}

    @app.post("/api/v1/offline-jobs")
    def offline(request: Request, payload: dict):
        return service.offline(
            payload["file_id"],
            payload["graph"],
            payload.get("format", "wav"),
            request.headers.get("X-Workspace-Id"),
        )

    @app.post("/api/v1/offline-endpoint-jobs")
    def offline_endpoints(request: Request, payload: dict):
        return service.offline_endpoints(
            payload["graph"],
            payload["inputs"],
            payload.get("format", "wav"),
            request.headers.get("X-Workspace-Id"),
        )

    @app.get("/api/v1/jobs")
    def jobs():
        return {"jobs": service.jobs.list()}

    @app.get("/api/v1/jobs/{job_id}")
    def job(job_id: str):
        return service.jobs.get(job_id)

    @app.post("/api/v1/jobs/{job_id}/cancel")
    def cancel_job(job_id: str):
        return service.jobs.cancel(job_id)

    @app.get("/api/v1/downloads/{output_id}")
    def download(output_id: str):
        with service.lock:
            path = service.downloads[output_id]
        return FileResponse(
            path,
            filename=path.name,
            media_type="application/json" if path.suffix == ".json" else "application/octet-stream",
        )

    def endpoint_device_host():
        from obliviousmic.endpoint_devices import EndpointDeviceHost

        if service.endpoint_devices is None:
            pid = service.active_profile
            service.endpoint_devices = EndpointDeviceHost(
                service.manager,
                bindings=service.workspaces.load(pid)["device_bindings"],
                persist_bindings=lambda bindings: service.workspaces.save_device_bindings(
                    pid, bindings
                ),
            )
        return service.endpoint_devices

    @app.get("/api/v1/audio-applications")
    def audio_applications():
        from obliviousmic.app_audio import applications

        return applications()

    @app.get("/api/v1/endpoint-devices")
    def endpoint_devices():
        with service.control_lock:
            try:
                host = endpoint_device_host()
                plan = service.manager.compiled
                return {
                    "devices": host.list(),
                    "host": host.report(),
                    "graph_revision": service.manager.revision,
                    "graph_id": plan.graph_id if plan else None,
                    "workspace_profile_id": service.active_profile,
                    "endpoints": {"inputs": plan.sources, "outputs": plan.sinks}
                    if plan and hasattr(plan, "sources")
                    else None,
                    "endpoint_types": {
                        node["id"]: node["type"]
                        for node in plan.definition["nodes"]
                        if node["id"] in {*plan.sources, *plan.sinks}
                    }
                    if plan and hasattr(plan, "sources")
                    else {},
                    "application_sources": {
                        node["id"]: node.get("settings", {})
                        for node in plan.definition["nodes"]
                        if node["type"] == "core.app_capture"
                    }
                    if plan
                    else {},
                    "unsupported_endpoints": bool(
                        plan
                        and hasattr(plan, "sources")
                        and any(
                            node["type"] in {"core.file_sink", "core.metadata_source"}
                            for node in plan.definition["nodes"]
                        )
                    ),
                    "file_endpoints": bool(
                        plan
                        and hasattr(plan, "sources")
                        and any(
                            node["type"]
                            in {"core.file_source", "core.file_sink", "core.metadata_source"}
                            for node in plan.definition["nodes"]
                        )
                    ),
                }
            except ImportError:
                return {
                    "devices": [],
                    "host": {"state": "unavailable", "error": "devices_extra_required"},
                }

    @app.put("/api/v1/endpoint-devices/routes")
    def save_endpoint_routes(request: Request, payload: dict):
        with service.control_lock:
            service.expect_workspace(request.headers.get("X-Workspace-Id"))
            try:
                service.require_endpoint_devices_idle()
            except ValueError:
                raise PublicModuleError("device_routes_busy") from None
            if service.devices and service.devices.state in {"running", "starting", "stopping"}:
                raise PublicModuleError("device_routes_busy")
            if (
                service.manager.pending
                or service.manager.verifying
                or any(
                    j["state"] in {"queued", "running"}
                    and j["kind"]
                    in {
                        "graph_transaction",
                        "device_start",
                        "device_stop",
                        "endpoint_device_start",
                        "endpoint_device_stop",
                    }
                    for j in service.jobs.list()
                )
            ):
                raise PublicModuleError("device_routes_busy")
            if set(payload) != {"bindings", "expected_bindings", "graph_revision"}:
                raise ValueError("device route save requires bindings and graph context")
            if (
                type(payload["graph_revision"]) is not int
                or payload["graph_revision"] != service.manager.revision
            ):
                raise ConfigurationConflict("device_bindings_changed")
            host = endpoint_device_host()
            if payload["expected_bindings"] != host.bindings:
                raise ConfigurationConflict("device_bindings_changed")
            host.configure(payload["bindings"])
            return {"bindings": host.bindings, "graph_revision": service.manager.revision}

    @app.post("/api/v1/endpoint-devices/start")
    def start_endpoints(request: Request, payload: dict):
        with service.control_lock:
            service.expect_workspace(request.headers.get("X-Workspace-Id"))
            service.require_endpoint_devices_idle()
            if service.devices and service.devices.state in {"running", "starting", "stopping"}:
                raise ValueError("stop legacy devices before starting named endpoints")
            if any(
                job["state"] in {"queued", "running"}
                and job["kind"]
                in {
                    "graph_transaction",
                    "device_start",
                    "device_stop",
                    "endpoint_device_start",
                    "endpoint_device_stop",
                }
                for job in service.jobs.list()
            ):
                raise ValueError("wait for the pending graph/device operation")
            host = endpoint_device_host()
            sides = {"inputs", "outputs"}
            legacy = sides <= payload.keys()
            if (
                set(payload) - (sides | {"files", "graph_revision", "workspace_profile_id"})
                or (payload.keys() & sides and not legacy)
                or (legacy and any(not isinstance(payload[side], dict) for side in sides))
                or (not legacy and "graph_revision" not in payload)
            ):
                raise ValueError("named session requires the current graph revision or bindings")
            if "graph_revision" in payload and (
                type(payload["graph_revision"]) is not int
                or payload["graph_revision"] != service.manager.revision
            ):
                raise ConfigurationConflict("device_bindings_changed")
            if (
                "workspace_profile_id" in payload
                and payload["workspace_profile_id"] != service.active_profile
            ):
                raise ConfigurationConflict("workspace_changed")
            bindings = {side: payload[side] for side in sides} if legacy else None
            if host.native_backend:
                from obliviousmic.device_inventory import refresh_devices

                refresh_devices(service, device_host())
            paths, release = service.claim_endpoint_files(payload.get("files", {}))
            transferred = False

            def open_session():
                if bindings is not None:
                    validate_bindings(bindings, allow_index=not host.native_backend)
                    if any(
                        key in host.bindings[side] and device != host.bindings[side][key]
                        for side, devices in bindings.items()
                        for key, device in devices.items()
                    ):
                        raise PublicModuleError("device_bindings_changed")
                return host.start(bindings, files=paths, release_file=release)

            def start_session(ctx):
                nonlocal transferred
                try:
                    result = ctx.commit(open_session)
                    transferred = True
                    return result
                except Exception:
                    release()
                    raise

            try:
                job = service.jobs.submit("endpoint_device_start", start_session)
            except Exception:
                release()
                raise
            service.jobs.futures[job["job_id"]].add_done_callback(
                lambda _future: None if transferred else release()
            )
            return job

    @app.post("/api/v1/endpoint-devices/stop")
    def stop_endpoints(request: Request):
        with service.control_lock:
            service.expect_workspace(request.headers.get("X-Workspace-Id"))
            host = endpoint_device_host()
            return service.jobs.submit("endpoint_device_stop", lambda ctx: ctx.commit(host.stop))

    @app.get("/api/v1/endpoint-devices/parameters")
    def get_live_workbench(request: Request):
        with service.control_lock:
            service.expect_workspace(request.headers.get("X-Workspace-Id"))
            return JSONResponse(
                live_parameters.snapshot(service), headers={"Cache-Control": "no-store"}
            )

    @app.put("/api/v1/endpoint-devices/parameters")
    def save_live_workbench(request: Request, payload: dict):
        with service.control_lock:
            service.expect_workspace(request.headers.get("X-Workspace-Id"))
            return JSONResponse(
                live_parameters.save(service, payload), headers={"Cache-Control": "no-store"}
            )

    @app.post("/api/v1/endpoint-devices/text/{endpoint}")
    def send_endpoint_text(endpoint: str, request: Request, payload: dict):
        with service.control_lock:
            service.expect_workspace(request.headers.get("X-Workspace-Id"))
            return endpoint_device_host().send_text(
                endpoint, payload["text"], payload.get("language", "auto")
            )

    @app.post("/api/v1/endpoint-devices/applications/{endpoint}")
    def select_application_audio(endpoint: str, request: Request, payload: dict):
        with service.control_lock:
            service.expect_workspace(request.headers.get("X-Workspace-Id"))
            if set(payload) != {"settings", "graph_id"}:
                raise ValueError("application selection requires settings and graph_id")
            plan = service.manager.compiled
            if plan is None or plan.graph_id != payload["graph_id"]:
                raise ValueError("application selection graph changed")
            return endpoint_device_host().select_application(endpoint, payload["settings"])

    @app.post("/api/v1/endpoint-devices/text/{endpoint}/end")
    def end_endpoint_text(endpoint: str, request: Request):
        with service.control_lock:
            service.expect_workspace(request.headers.get("X-Workspace-Id"))
            return endpoint_device_host().end_text(endpoint)

    @app.post("/api/v1/endpoint-devices/overlays/{endpoint}")
    def control_text_overlay(endpoint: str, request: Request, payload: dict):
        with service.control_lock:
            service.expect_workspace(request.headers.get("X-Workspace-Id"))
            if set(payload) != {"action"}:
                raise ValueError("unknown text overlay command")
            return endpoint_device_host().control_overlay(endpoint, payload["action"])

    @app.post("/api/v1/endpoint-devices/read/{endpoint}")
    def read_endpoint_data(endpoint: str, request: Request):
        with service.control_lock:
            service.expect_workspace(request.headers.get("X-Workspace-Id"))
            return {
                "packets": [
                    {
                        "start": str(packet.observed_start),
                        "end": str(packet.observed_end),
                        "private": packet.private,
                        "value": dict(packet.value),
                    }
                    for packet in endpoint_device_host().take_data(endpoint)
                ]
            }

    def device_host():
        if service.devices is None:
            service.devices = DeviceHost(service.manager)
        return service.devices

    @app.get("/api/v1/devices")
    def devices():
        try:
            with service.control_lock:
                host = device_host()
                return {"devices": host.list(), "host": host.report()}
        except Exception as exc:
            return {"devices": [], "host": {"state": "unavailable", "error": type(exc).__name__}}

    @app.put("/api/v1/devices/routes")
    def routes(request: Request, payload: dict):
        with service.control_lock:
            service.expect_workspace(request.headers.get("X-Workspace-Id"))
            service.require_endpoint_devices_idle()
            service.require_legacy_device_graph()
            report = device_host().configure(payload)
            config = service.workspaces.load(service.active_profile)
            report["configuration"] = service.workspaces.save(
                service.active_profile,
                {"routes": report["routes"]},
                expected_revision=config["revision"],
            )
            return report

    @app.post("/api/v1/devices/refresh")
    def refresh_audio_devices(request: Request):
        from obliviousmic.device_inventory import refresh_devices

        with service.control_lock:
            service.expect_workspace(request.headers.get("X-Workspace-Id"))
            return refresh_devices(service, device_host())

    @app.post("/api/v1/devices/start")
    def start(request: Request):
        with service.control_lock:
            service.expect_workspace(request.headers.get("X-Workspace-Id"))
            service.require_endpoint_devices_idle()
            service.require_legacy_device_graph()
            host = device_host()
            if host.native_backend and host.state != "running":
                from obliviousmic.device_inventory import refresh_devices

                refresh_devices(service, host)
            return service.jobs.submit("device_start", lambda ctx: ctx.commit(host.start))

    @app.post("/api/v1/devices/stop")
    def stop(request: Request):
        with service.control_lock:
            service.expect_workspace(request.headers.get("X-Workspace-Id"))
            host = device_host()
            return service.jobs.submit("device_stop", lambda ctx: ctx.commit(host.stop))

    process = None
    try:
        import psutil

        process = psutil.Process()
    except ImportError:
        pass

    def metrics_payload():
        with service.control_lock:
            return scoped_metrics_payload()

    def scoped_metrics_payload():
        status = service.runtime_metrics()
        return {
            **status,
            "requires_named_device_controls": service.requires_named_device_controls,
            "devices": service.devices.report() if service.devices else {"state": "stopped"},
            "endpoint_devices": service.endpoint_devices.report()
            if service.endpoint_devices
            else {"state": "stopped"},
            "process": {
                "cpu_percent": process.cpu_percent() if process else None,
                "rss_bytes": process.memory_info().rss if process else None,
            },
            "startup_errors": service.startup_errors,
            "workspace_profile_id": service.active_profile,
        }

    @app.get("/api/v1/metrics")
    def metrics():
        return metrics_payload()

    @app.get("/api/v1/identity-monitor")
    def identity_monitor():
        return service.identity_monitor()

    @app.get("/api/v1/audio-levels")
    def audio_levels():
        return service.audio_levels()

    @app.websocket("/ws/v1/events")
    async def events(socket: WebSocket):
        host = socket.headers.get("host", "")
        if (
            urlparse("http://" + host).hostname not in LOOPBACK
            or not valid_origin(socket.headers.get("origin"), host)
            or not authorized(socket.headers, socket.cookies)
        ):
            await socket.close(code=1008)
            return
        await socket.accept()
        try:
            tick = 0
            while True:
                if tick % 10 == 0:
                    await socket.send_json(
                        {"type": "metrics", "data": await asyncio.to_thread(metrics_payload)}
                    )
                await socket.send_json(
                    {"type": "audio_levels", "data": await asyncio.to_thread(service.audio_levels)}
                )
                await socket.send_json(
                    {
                        "type": "identity_monitor",
                        "data": await asyncio.to_thread(service.identity_monitor),
                    }
                )
                tick += 1
                await asyncio.sleep(0.1)
        except (WebSocketDisconnect, OSError):
            return
        except Exception as exc:
            record("webui_events_failed", error=exc)
            logging.getLogger("obliviousmic.web.events").warning(
                "WebUI event stream interrupted (%s)", type(exc).__name__
            )
            try:
                await socket.close(code=1011)
            except (WebSocketDisconnect, OSError, RuntimeError):
                pass

    static = Path(static_directory) if static_directory else Path(__file__).parent / "static"
    add_health_routes(app, service, static, scoped_metrics_payload)
    if static.is_dir():

        @app.get("/appearance.css")
        def initial_theme():
            selected = service.themes.selected()
            return Response(
                service.themes.stylesheet(selected["id"], selected["version"]),
                media_type="text/css",
                headers={"Cache-Control": "no-store"},
            )

        @app.get("/")
        @app.get("/index.html")
        def webui():
            selected = service.themes.selected()
            theme = service.themes._record(selected["id"], selected["version"])
            settings_revision = service.themes.public(theme)["settings_revision"]
            document = (static / "index.html").read_text("utf-8")
            attrs = (
                f'data-theme="{html.escape(theme["id"], quote=True)}" '
                f'data-theme-mode="{theme["mode"]}"'
            )
            document = document.replace("<html ", f"<html {attrs} ", 1)
            link = (
                f'<link id="obmic-theme" rel="stylesheet" href="/appearance.css" '
                f'data-theme="{theme["id"]}" data-version="{theme["version"]}" '
                f'data-settings-revision="{settings_revision}">'
            )
            return HTMLResponse(document.replace("</head>", link + "</head>", 1))

        app.mount("/", StaticFiles(directory=static, html=True), name="webui")
    else:

        @app.get("/")
        def missing_ui():
            return JSONResponse(
                {"status": "webui_not_built", "command": "cd frontend && npm ci && npm run build"},
                status_code=503,
            )

    return app

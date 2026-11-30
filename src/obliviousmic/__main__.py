"""Command line for local serving, graph validation, and offline processing."""

from __future__ import annotations

import argparse
import json
import secrets
import sys
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import quote

from obliviousmic.graph.execution import compile_graph
from obliviousmic.offline import process_file
from obliviousmic.sdk import AudioFormat, ModuleRegistry
from obliviousmic.storage import (
    backend_data_lock,
    contained,
    default_data_root,
    runtime_temp_directory,
)


def builtin_registry() -> ModuleRegistry:
    # Plugin loading is explicit and outside the audio worker.
    from obliviousmic.plugins.loudness import registration

    registry = ModuleRegistry()
    registry.register(registration())
    from obliviousmic.graph.primitives import register_primitives
    from obliviousmic.plugins.gate.runtime import registration as gate
    from obliviousmic.plugins.volume import registration as volume

    register_primitives(registry)
    registry.register(gate())
    registry.register(volume())
    return registry


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="obliviousmic")
    # Accept existing launch commands while the graph runtime is enabled by default.
    parser.add_argument("--graph-runtime-v1", action="store_true", help=argparse.SUPPRESS)
    commands = parser.add_subparsers(dest="command", required=True)
    data_dir_help = "user data directory (default: ./data)"
    validate = commands.add_parser("validate", help="compile and print a graph report")
    validate.add_argument("--graph", type=Path, required=True)
    validate.add_argument("--input-rate", type=int, required=True)
    validate.add_argument("--channels", type=int, default=1)
    validate.add_argument("--output-rate", type=int)
    validate.add_argument("--output-channels", type=int)
    validate.add_argument("--data-dir", type=Path, help=data_dir_help)
    offline = commands.add_parser("offline", help="process an explicitly selected WAV/FLAC")
    offline.add_argument("input", type=Path)
    offline.add_argument("output", type=Path)
    offline.add_argument("--graph", type=Path, required=True)
    offline.add_argument("--block-frames", type=int, default=1024)
    offline.add_argument("--report", type=Path)
    offline.add_argument("--data-dir", type=Path, help=data_dir_help)
    serve = commands.add_parser("serve", help="local WebUI and device host")
    serve.add_argument("--host", choices=["127.0.0.1", "::1"], default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--data-dir", type=Path, help=data_dir_help)
    serve.add_argument(
        "--token",
        nargs="?",
        const="",
        metavar="TOKEN",
        help="require a WebUI token; omit TOKEN to generate one (default: no authentication)",
    )
    serve.add_argument(
        "--dev-origin", action="append", default=[], help="allow a loopback Vite origin"
    )
    args = parser.parse_args(argv)
    cleanup = ExitStack()
    try:
        root = (args.data_dir or default_data_root()).resolve()
        if args.command == "serve":
            from obliviousmic.diagnostics import diagnostic_log, prune_logs, record
            from obliviousmic.workspaces import GraphConfiguration

            cleanup.enter_context(backend_data_lock(root, host=args.host, port=args.port))
            with diagnostic_log(root) as path:
                if path is not None:
                    print(f"Diagnostic log: {path}", flush=True)
                record("backend_start", port=args.port)
                try:
                    preferences = GraphConfiguration.read_preferences(
                        contained(root, "state", "preferences.json")
                    )
                except (OSError, ValueError) as exc:
                    record("preferences_read_failed", error=exc)
                else:
                    prune_logs(root, preferences["log_retention"])
                try:
                    cleanup.enter_context(runtime_temp_directory(root))
                    import uvicorn

                    from obliviousmic.web.api import create_app

                    token = secrets.token_urlsafe(32) if args.token == "" else args.token
                    app = create_app(root=root, allowed_origins=args.dev_origin, token=token)
                    host = "[::1]" if args.host == "::1" else args.host
                    url = f"http://{host}:{args.port}/"
                    if app.state.access_token is not None:
                        url += "#token=" + quote(app.state.access_token, safe="")
                    print(f"Local WebUI: {url}", flush=True)
                    uvicorn.run(
                        app, host=args.host, port=args.port, access_log=False, ws_ping_timeout=None
                    )
                except KeyboardInterrupt:
                    pass
                except (Exception, SystemExit) as exc:
                    record("backend_failed", error=exc)
                    raise
                finally:
                    record("backend_stop")
            return 0
        cleanup.enter_context(runtime_temp_directory(root))
        definition = json.loads(args.graph.read_text("utf-8"))
        registry = builtin_registry()
        from obliviousmic.module_setup import ModuleSetup
        from obliviousmic.plugin_manager import PluginManager
        from obliviousmic.transactions import TransactionManager

        errors = PluginManager(root, registry).restore()
        if errors:
            raise ValueError("installed module restore failed: " + str(errors))
        manager = TransactionManager(registry, root=root)
        cleanup.callback(manager.close)
        setup = ModuleSetup(root, registry, manager.assets, manager.profiles)
        definition = setup.graph(definition, None)
        if args.command == "validate":
            desired = (
                AudioFormat(
                    args.output_rate or args.input_rate, args.output_channels or args.channels
                )
                if (args.output_rate or args.output_channels)
                else None
            )
            compiled = compile_graph(
                definition,
                registry,
                AudioFormat(args.input_rate, args.channels),
                desired_output_format=desired,
            )
            report = compiled.report()
        else:
            report = process_file(
                args.input,
                args.output,
                definition,
                registry,
                graph_runtime_v1=True,
                block_frames=args.block_frames,
                report_path=args.report,
                capabilities=manager.capabilities,
            )
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
        return 0
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    finally:
        cleanup.close()


if __name__ == "__main__":
    raise SystemExit(main())

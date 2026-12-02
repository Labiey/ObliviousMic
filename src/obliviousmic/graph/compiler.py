"""Deterministic, side-effect-free validation and compilation of serial Audio graphs."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass

from obliviousmic.sdk import AudioFormat, ModuleRegistration, ModuleRegistry
from obliviousmic.sdk.manifest import accepts, choose, schema, validate

from .endpoints import AUDIO_SINKS as SINKS
from .endpoints import AUDIO_SOURCES as SOURCES


class GraphCompileError(ValueError):
    pass


def canonical(data) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)


@dataclass(frozen=True)
class Stage:
    node_id: str
    kind: str
    input_format: AudioFormat
    output_format: AudioFormat
    parameters_json: str = "{}"
    reason: str = ""
    registration: ModuleRegistration | None = None
    input_port: str = "audio"
    output_port: str = "audio"

    @property
    def parameters(self) -> dict:
        return json.loads(self.parameters_json)

    def report(self) -> dict:
        return {
            "id": self.node_id,
            "type": self.kind,
            "input_format": asdict(self.input_format),
            "output_format": asdict(self.output_format),
            "parameters": self.parameters,
            "reason": self.reason,
            "input_port": self.input_port,
            "output_port": self.output_port,
        }


@dataclass(frozen=True)
class CompiledGraph:
    graph_id: str
    revision: int
    graph_hash: str
    definition_json: str
    input_format: AudioFormat
    desired_output_format: AudioFormat
    output_format: AudioFormat
    stages: tuple[Stage, ...]
    source_id: str
    sink_id: str
    max_input_frames: int
    modules_json: str

    @property
    def definition(self) -> dict:
        return json.loads(self.definition_json)

    def report(self) -> dict:
        return {
            "graph_schema": 1,
            "graph_id": self.graph_id,
            "revision": self.revision,
            "hash": self.graph_hash,
            "scope": "p2_serial_audio",
            "input_format": asdict(self.input_format),
            "desired_output_format": asdict(self.desired_output_format),
            "negotiated_output_format": asdict(self.output_format),
            "stages": [stage.report() for stage in self.stages],
            "modules": json.loads(self.modules_json),
            "max_input_frames": self.max_input_frames,
            "failure_policy": "stop_route",
        }


class GraphCompiler:
    def __init__(self, registry: ModuleRegistry) -> None:
        self.registry = registry

    def compile(
        self,
        document: dict,
        input_format: AudioFormat,
        *,
        desired_output_format: AudioFormat | None = None,
        negotiated_output_format: AudioFormat | None = None,
    ) -> CompiledGraph:
        try:
            # Normalize and detach from mutable caller data before validating/hashing.
            graph = json.loads(canonical(document))
            validate(graph, schema("graph-v1.json"), "graph")
            return self._compile(
                graph, input_format, desired_output_format, negotiated_output_format
            )
        except (ValueError, TypeError, KeyError) as exc:
            raise GraphCompileError(str(exc)) from exc

    def _compile(self, graph, input_format, desired, negotiated):
        nodes = {node["id"]: node for node in graph["nodes"]}
        if len(nodes) != len(graph["nodes"]):
            raise ValueError("graph.nodes: duplicate instance id")
        sources = [key for key, node in nodes.items() if node["type"] in SOURCES]
        sinks = [key for key, node in nodes.items() if node["type"] in SINKS]
        if len(sources) != 1 or len(sinks) != 1:
            raise ValueError("P2 requires one source and one sink")
        source, sink = sources[0], sinks[0]
        registrations = {}
        ports = {}
        settings = {}
        for key, node in nodes.items():
            if key == source:
                ports[key] = ({}, {"audio": {"kind": "audio"}})
                if node.get("settings"):
                    raise ValueError(f"{key}: source format is supplied at compile time")
            elif key == sink:
                ports[key] = ({"audio": {"kind": "audio"}}, {})
                sink_settings = node.get("settings", {})
                if set(sink_settings) - {"sample_rate", "channels"}:
                    raise ValueError(f"{key}: unknown sink setting")
            else:
                reg = self.registry.get(node["type"], node.get("module_version"))
                if (
                    node.get("module_version", reg.manifest.document["module_version"])
                    != (reg.manifest.document["module_version"])
                ):
                    raise ValueError(f"{key}: requested module version is not installed")
                registrations[key] = reg
                ports[key] = (reg.manifest.ports("inputs"), reg.manifest.ports("outputs"))
                settings[key] = reg.settings(node.get("settings", {}))
        incoming = {key: [] for key in nodes}
        outgoing = {key: [] for key in nodes}
        for edge in graph["edges"]:
            from_id, from_port = edge["from"].split(".")
            to_id, to_port = edge["to"].split(".")
            if from_id not in nodes or to_id not in nodes:
                raise ValueError(f"edge {edge}: unknown node")
            left = ports[from_id][1].get(from_port)
            right = ports[to_id][0].get(to_port)
            if left is None or right is None:
                raise ValueError(f"edge {edge}: unknown port or wrong direction")
            if left["kind"] != right["kind"]:
                raise ValueError(f"edge {edge}: incompatible port types")
            if left["kind"] != "audio":
                raise ValueError(f"edge {edge}: P2 supports Audio edges only")
            incoming[to_id].append((from_id, from_port, to_port))
            outgoing[from_id].append((to_id, from_port, to_port))
        # Full DAG validation precedes the P2 serial restriction, including disconnected cycles.
        degree = {key: len(edges) for key, edges in incoming.items()}
        ready = sorted(key for key in nodes if degree[key] == 0)
        topology = []
        while ready:
            key = ready.pop(0)
            topology.append(key)
            for target, _, _ in outgoing[key]:
                degree[target] -= 1
                if degree[target] == 0:
                    ready.append(target)
                    ready.sort()
        if len(topology) != len(nodes):
            raise ValueError("graph contains a cycle")
        for key in nodes:
            expected_in = 0 if key == source else 1
            expected_out = 0 if key == sink else 1
            if len(incoming[key]) != expected_in or len(outgoing[key]) != expected_out:
                raise ValueError(f"{key}: P2 requires a connected serial path; no branches/joins")
            if key in registrations and (len(ports[key][0]) != 1 or len(ports[key][1]) != 1):
                raise ValueError(f"{key}: P2 modules require one Audio input and one Audio output")
        sink_settings = nodes[sink].get("settings", {})
        desired = desired or AudioFormat(
            sink_settings.get("sample_rate", input_format.sample_rate),
            sink_settings.get("channels", input_format.channels),
        )
        negotiated = negotiated or desired
        stages = []
        current = input_format

        def adapt(target, edge_name):
            nonlocal current
            if current.channels != target.channels:
                if current.channels != 1 and target.channels != 1:
                    raise ValueError(f"{edge_name}: channel mapping only supports N→1 or 1→N")
                fmt = AudioFormat(current.sample_rate, target.channels)
                stages.append(
                    Stage(
                        f"@{edge_name}:channels",
                        "core.channel_mapper",
                        current,
                        fmt,
                        canonical({"policy": graph.get("channel_policy", "first")}),
                        "downstream channel constraint",
                    )
                )
                current = fmt
            if current.sample_rate != target.sample_rate:
                stages.append(
                    Stage(
                        f"@{edge_name}:resample",
                        "core.resampler",
                        current,
                        target,
                        canonical({"quality": graph.get("resampler_quality", "HQ")}),
                        "downstream sample rate constraint",
                    )
                )
                current = target

        versions = []
        for key in topology:
            if key not in registrations:
                continue
            reg = registrations[key]
            input_port = incoming[key][0][2]
            output_port = outgoing[key][0][1]
            input_decl = ports[key][0][input_port]
            channel_count = choose(input_decl["channels"], current.channels)
            if current.channels != channel_count and current.channels != 1 and channel_count != 1:
                if accepts(input_decl["channels"], 1):
                    channel_count = 1
            fmt = AudioFormat(
                choose(input_decl["sample_rates"], current.sample_rate), channel_count
            )
            adapt(fmt, key)
            proc = reg.manifest.processing
            block = proc.get("exact_block_frames", proc["preferred_block_frames"])
            stages.append(
                Stage(
                    f"@{key}:chunk",
                    "core.chunk_adapter",
                    current,
                    current,
                    canonical(
                        {
                            "block_frames": block,
                            "minimum_block_frames": proc["minimum_block_frames"],
                            "maximum_block_frames": proc["maximum_block_frames"],
                            "exact": "exact_block_frames" in proc,
                            "allow_partial_eos": proc.get("allow_partial_eos", False),
                        }
                    ),
                    "deterministic module block grid with bounded residual",
                )
            )
            out_decl = ports[key][1][output_port]
            output_fmt = AudioFormat(
                choose(out_decl["sample_rates"], current.sample_rate),
                choose(out_decl["channels"], current.channels),
            )
            stages.append(
                Stage(
                    key,
                    reg.manifest.module_id,
                    current,
                    output_fmt,
                    canonical(settings[key]),
                    registration=reg,
                    input_port=input_port,
                    output_port=output_port,
                )
            )
            versions.append(
                {
                    "instance_id": key,
                    "manifest": reg.manifest.document,
                    "settings_schema": reg.graph_settings_schema,
                }
            )
            current = output_fmt
        adapt(negotiated, sink)
        definition_json = canonical(graph)
        identity = {
            "definition": graph,
            "input": asdict(input_format),
            "desired_output": asdict(desired),
            "output": asdict(negotiated),
            "stages": [stage.report() for stage in stages],
            "modules": versions,
        }
        digest = hashlib.sha256(canonical(identity).encode()).hexdigest()
        return CompiledGraph(
            graph["graph_id"],
            graph["revision"],
            digest,
            definition_json,
            input_format,
            desired,
            negotiated,
            tuple(stages),
            source,
            sink,
            graph.get("max_input_frames", 65536),
            canonical(versions),
        )

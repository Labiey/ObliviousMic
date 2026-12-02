"""Typed DAG compilation, deterministic edge adaptations and join format negotiation."""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from fractions import Fraction
from math import ceil

from obliviousmic.app_audio import APP_FORMAT
from obliviousmic.app_audio import settings as app_audio_settings
from obliviousmic.diagnostics import RuntimeFault
from obliviousmic.sdk import TEXT_SCHEMA, AudioFormat, PublicModuleError
from obliviousmic.sdk.manifest import choose, schema, validate
from obliviousmic.soundboard import FORMAT as SOUNDBOARD_FORMAT
from obliviousmic.text_hotkey import parse_hotkey
from obliviousmic.text_overlay import endpoint_settings

from .burst_budget import MAX_AUDIO_QUEUE_BYTES
from .compiler import SINKS, SOURCES, GraphCompileError, Stage, canonical
from .endpoints import DATA_SINKS, DATA_SOURCES
from .primitives import MAX_OVERLAY_QUEUE_FRAMES


@dataclass(frozen=True)
class NodePlan:
    node_id: str
    registration: object
    settings_json: str
    inputs_json: str
    outputs_json: str

    def formats(self, direction):
        return {
            key: AudioFormat(**value)
            for key, value in json.loads(getattr(self, direction + "_json")).items()
        }


@dataclass(frozen=True)
class EdgePlan:
    source: str
    source_port: str
    target: str
    target_port: str
    kind: str
    stages: tuple[Stage, ...] = ()
    overlay: bool = False
    metadata_schema: str | None = None
    schema_version: int | None = None


_TEXT_PORT = {"kind": "metadata", "metadata_schema": TEXT_SCHEMA, "schema_version": 1}


@dataclass(frozen=True)
class DAGGraph:
    graph_id: str
    revision: int
    graph_hash: str
    definition_json: str
    input_format: AudioFormat
    desired_output_format: AudioFormat
    output_format: AudioFormat
    nodes: tuple[NodePlan, ...]
    edges: tuple[EdgePlan, ...]
    source_id: str
    sink_id: str
    max_input_frames: int
    endpoints_json: str

    @property
    def sources(self):
        return json.loads(self.endpoints_json)["inputs"]

    @property
    def sinks(self):
        return json.loads(self.endpoints_json)["outputs"]

    @property
    def definition(self):
        return json.loads(self.definition_json)

    def report(self):
        return {
            "graph_schema": 1,
            "graph_id": self.graph_id,
            "revision": self.revision,
            "hash": self.graph_hash,
            "scope": "p3_typed_dag",
            "input_format": asdict(self.input_format),
            "desired_output_format": asdict(self.desired_output_format),
            "negotiated_output_format": asdict(self.output_format),
            "modules": [
                {
                    "instance_id": n.node_id,
                    "manifest": n.registration.manifest.document,
                    "settings": json.loads(n.settings_json),
                }
                for n in self.nodes
            ],
            "edges": [
                {
                    "from": e.source + "." + e.source_port,
                    "to": e.target + "." + e.target_port,
                    "kind": e.kind,
                    "adapters": [s.report() for s in e.stages],
                    **({"metadata_schema": e.metadata_schema} if e.metadata_schema else {}),
                    **({"schema_version": e.schema_version} if e.schema_version else {}),
                }
                for e in self.edges
            ],
            "failure_policy": "mute_for_private_route",
            "max_input_frames": self.max_input_frames,
            "endpoints": json.loads(self.endpoints_json),
        }


class DAGCompiler:
    def __init__(self, registry):
        self.registry = registry

    def compile(
        self,
        document,
        input_format,
        *,
        desired_output_format=None,
        negotiated_output_format=None,
    ):
        try:
            return self._compile(
                json.loads(canonical(document)),
                input_format,
                desired_output_format,
                negotiated_output_format,
            )
        except (ValueError, TypeError, KeyError) as exc:
            raise GraphCompileError(str(exc)) from exc

    def _compile(self, graph, source_format, desired, negotiated):
        validate(graph, schema("graph-v1.json"), "graph")
        nodes = {n["id"]: n for n in graph["nodes"]}
        if len(nodes) != len(graph["nodes"]):
            raise ValueError("duplicate node instance id")
        shortcuts = set()
        window_count = 0
        if sum(node["type"] == "core.soundboard" for node in nodes.values()) > 1:
            raise PublicModuleError("soundboard_duplicate_source")
        for node in nodes.values():
            if node["type"] == "core.app_capture":
                app_audio_settings(node.get("settings", {}))
            if node["type"] in {"core.text_source", "core.text_sink"}:
                config = endpoint_settings(node["type"], node.get("settings", {}))
                if config["overlay_enabled"]:
                    window_count += 1
                    hotkey = parse_hotkey(config["overlay_hotkey"])
                    if hotkey and hotkey in shortcuts:
                        raise PublicModuleError("text_overlay_hotkey_duplicate")
                    if hotkey:
                        shortcuts.add(hotkey)
        if window_count > 8:
            raise PublicModuleError("text_overlay_window_limit")
        sources = [key for key, n in nodes.items() if n["type"] in SOURCES | DATA_SOURCES]
        sinks = [key for key, n in nodes.items() if n["type"] in SINKS | DATA_SINKS]
        if not sources or not sinks:
            raise ValueError("at least one source and one sink required")
        audio_sources = [key for key in sources if nodes[key]["type"] in SOURCES]
        audio_sinks = [key for key in sinks if nodes[key]["type"] in SINKS]
        source = next(iter(audio_sources), sources[0])
        sink = next(iter(audio_sinks), sinks[0])
        if isinstance(source_format, Mapping):
            if set(source_format) != set(audio_sources):
                raise ValueError("input formats must name every audio source exactly")
            source_formats = dict(source_format)
        elif isinstance(source_format, AudioFormat):
            source_formats = dict.fromkeys(audio_sources, source_format)
        else:
            raise ValueError("input format must be AudioFormat or a source format mapping")
        if any(not isinstance(fmt, AudioFormat) for fmt in source_formats.values()):
            raise ValueError("each source requires an AudioFormat")
        source_format = source_formats.get(source, AudioFormat(16000))
        for key in audio_sources:
            if nodes[key]["type"] == "core.app_capture":
                source_formats[key] = APP_FORMAT
            elif nodes[key]["type"] == "core.soundboard":
                source_formats[key] = SOUNDBOARD_FORMAT
        source_format = source_formats.get(source, source_format)
        sink_formats, desired_formats = {}, {}
        ports, registrations, configurations = {}, {}, {}
        for key, n in nodes.items():
            if key in sources:
                port = "text" if n["type"] == "core.text_source" else "metadata"
                ports[key] = (
                    ({}, {"audio": {"kind": "audio"}})
                    if key in audio_sources
                    else ({}, {port: _TEXT_PORT if port == "text" else {"kind": "metadata"}})
                )
                if n.get("settings") and n["type"] not in {"core.text_source", "core.app_capture"}:
                    raise ValueError("source formats are supplied externally")
            elif key in sinks:
                port = "text" if n["type"] == "core.text_sink" else "metadata"
                ports[key] = (
                    ({"audio": {"kind": "audio"}}, {})
                    if key in audio_sinks
                    else ({port: _TEXT_PORT if port == "text" else {"kind": "metadata"}}, {})
                )
                if n["type"] != "core.text_sink" and set(n.get("settings", {})) - (
                    {"sample_rate", "channels"} if key in audio_sinks else set()
                ):
                    raise ValueError("unknown sink settings")
            else:
                reg = self.registry.get(n["type"], n.get("module_version"))
                if (
                    n.get("module_version", reg.manifest.document["module_version"])
                    != (reg.manifest.document["module_version"])
                ):
                    raise ValueError(f"{key}: module version mismatch")
                registrations[key] = reg
                configurations[key] = reg.settings(n.get("settings", {}))
                if n["type"] == "org.obliviousmic.subtitles" and configurations[key].get(
                    "enabled", True
                ):
                    hotkey = parse_hotkey(configurations[key].get("overlay_hotkey", ""))
                    if hotkey and hotkey in shortcuts:
                        raise PublicModuleError("text_overlay_hotkey_duplicate")
                    if hotkey:
                        shortcuts.add(hotkey)
                ports[key] = (reg.manifest.ports("inputs"), reg.manifest.ports("outputs"))
        incoming = {key: [] for key in nodes}
        outgoing = {key: [] for key in nodes}
        connected = set()
        for edge in graph["edges"]:
            a, ap = edge["from"].split(".")
            b, bp = edge["to"].split(".")
            if a not in nodes or b not in nodes:
                raise ValueError("unknown edge node")
            left, right = ports[a][1].get(ap), ports[b][0].get(bp)
            if left is None or right is None:
                raise ValueError(f"{edge}: unknown port/direction")
            if left["kind"] != right["kind"]:
                raise ValueError(f"{edge}: incompatible port types")
            left_schema, right_schema = left.get("metadata_schema"), right.get("metadata_schema")
            left_version, right_version = left.get("schema_version"), right.get("schema_version")
            if (
                left_schema
                and right_schema
                and left_schema != right_schema
                or left_version
                and right_version
                and left_version != right_version
                or right_schema
                and nodes[a]["type"] == "core.metadata_source"
            ):
                raise RuntimeFault(
                    "port_contract_mismatch",
                    phase="graph_compile",
                    node_id=b,
                    port=bp,
                    source_node=a,
                    source_port=ap,
                )
            if (b, bp) in connected:
                raise ValueError(f"{b}.{bp}: multiple producers; use explicit Merge")
            connected.add((b, bp))
            record = (a, ap, b, bp, left["kind"])
            incoming[b].append(record)
            outgoing[a].append(record)
        degree = {key: len(value) for key, value in incoming.items()}
        ready, order = sorted(key for key in nodes if not degree[key]), []
        while ready:
            key = ready.pop(0)
            order.append(key)
            for _, _, b, _, _ in outgoing[key]:
                degree[b] -= 1
                if degree[b] == 0:
                    ready.append(b)
                    ready.sort()
        if len(order) != len(nodes):
            raise ValueError("DAG contains a cycle")
        reachable, to_sink = set(sources), set(sinks)
        for key in order:
            if key in reachable:
                reachable.update(e[2] for e in outgoing[key])
        for key in reversed(order):
            if key in to_sink:
                to_sink.update(e[0] for e in incoming[key])
        if reachable != set(nodes) or to_sink != set(nodes):
            raise ValueError("every node must be on a source-to-sink path")
        for key in nodes:
            for port, desc in ports[key][0].items():
                if not desc.get("optional") and (key, port) not in connected:
                    raise ValueError(f"{key}.{port}: required input is unconnected")
        for key in audio_sinks:
            config = nodes[key].get("settings", {})
            fallback = AudioFormat(
                config.get("sample_rate", source_format.sample_rate),
                config.get("channels", source_format.channels),
            )
            desired_formats[key] = (
                desired.get(key, fallback) if isinstance(desired, Mapping) else desired or fallback
            )
            sink_formats[key] = (
                negotiated.get(key, desired_formats[key])
                if isinstance(negotiated, Mapping)
                else negotiated or desired_formats[key]
            )
            if not isinstance(sink_formats[key], AudioFormat) or not isinstance(
                desired_formats[key], AudioFormat
            ):
                raise ValueError("each audio sink requires an AudioFormat")
        for formats in (desired, negotiated):
            if isinstance(formats, Mapping) and set(formats) - set(audio_sinks):
                raise ValueError("unknown audio sink format override")
        desired = desired_formats.get(sink, source_format)
        negotiated = sink_formats.get(sink, source_format)
        outputs = {(key, "audio"): fmt for key, fmt in source_formats.items()}
        endpoints = {
            "inputs": {
                key: {
                    "port": next(iter(ports[key][1])),
                    "kind": next(iter(ports[key][1].values()))["kind"],
                    "format": asdict(source_formats[key]) if key in source_formats else None,
                }
                for key in sources
            },
            "outputs": {
                key: {
                    "port": next(iter(ports[key][0])),
                    "kind": next(iter(ports[key][0].values()))["kind"],
                    "format": asdict(sink_formats[key]) if key in sink_formats else None,
                }
                for key in sinks
            },
        }
        plans, edge_plans = [], []
        bursts = dict.fromkeys(sources, Fraction(0))
        # Paced endpoints carry continuous media. A module keeps that timing
        # only when at least one of its audio inputs carries it forward.
        on_demand = dict.fromkeys(audio_sources, False)
        for key in order:
            if key in sources:
                continue
            inputs = {}
            is_merge = nodes[key]["type"] == "core.merge"
            edges = incoming[key]
            audio_edges = [edge for edge in edges if edge[4] == "audio"]
            continuous = [edge for edge in audio_edges if not on_demand[edge[0]]]
            overlay = is_merge and len(continuous) < len(audio_edges)
            timing_edges = continuous if overlay and continuous else audio_edges
            mix_format = None
            if overlay:
                mix_format = max(
                    (outputs[(a, ap)] for a, ap, _b, _bp, _kind in timing_edges),
                    key=lambda fmt: (fmt.sample_rate, fmt.channels),
                )
            for a, ap, b, bp, kind in edges:
                if kind != "audio":
                    left, right = ports[a][1][ap], ports[b][0][bp]
                    edge_plans.append(
                        EdgePlan(
                            a,
                            ap,
                            b,
                            bp,
                            kind,
                            metadata_schema=left.get("metadata_schema")
                            or right.get("metadata_schema"),
                            schema_version=left.get("schema_version")
                            or right.get("schema_version"),
                        )
                    )
                    continue
                original = outputs[(a, ap)]
                overlay_input = overlay and on_demand[a]
                if key in sinks:
                    target = sink_formats[key]
                else:
                    decl = ports[key][0][bp]
                    # Ordinary joins retain their existing negotiation preference.
                    preferred = mix_format or next(iter(inputs.values()), original)
                    target = AudioFormat(
                        choose(decl["sample_rates"], preferred.sample_rate),
                        choose(decl["channels"], preferred.channels),
                    )
                inputs[bp] = target
                adapters = []
                current = original
                identifier = f"@{a}:{ap}->{b}:{bp}"
                if current.channels != target.channels:
                    if current.channels != 1 and target.channels != 1:
                        raise ValueError("channel mapping supports only N→1 / 1→N")
                    fmt = AudioFormat(current.sample_rate, target.channels)
                    adapters.append(
                        Stage(
                            identifier + ":channels",
                            "core.channel_mapper",
                            current,
                            fmt,
                            canonical({"policy": graph.get("channel_policy", "first")}),
                            "downstream channel constraint",
                        )
                    )
                    current = fmt
                if current.sample_rate != target.sample_rate:
                    params = {"quality": graph.get("resampler_quality", "HQ")}
                    if overlay_input:
                        params["finite_batch"] = True
                    adapters.append(
                        Stage(
                            identifier + ":resample",
                            "core.resampler",
                            current,
                            target,
                            canonical(params),
                            "downstream sample-rate constraint",
                        )
                    )
                if key not in sinks:
                    proc = registrations[key].manifest.processing
                    block = proc.get("exact_block_frames", proc["preferred_block_frames"])
                    if "exact_block_frames" not in proc:
                        # A synthesized utterance may expand many times in frames
                        # during resampling. Batch flexible consumers without
                        # exceeding the bounded 4096-packet transfer contract.
                        block = min(
                            proc["maximum_block_frames"],
                            max(block, ceil(bursts[a] * target.sample_rate / 4096)),
                        )
                    if (
                        on_demand[a]
                        and "exact_block_frames" not in proc
                        and proc["minimum_block_frames"] == 1
                    ):
                        # A generated result may be followed by an arbitrarily long pause.
                        # Flexible processors can consume the final partial block now.
                        block = 1
                    adapters.append(
                        Stage(
                            identifier + ":chunk",
                            "core.chunk_adapter",
                            target,
                            target,
                            canonical(
                                {
                                    "block_frames": block,
                                    "minimum_block_frames": proc["minimum_block_frames"],
                                    "maximum_block_frames": proc["maximum_block_frames"],
                                    "exact": "exact_block_frames" in proc,
                                    "allow_partial_eos": proc.get("allow_partial_eos", False),
                                }
                            ),
                            "module block grid",
                        )
                    )
                edge_plans.append(EdgePlan(a, ap, b, bp, kind, tuple(adapters), overlay_input))
            if key in sinks:
                continue
            anchor = next(iter(inputs.values()), source_format)
            upstream_burst = max(
                (bursts[a] for a, _ap, _b, _bp, _kind in timing_edges),
                default=Fraction(0),
            )
            if overlay:
                config = configurations[key]
                secondary = [edge for edge in audio_edges if on_demand[edge[0]]]
                if config["max_hold_frames"] == 65536:
                    # The default queue can hold one declared utterance at the clock rate.
                    largest = max((bursts[e[0]] for e in secondary), default=Fraction(0))
                    config["max_hold_frames"] = max(65536, ceil(largest * anchor.sample_rate))
                if not continuous:
                    upstream_burst = max(
                        upstream_burst, Fraction(config["max_hold_frames"], anchor.sample_rate)
                    )
                frames = config["max_hold_frames"]
                queue_bytes = frames * anchor.channels * 4 * len(secondary)
                if frames > MAX_OVERLAY_QUEUE_FRAMES or queue_bytes > MAX_AUDIO_QUEUE_BYTES:
                    raise PublicModuleError("audio_burst_memory_budget_exceeded")
            elif is_merge and "max_hold_frames" not in nodes[key].get("settings", {}):
                hold = max(
                    configurations[key]["max_hold_frames"],
                    ceil(upstream_burst * anchor.sample_rate),
                )
                if hold > 1048576:
                    raise ValueError("join burst alignment exceeds bounded frame budget")
                configurations[key]["max_hold_frames"] = hold
            formats = {}
            for port, decl in ports[key][1].items():
                if decl["kind"] == "audio":
                    formats[port] = AudioFormat(
                        choose(decl["sample_rates"], anchor.sample_rate),
                        choose(decl["channels"], anchor.channels),
                    )
                    outputs[(key, port)] = formats[port]
            if formats:
                on_demand[key] = not continuous
            bursts[key] = (
                max(
                    upstream_burst,
                    max(
                        (
                            Fraction(
                                registrations[key].manifest.processing.get(
                                    "maximum_output_frames", 0
                                ),
                                fmt.sample_rate,
                            )
                            for fmt in formats.values()
                        ),
                        default=Fraction(0),
                    ),
                )
                if formats
                else Fraction(0)
            )
            plans.append(
                NodePlan(
                    key,
                    registrations[key],
                    canonical(configurations[key]),
                    canonical({k: asdict(v) for k, v in inputs.items()}),
                    canonical({k: asdict(v) for k, v in formats.items()}),
                )
            )
        identity = {
            "graph": graph,
            "endpoints": endpoints,
            "formats": [asdict(source_format), asdict(desired), asdict(negotiated)],
            "nodes": [
                {
                    "id": n.node_id,
                    "settings": n.settings_json,
                    "inputs": n.inputs_json,
                    "outputs": n.outputs_json,
                    "manifest": n.registration.manifest.document,
                    "schema": n.registration.graph_settings_schema,
                }
                for n in plans
            ],
        }
        return DAGGraph(
            graph["graph_id"],
            graph["revision"],
            hashlib.sha256(canonical(identity).encode()).hexdigest(),
            canonical(graph),
            source_format,
            desired,
            negotiated,
            tuple(plans),
            tuple(edge_plans),
            source,
            sink,
            graph.get("max_input_frames", 65536),
            canonical(endpoints),
        )

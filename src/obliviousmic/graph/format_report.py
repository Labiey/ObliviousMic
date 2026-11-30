"""Read-only per-port formats and resampling locations from a negotiated plan."""

from dataclasses import asdict


def format_report(plan):
    nodes = {}
    if hasattr(plan, "sources"):
        for endpoints, direction in ((plan.sources, "outputs"), (plan.sinks, "inputs")):
            for key, endpoint in endpoints.items():
                nodes[key] = {"inputs": {}, "outputs": {}}
                if endpoint["kind"] == "audio":
                    nodes[key][direction][endpoint["port"]] = endpoint["format"]
        for node in plan.nodes:
            nodes[node.node_id] = {
                direction: {key: asdict(fmt) for key, fmt in node.formats(direction).items()}
                for direction in ("inputs", "outputs")
            }
        edges = [
            {
                "from": edge.source + "." + edge.source_port,
                "to": edge.target + "." + edge.target_port,
            }
            for edge in plan.edges
            if edge.kind == "audio"
        ]
    else:
        nodes[plan.source_id] = {"inputs": {}, "outputs": {"audio": asdict(plan.input_format)}}
        nodes[plan.sink_id] = {"inputs": {"audio": asdict(plan.output_format)}, "outputs": {}}
        for stage in plan.stages:
            if stage.registration:
                nodes[stage.node_id] = {
                    "inputs": {stage.input_port: asdict(stage.input_format)},
                    "outputs": {stage.output_port: asdict(stage.output_format)},
                }
        edges = plan.definition["edges"]
    result = []
    for edge in edges:
        source, port = edge["from"].split(".")
        target, target_port = edge["to"].split(".")
        before = nodes.get(source, {}).get("outputs", {}).get(port)
        after = nodes.get(target, {}).get("inputs", {}).get(target_port)
        if before and after:
            result.append(
                {
                    **edge,
                    "input_rate": before["sample_rate"],
                    "output_rate": after["sample_rate"],
                    "resampling": before["sample_rate"] != after["sample_rate"],
                }
            )
    return {"nodes": nodes, "edges": result}

"""Select a versioned execution plan explicitly; the P2 serial path stays usable."""

from .compiler import GraphCompiler
from .dag import DAGCompiler, DAGGraph
from .dag_runtime import DAGRuntime
from .runtime import GraphRuntime


def compile_graph(document, registry, input_format, **formats):
    compiler = (
        DAGCompiler(registry) if document.get("execution") == "dag" else GraphCompiler(registry)
    )
    return compiler.compile(document, input_format, **formats)


def create_runtime(compiled, **options):
    if isinstance(compiled, DAGGraph) and "queue_limit_frames" not in options:
        # Buffered enhancement and generated speech produce legitimate PCM bursts.
        # Keep the ordinary low-latency budget unless a validated declaration asks
        # for more; explicit caller budgets always win. Generated bursts retain
        # their duration across resampling, within the shared PCM memory bound.
        options["auto_burst_queues"] = True
        options["queue_limit_frames"] = max(
            [65536]
            + [
                node.registration.manifest.processing.get(key, 0)
                for node in compiled.nodes
                for key in ("maximum_output_frames", "maximum_pending_frames")
            ]
        )
    return (DAGRuntime if isinstance(compiled, DAGGraph) else GraphRuntime)(compiled, **options)

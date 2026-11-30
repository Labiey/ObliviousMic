"""Runtime adapter selection with common Module API v1 lifecycle semantics."""

from .python import LifecycleError, ModuleExecutionError, PythonAdapter, State


def create_adapter(registration, node_instance_id):
    kind = registration.manifest.document["runtime"]["kind"]
    if kind == "python":
        return PythonAdapter(registration, node_instance_id)
    if kind == "native":
        from .native import NativeAdapter

        return NativeAdapter(registration, node_instance_id)
    from .process import ProcessAdapter

    return ProcessAdapter(registration, node_instance_id)


__all__ = ["LifecycleError", "ModuleExecutionError", "PythonAdapter", "State"]

from concurrent.futures import ThreadPoolExecutor
from threading import get_ident

import pytest

from obliviousmic.device_control import DeviceControl
from obliviousmic.endpoint_devices import EndpointDeviceHost
from obliviousmic.graph_store import GraphStore
from tests.graph.test_endpoints import graph
from tests.web.test_devices import Stream
from tests.web.test_endpoint_devices import manager


@pytest.mark.parametrize("result", [0, 1, -2147417850])
def test_com_initialization_is_balanced_on_its_owner_and_errors_do_not_leak_threads(result):
    calls = []

    class Com:
        def CoInitializeEx(self, pointer, mode):
            calls.append(("initialize", get_ident(), mode))
            return result

        def CoUninitialize(self):
            calls.append(("uninitialize", get_ident()))

    control = DeviceControl(Com)
    try:
        if result < 0:
            with pytest.raises(RuntimeError, match="windows_audio_com_failed"):
                control.call(lambda: None)
        else:
            owner = control.call(get_ident)
            assert owner != get_ident()
            assert control.call(lambda: control.call(get_ident)) == owner
            assert calls == [("initialize", owner, 0)]
    finally:
        control.close()
    assert not control.thread.is_alive()
    assert [c[0] for c in calls] == (
        ["initialize"] if result < 0 else ["initialize", "uninitialize"]
    )
    assert all(c[1] == control.thread.ident for c in calls)


@pytest.mark.parametrize("fail_start", [False, True])
def test_native_stream_lifetime_uses_one_com_thread_across_jobs_and_retains_failed_bindings(
    tmp_path, monkeypatch, fail_start
):
    import obliviousmic.devices as devices
    from obliviousmic.device_identity import inventory
    from tests.web.test_device_identity import Backend as IdentityBackend

    calls = []
    controls = []

    class Com:
        def CoInitializeEx(self, pointer, mode):
            calls.append(("initialize", get_ident()))
            return 0

        def CoUninitialize(self):
            calls.append(("uninitialize", get_ident()))

    def factory():
        control = DeviceControl(Com)
        controls.append(control)
        return control

    class NativeStream(Stream):
        def __init__(self, **options):
            super().__init__(**options)
            calls.append(("open", get_ident()))

        def start(self):
            calls.append(("start", get_ident()))
            if fail_start:
                raise RuntimeError("fixture private driver error", -9999)
            super().start()

        def stop(self):
            calls.append(("stop", get_ident()))
            super().stop()

        def close(self):
            calls.append(("close", get_ident()))
            super().close()

    backend = IdentityBackend()
    backend.InputStream = backend.OutputStream = NativeStream
    doc = graph(
        [("mic", "core.capture"), ("out", "core.device_sink")], [("mic.audio", "out.audio")]
    )
    control = manager(tmp_path, doc)
    store = GraphStore(tmp_path, control.registry)
    host = EndpointDeviceHost(
        control,
        backend,
        persist_bindings=lambda bindings: store.save_device_bindings(None, bindings),
    )
    host.native_backend = True
    monkeypatch.setattr(devices, "DeviceControl", factory)
    monkeypatch.setattr(devices.sys, "platform", "win32")
    monkeypatch.setattr(host, "_preflight", lambda *_: {"stage": "ready"})
    mic, speaker = [d["id"] for d in inventory(backend)]
    bindings = {"inputs": {"mic": mic}, "outputs": {"out": speaker}}
    try:
        with ThreadPoolExecutor(1) as first_job, ThreadPoolExecutor(1) as second_job:
            future = first_job.submit(host.start, bindings)
            if fail_start:
                with pytest.raises(RuntimeError, match="fixture"):
                    future.result(timeout=5)
                assert host.report()["bindings"] == bindings
                assert host.open_diagnostics["stage"] == "starting_output"
                assert host.open_diagnostics["endpoint"] == "out"
                assert host.open_diagnostics["portaudio_code"] == -9999
                assert "fixture private" not in str(host.report())
            else:
                assert future.result(timeout=5)["state"] == "running"
                owner = host.device_control.thread.ident
                assert calls[0] == ("initialize", owner)
                assert all(thread == owner for _, thread in calls)
                assert not any(kind == "uninitialize" for kind, _ in calls)
            assert second_job.submit(host.stop).result(timeout=5)["state"] == "stopped"
        first_owner = controls[0].thread.ident
        assert all(
            thread == first_owner for kind, thread in calls if kind in {"open", "start", "close"}
        )
        assert all(not item.thread.is_alive() for item in controls)
        assert host.device_control is None
        assert GraphStore(tmp_path, control.registry).load(None)["device_bindings"] == bindings
    finally:
        host.stop()
        control.close()

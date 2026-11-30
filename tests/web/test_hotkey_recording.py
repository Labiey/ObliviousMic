import time
from threading import Event

import pytest

from obliviousmic import hotkey_recording as recording
from obliviousmic.sdk import PublicModuleError
from tests.web.test_api import client, login
from tests.web.test_endpoint_devices import until


def test_native_recording_consumes_browser_shortcuts_repeats_and_releases():
    state = recording.RecordingState()
    assert state.event(0xA2, True) == (False, False)
    for key, text in [(84, "Ctrl+T"), (87, "Ctrl+W"), (90, "Ctrl+Z")]:
        assert state.event(key, True) == (True, True)
        assert state.snapshot()["shortcut"] == text
        seq = state.sequence
        assert state.event(key, True) == (True, False)
        assert state.sequence == seq
        assert state.event(key, False) == (True, False)
    assert state.event(0xA2, False) == (False, False)
    assert not state.held and not state.consumed


def test_recording_resets_rejects_unsupported_keys_and_keeps_dialog_navigation():
    state = recording.RecordingState()
    for key in [9, 13, 32]:
        assert state.event(key, True) == (False, False)
        state.event(key, False)
    assert state.event(46, True) == (True, True)
    assert state.snapshot()["error"] == "hotkey_recording_unsupported"
    assert "46" not in str(state.snapshot())
    state.reset()
    assert state.snapshot()["error"] is None
    assert state.snapshot()["shortcut"] == ""
    state.event(70, True)  # Letter F is not a function key.
    assert state.snapshot()["error"] == "hotkey_recording_unsupported"
    state.event(70, False)
    assert state.event(119, True, injected=True) == (True, True)
    assert state.snapshot()["shortcut"] == "F8"
    state.event(119, False)
    assert state.event(27, True) == (True, True)
    assert state.cancelled


class Function:
    def __init__(self, function):
        self.function = function

    def __call__(self, *args):
        return self.function(*args)


@pytest.fixture
def native(monkeypatch):
    class User:
        window = 1

        def __init__(self):
            self.GetForegroundWindow = Function(lambda: self.window)
            self.PeekMessageW = Function(lambda *_: 0)
            self.TranslateMessage = Function(lambda *_: 0)
            self.DispatchMessageW = Function(lambda *_: 0)

    user = User()
    hooks = []

    class Hook:
        def __init__(self, _hotkey, trigger, *, state, active):
            self.closed = Event()
            hooks.append(self)

        def close(self):
            self.closed.set()

    monkeypatch.setattr(recording.sys, "platform", "win32")
    monkeypatch.setattr(recording.ctypes, "WinDLL", lambda *_args, **_kwargs: user, raising=False)
    monkeypatch.setattr(recording, "KeyboardHook", Hook)
    return user, hooks


def test_native_cancel_and_service_shutdown_release_hooks(native):
    _, hooks = native
    manager = recording.RecordingManager()
    result = manager.start()
    assert result["state"] == "recording"
    with pytest.raises(PublicModuleError, match="hotkey_recording_busy"):
        manager.start()
    with pytest.raises(PublicModuleError, match="hotkey_recording_expired"):
        manager.cancel("some-other-window")
    manager.reset(result["recording_id"])
    assert manager.report(result["recording_id"])["sequence"] == 1
    manager.cancel(result["recording_id"])
    assert hooks[0].closed.is_set()
    manager.start()
    manager.close()
    assert hooks[1].closed.is_set()


@pytest.mark.parametrize("reason", ["timed_out", "disconnected", "blurred"])
def test_recording_watchdogs_release_without_browser_cleanup(native, monkeypatch, reason):
    user, hooks = native
    if reason == "timed_out":
        monkeypatch.setattr(recording.NativeRecording, "MAX_SECONDS", 0.05)
    if reason == "disconnected":
        monkeypatch.setattr(recording.NativeRecording, "LEASE_SECONDS", 0.05)
    session = recording.NativeRecording()
    try:
        if reason == "blurred":
            user.window = 2
        if reason == "timed_out":
            while session.report()["state"] == "recording":
                time.sleep(0.005)
        until(lambda: hooks[0].closed.is_set())
        assert session.report(ping=False)["state"] == reason
    finally:
        session.close()


def test_recording_api_requires_authentication_and_keeps_keyboard_data_ephemeral(tmp_path, native):
    from obliviousmic.web.service import WebService

    service = WebService(tmp_path)
    with client(service) as c:
        assert c.post("/api/v1/hotkey-recordings").status_code == 401
        assert service.hotkey_recordings.current is None
        login(c)
        assert (
            c.post(
                "/api/v1/hotkey-recordings", headers={"origin": "https://example.com"}
            ).status_code
            == 403
        )
        result = c.post("/api/v1/hotkey-recordings").json()
        identifier = result["recording_id"]
        state = service.hotkey_recordings.current.keys
        state.event(0xA2, True)
        state.event(87, True)
        assert c.get(f"/api/v1/hotkey-recordings/{identifier}").json()["shortcut"] == "Ctrl+W"
        assert c.post(f"/api/v1/hotkey-recordings/{identifier}/reset").json()["shortcut"] == ""
        assert (
            c.post(f"/api/v1/hotkey-recordings/{identifier}/cancel").json()["state"] == "cancelled"
        )
        assert service.jobs.list() == []
        assert not any("Ctrl+W" in p.read_text("utf-8") for p in tmp_path.rglob("*.json"))


def test_recording_on_unsupported_platform_does_not_install_any_hook(monkeypatch):
    monkeypatch.setattr(recording.sys, "platform", "linux")
    with pytest.raises(PublicModuleError, match="hotkey_recording_requires_windows"):
        recording.NativeRecording()

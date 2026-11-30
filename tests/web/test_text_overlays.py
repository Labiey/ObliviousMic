import json
from fractions import Fraction

import pytest

from obliviousmic.endpoint_devices import EndpointDeviceHost
from obliviousmic.graph.dag import DAGCompiler
from obliviousmic.sdk import AudioFormat, PublicModuleError, TextSegment
from obliviousmic.text_hotkey import HotkeyState, parse_hotkey
from obliviousmic.text_overlay import CaptionHistory, caption_text, endpoint_settings
from tests.graph.test_endpoints import graph, registry
from tests.web.test_endpoint_devices import Backend, manager, until


def document(enabled=True):
    doc = graph(
        [("keyboard", "core.text_source"), ("captions", "core.text_sink")],
        [("keyboard.text", "captions.text")],
    )
    for node in doc["nodes"]:
        node["settings"] = {"overlay_enabled": enabled}
    return doc


class Window:
    def __init__(self, endpoint, kind, config, receive):
        self.endpoint, self.kind, self.config = endpoint, kind, config
        self.receive = receive
        self.closed = False
        self.sent, self.packets = [], []

    def send(self, value):
        self.sent.append(value)
        return not self.closed

    def caption(self, packet):
        self.packets.append(packet)

    def close(self):
        self.closed = True

    def report(self):
        return {"state": "closed" if self.closed else "ready", "visible": False}


def test_caption_shortcut_is_optional_validated_and_conflicts_with_input():
    assert endpoint_settings("core.text_sink", {})["overlay_hotkey"] == ""
    with pytest.raises(PublicModuleError, match="hotkey_invalid"):
        endpoint_settings("core.text_sink", {"overlay_enabled": True, "overlay_hotkey": "t"})
    doc = document()
    doc["nodes"][1]["settings"]["overlay_hotkey"] = "Control+ALT+t"
    with pytest.raises(ValueError, match="hotkey_duplicate"):
        DAGCompiler(registry()).compile(doc, AudioFormat(16000))
    doc["nodes"][1]["settings"]["overlay_hotkey"] = "Ctrl+Alt+C"
    DAGCompiler(registry()).compile(doc, AudioFormat(16000))


def test_native_shortcut_matching_consumes_only_the_combination_and_handles_repeat_and_release():
    state = HotkeyState("Ctrl+Alt+T")
    assert parse_hotkey("alt+control+t") == parse_hotkey("CTRL+ALT+T")
    assert state.event(0xA2, True) == (False, False)
    assert state.event(0xA4, True) == (False, False)
    assert state.event(84, True, injected=True) == (False, False)
    assert state.event(84, True) == (True, True)
    assert state.event(84, True) == (True, False)
    assert state.event(0xA2, False) == (False, False)
    assert state.event(84, False) == (True, False)
    assert state.event(85, True) == (False, False)
    assert HotkeyState("").event(84, True) == (False, False)
    state = HotkeyState("Ctrl+T")
    state.event(0xA2, True)
    state.event(0xA3, True)
    state.event(0xA2, False)
    assert state.event(84, True) == (True, True)


@pytest.mark.parametrize(
    "invalid", ["t", "enter", "Ctrl+Ctrl+T", "Ctrl+", "Ctrl+Q+T", "Ctrl+Alt+Delete"]
)
def test_unsafe_or_ambiguous_hotkeys_are_rejected(invalid):
    with pytest.raises(PublicModuleError, match="text_overlay_hotkey_invalid"):
        parse_hotkey(invalid)


def test_disabled_default_and_compiler_validate_options_and_shortcut_collisions():
    assert not endpoint_settings("core.text_source", {})["overlay_enabled"]
    assert endpoint_settings("core.text_sink", {})["overlay_max_sentences"] == 3
    for settings in (
        {"overlay_opacity": 2},
        {"overlay_max_sentences": 0},
        {"model_path": "private"},
    ):
        with pytest.raises(PublicModuleError, match="settings_invalid"):
            endpoint_settings("core.text_sink", settings)
    doc = document()
    doc["nodes"].append(
        {
            "id": "another",
            "type": "core.text_source",
            "settings": {"overlay_enabled": True, "overlay_hotkey": "alt+CONTROL+t"},
        }
    )
    doc["edges"].append({"from": "another.text", "to": "captions.text"})
    with pytest.raises(ValueError, match="hotkey_duplicate"):
        DAGCompiler(registry()).compile(doc, AudioFormat(16000))
    doc = document()
    for index in range(8):
        doc["nodes"].append(
            {"id": f"sink{index}", "type": "core.text_sink", "settings": {"overlay_enabled": True}}
        )
        doc["edges"].append({"from": "keyboard.text", "to": f"sink{index}.text"})
    with pytest.raises(ValueError, match="window_limit"):
        DAGCompiler(registry()).compile(doc, AudioFormat(16000))


def test_caption_partial_revisions_replace_text_and_retention_and_expiry_are_bounded():
    history = CaptionHistory()

    def text(id, value, revision=0):
        return TextSegment(id, value, Fraction(0), Fraction(1), "zh", revision=revision)

    history.add(text("one", "第一句。第二句。"), 10)
    history.add(text("two", "你好", 0), 11)
    assert history.add(text("two", "你好世界。", 1), 12)
    assert not history.add(text("two", "迟到的旧结果", 0), 13)
    assert caption_text(history.snapshot(), 2, now=12) == "第二句。\n你好世界。"
    assert caption_text(history.snapshot(), 2, 2, now=13) == "你好世界。"
    assert caption_text(history.snapshot(), 2, 2, now=15) == ""
    history.add(text("three", "Hello. World! こんにちは。"), 15)
    assert caption_text(history.snapshot(), 2, now=15) == "World!\nこんにちは。"
    for index in range(300):
        history.add(text(str(index), "x" * 1000), index)
    assert len(history.entries) <= 256
    assert sum(len(v["text"]) for v in history.entries.values()) <= 65536


def test_gui_input_uses_the_live_text_route_and_output_is_independent_from_webui_reads(tmp_path):
    control = manager(tmp_path, document())
    host = EndpointDeviceHost(control, Backend(), overlay_factory=Window)
    try:
        assert not host.overlays  # Validation/application never opens windows or hooks.
        host.start({"inputs": {}, "outputs": {}})
        source, sink = host.overlays["keyboard"], host.overlays["captions"]
        source.receive(source, {"request_id": 7, "text": "私有测试文字"})
        until(lambda: host.data_counts["captions"] == 1)
        assert source.sent[-1] == {"action": "ack", "request_id": 7, "accepted": True}
        assert sink.packets[0].value["text"] == "私有测试文字"
        assert host.take_data("captions")[0].value["text"] == "私有测试文字"
        assert len(sink.packets) == 1
        assert "私有测试文字" not in json.dumps(host.report(), ensure_ascii=False)
        assert host.control_overlay("keyboard", "show") == {"accepted": True}
        assert source.sent[-1] == {"action": "show"}
        host.end_text("keyboard")
        assert source.closed and not sink.closed
        host.stop()
        assert sink.closed and not host.overlays
        host.start({"inputs": {}, "outputs": {}})
        source.receive(source, {"request_id": 8, "text": "stale session"})
        until(lambda: host.overlay_requests.empty())
        assert not host.data_counts["captions"]
        assert host.overlays["keyboard"] is not source
    finally:
        host.stop()
        control.close()


def test_stopping_a_session_closes_overlays_after_the_audio_worker_exits(tmp_path):
    closed_after_worker_exit = []

    class TrackingWindow(Window):
        def close(self):
            closed_after_worker_exit.append(not host.worker.is_alive())
            super().close()

    control = manager(tmp_path, document())
    host = EndpointDeviceHost(control, Backend(), overlay_factory=TrackingWindow)
    try:
        host.start({"inputs": {}, "outputs": {}})
        assert host.stop()["state"] == "stopped"
        assert closed_after_worker_exit == [True, True]
    finally:
        host.stop()
        control.close()


def test_disabled_windows_do_not_launch_processes(tmp_path):
    control = manager(tmp_path, document(False))

    def fail(*args):
        raise AssertionError("disabled overlay must not launch")

    host = EndpointDeviceHost(control, Backend(), overlay_factory=fail)
    try:
        host.start({"inputs": {}, "outputs": {}})
        assert not host.overlays
    finally:
        host.stop()
        control.close()


def test_failed_overlay_start_closes_all_owned_windows(tmp_path):
    created = []

    def fails_second(*args):
        if created:
            raise PublicModuleError("text_overlay_unavailable")
        created.append(Window(*args))
        return created[-1]

    control = manager(tmp_path / "failure", document())
    host = EndpointDeviceHost(control, Backend(), overlay_factory=fails_second)
    try:
        with pytest.raises(PublicModuleError, match="text_overlay_unavailable"):
            host.start({"inputs": {}, "outputs": {}})
        assert created[0].closed and not host.overlays
        assert host.state == "error"
    finally:
        host.stop()
        control.close()


def test_http_window_controls_preserve_text_privacy_and_reject_unknown_commands(tmp_path):
    from obliviousmic.web.service import WebService
    from tests.web.test_api import client, login

    service = WebService(tmp_path)
    tx = service.manager.stage(document(), expected_revision=0)
    service.manager.request_commit(tx.id, idle=True)
    host = EndpointDeviceHost(service.manager, Backend(), overlay_factory=Window)
    service.endpoint_devices = host
    with client(service) as c:
        login(c)
        host.start({"inputs": {}, "outputs": {}})
        path = "/api/v1/endpoint-devices/overlays/keyboard"
        assert c.post(path, json={"action": "show"}).json() == {"accepted": True}
        assert host.overlays["keyboard"].sent[-1] == {"action": "show"}
        assert (
            c.post(path, json={"action": "submit", "text": "not a window command"}).status_code
            == 400
        )
        assert c.post(path, json={"action": {}}).status_code == 400
        host.send_text("keyboard", "private fixture")
        until(lambda: host.data_counts["captions"] == 1)
        assert "private fixture" not in c.get("/api/v1/metrics").text
        host.stop()
        assert c.post(path, json={"action": "show"}).status_code == 400

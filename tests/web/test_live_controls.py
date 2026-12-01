from __future__ import annotations

import threading

from obliviousmic.sdk import FlushResult, Latency, Manifest, ModuleRegistration
from obliviousmic.web.service import WebService
from tests.graph.test_transactions import graph, packet
from tests.helpers import declaration
from tests.web.test_api import client, login, wait


class _DemoLiveControlsModule:
    MANIFEST = declaration("test.live_controls_demo")

    SETTINGS_SCHEMA = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "mode": {
                "type": "string",
                "default": "bypass",
                "apply_policy": "hot",
            },
            "voice": {
                "type": "string",
                "default": "alpha",
                "apply_policy": "hot",
            },
            "muted": {
                "type": "boolean",
                "default": False,
                "apply_policy": "hot",
            },
            "pitch": {
                "type": "integer",
                "default": 0,
                "minimum": -12,
                "maximum": 12,
                "apply_policy": "hot",
            },
            "cold_setting": {
                "type": "string",
                "default": "fixed",
                "apply_policy": "reprepare",
            },
            "api_secret": {
                "type": "string",
                "default": "top-secret",
                "apply_policy": "hot",
                "secret": True,
            },
        },
    }

    def __init__(self, *, fail_describe: bool = False):
        self.settings: dict = {}
        self.fail_describe = fail_describe

    def describe(self):
        return self.MANIFEST

    def prepare(self, _context, settings):
        self.settings = dict(settings)

    def start(self, _stream):
        pass

    def process(self, bundle):
        return bundle

    def update_parameters(self, change):
        self.settings.update(change)

    def describe_live_controls(self):
        if self.fail_describe:
            raise RuntimeError("boom")
        return {
            "schema_version": 1,
            "title": {"zh-CN": "示例实时面板", "en": "Demo Live Panel"},
            "status": [
                {
                    "id": "engine",
                    "label": {"zh-CN": "引擎", "en": "Engine"},
                    "state": "ready",
                    "text": {"zh-CN": "就绪", "en": "Ready"},
                }
            ],
            "controls": [
                {
                    "id": "mode",
                    "kind": "segmented",
                    "label": {"zh-CN": "模式", "en": "Mode"},
                    "options": [
                        {"value": "bypass", "label": {"zh-CN": "直通", "en": "Bypass"}},
                        {"value": "fx", "label": {"zh-CN": "效果", "en": "FX"}},
                    ],
                },
                {
                    "id": "voice",
                    "kind": "select",
                    "label": {"zh-CN": "角色", "en": "Voice"},
                    "options": [
                        {"value": "alpha", "label": {"zh-CN": "角色甲", "en": "Alpha"}},
                        {"value": "beta", "label": {"zh-CN": "角色乙", "en": "Beta"}},
                    ],
                },
                {
                    "id": "muted",
                    "kind": "toggle",
                    "label": {"zh-CN": "静音", "en": "Mute"},
                    "tone": "danger",
                },
                {
                    "id": "pitch",
                    "kind": "range",
                    "label": {"zh-CN": "音调", "en": "Pitch"},
                    "min": -12,
                    "max": 12,
                    "step": 1,
                    "unit": "st",
                },
                # Must be stripped by host validation:
                {"id": "cold_setting", "kind": "toggle", "label": "Cold"},
                {"id": "api_secret", "kind": "toggle", "label": "Secret"},
                {"id": "undeclared_key", "kind": "toggle", "label": "Unknown"},
            ],
        }

    def report_latency(self):
        return Latency()

    def flush(self):
        return FlushResult()

    def reset(self, _reason):
        pass

    def stop(self):
        pass

    def dispose(self):
        pass


def _demo_graph(revision=1):
    return graph(revision=revision, kind="test.live_controls_demo")


def _register_demo(service, *, fail_describe=False):
    service.registry.register(
        ModuleRegistration(
            Manifest(_DemoLiveControlsModule.MANIFEST),
            _DemoLiveControlsModule.SETTINGS_SCHEMA,
            lambda: _DemoLiveControlsModule(fail_describe=fail_describe),
        )
    )


def test_modules_without_live_controls_return_empty_panels(tmp_path):
    service = WebService(tmp_path)
    with client(service) as c:
        login(c)
        assert c.get("/api/v1/live-controls").json()["panels"] == []
        wait(service, service.graph_transaction(graph(), 0, "warm"))
        response = c.get("/api/v1/live-controls")
        assert response.status_code == 200
        assert response.json()["panels"] == []


def test_live_controls_discover_validate_and_apply_hot_changes(tmp_path):
    service = WebService(tmp_path)
    _register_demo(service)
    with client(service) as c:
        login(c)
        tx = wait(service, service.graph_transaction(_demo_graph(), 0, "warm"))
        assert tx["result"]["state"] == "COMMITTED"
        res = c.get("/api/v1/live-controls")
        assert res.status_code == 200
        body = res.json()
        assert len(body["panels"]) == 1
        panel = body["panels"][0]
        assert panel["node_id"] == "module"
        assert [ctrl["id"] for ctrl in panel["controls"]] == ["mode", "voice", "muted", "pitch"]
        assert panel["status"][0]["state"] == "ready"

        # Invalid option / out-of-range / cold parameter are rejected
        assert (
            c.post(
                "/api/v1/live-controls/module",
                json={"change": {"voice": "gamma"}},
            ).status_code
            == 400
        )
        assert (
            c.post(
                "/api/v1/live-controls/module",
                json={"change": {"pitch": 99}},
            ).status_code
            == 400
        )
        assert (
            c.post(
                "/api/v1/live-controls/module",
                json={"change": {"cold_setting": "x"}},
            ).status_code
            == 400
        )

        # Valid live update queues and immediately reflects pending state
        update = c.post(
            "/api/v1/live-controls/module",
            json={"change": {"mode": "fx", "voice": "beta", "muted": True, "pitch": 3}},
        )
        assert update.status_code == 200
        updated_panel = update.json()["panel"]
        values = {ctrl["id"]: ctrl["value"] for ctrl in updated_panel["controls"]}
        assert values == {"mode": "fx", "voice": "beta", "muted": True, "pitch": 3}
        assert updated_panel["pending"] is True

        # Second write while pending returns 409 conflict
        busy = c.post("/api/v1/live-controls/module", json={"change": {"muted": False}})
        assert busy.status_code == 409
        assert busy.json()["error"] == "live_controls_busy"

        # Process one audio packet to apply at block boundary
        service.manager.process(packet())
        after = c.get("/api/v1/live-controls").json()["panels"][0]
        assert after["parameter_revision"] == 1
        assert after["pending"] is False
        assert {ctrl["id"]: ctrl["value"] for ctrl in after["controls"]} == {
            "mode": "fx",
            "voice": "beta",
            "muted": True,
            "pitch": 3,
        }


def test_faulty_describe_live_controls_does_not_break_audio(tmp_path):
    service = WebService(tmp_path)
    _register_demo(service, fail_describe=True)
    with client(service) as c:
        login(c)
        tx = wait(service, service.graph_transaction(_demo_graph(), 0, "warm"))
        assert tx["result"]["state"] == "COMMITTED"
        res = c.get("/api/v1/live-controls")
        assert res.status_code == 200
        assert res.json()["panels"] == []
        # Audio processing still succeeds cleanly
        outputs = service.manager.process(packet())
        assert len(outputs) == 1


def test_live_controls_cache_survives_busy_dsp_lock_after_update(tmp_path):
    service = WebService(tmp_path)
    _register_demo(service)
    with client(service) as c:
        login(c)
        tx = wait(service, service.graph_transaction(_demo_graph(), 0, "warm"))
        assert tx["result"]["state"] == "COMMITTED"
        update = c.post("/api/v1/live-controls/module", json={"change": {"muted": True}})
        assert update.status_code == 200

        # Hold manager.lock from another thread to simulate an active DSP tick.
        locked = threading.Event()
        release = threading.Event()

        def hold():
            with service.manager.lock:
                locked.set()
                release.wait(timeout=2.0)

        worker = threading.Thread(target=hold)
        worker.start()
        assert locked.wait(timeout=1.0)
        try:
            body = c.get("/api/v1/live-controls").json()
            assert len(body["panels"]) == 1
            vals = {ctrl["id"]: ctrl["value"] for ctrl in body["panels"][0]["controls"]}
            assert vals["muted"] is True
        finally:
            release.set()
            worker.join(timeout=2.0)

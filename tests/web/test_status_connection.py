import base64
import json
import os
import socket
import threading
from time import monotonic, sleep

import pytest
import uvicorn
from starlette.websockets import WebSocketDisconnect

from obliviousmic.web.api import create_app
from obliviousmic.web.service import WebService
from tests.web.test_api import client, login


def test_delayed_pong_does_not_expire_a_real_monitor_connection(tmp_path):
    """Deliberately ignore Pings; the regular monitor stream must stay alive."""
    service = WebService(tmp_path / "data")
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(16)
    port = listener.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(
            create_app(service),
            host="127.0.0.1",
            port=port,
            log_level="error",
            ws_ping_interval=0.03,
            ws_ping_timeout=None,
        )
    )
    thread = threading.Thread(target=lambda: server.run(sockets=[listener]), daemon=True)
    thread.start()
    try:
        deadline = monotonic() + 5
        while not server.started:
            assert thread.is_alive() and monotonic() < deadline
            sleep(0.01)
        with socket.create_connection(("127.0.0.1", port), timeout=3) as raw:
            key = base64.b64encode(os.urandom(16)).decode("ascii")
            raw.sendall(
                (
                    f"GET /ws/v1/events HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                    f"Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n"
                    "Sec-WebSocket-Version: 13\r\n\r\n"
                ).encode("ascii")
            )
            with raw.makefile("rb") as stream:
                assert b"101 Switching Protocols" in stream.readline()
                while stream.readline() != b"\r\n":
                    pass
                pings, types = 0, set()
                deadline = monotonic() + 0.35
                while monotonic() < deadline:
                    header = stream.read(2)
                    assert len(header) == 2, "monitor disconnected while Pong was delayed"
                    opcode, size = header[0] & 15, header[1] & 127
                    if size in (126, 127):
                        size = int.from_bytes(stream.read(2 if size == 126 else 8), "big")
                    payload = stream.read(size)
                    assert len(payload) == size
                    assert opcode != 8, "server closed a live monitor due to missing Pong"
                    if opcode == 9:
                        pings += 1  # Never send a Pong back.
                    elif opcode == 1:
                        types.add(json.loads(payload)["type"])
                assert pings >= 3
                assert {"metrics", "audio_levels", "identity_monitor"} <= types
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        listener.close()
        assert not thread.is_alive()


def test_monitor_snapshot_failure_is_diagnosed_and_does_not_stop_audio_runtime(tmp_path, caplog):
    service = WebService(tmp_path)
    original = service.identity_monitor
    failed = False

    def snapshot():
        nonlocal failed
        if not failed:
            failed = True
            raise RuntimeError("private diagnostic data must not be logged")
        return original()

    service.identity_monitor = snapshot
    runtime = service.manager.active
    with client(service) as c:
        login(c)
        with c.websocket_connect("ws://127.0.0.1/ws/v1/events") as ws:
            assert ws.receive_json()["type"] == "metrics"
            assert ws.receive_json()["type"] == "audio_levels"
            with pytest.raises(WebSocketDisconnect) as error:
                ws.receive_json()
            assert error.value.code == 1011
        assert service.manager.active is runtime
        assert "WebUI event stream interrupted (RuntimeError)" in caplog.text
        assert "private diagnostic data" not in caplog.text
        with c.websocket_connect("ws://127.0.0.1/ws/v1/events") as ws:
            assert [ws.receive_json()["type"] for _ in range(3)] == [
                "metrics",
                "audio_levels",
                "identity_monitor",
            ]
        assert c.get("/api/v1/metrics").status_code == 200

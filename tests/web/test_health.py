from fractions import Fraction

from fastapi.testclient import TestClient

from obliviousmic.diagnostics import diagnostic_log, record
from obliviousmic.web.api import create_app
from obliviousmic.web.health import LOG_PREVIEW_BYTES
from obliviousmic.web.service import WebService
from tests.graph.test_endpoints import audio
from tests.graph.test_endpoints import graph as named_graph
from tests.graph.test_transactions import graph
from tests.web.test_api import login, wait
from tests.web.test_endpoint_devices import until


def test_standalone_health_reports_applied_graph_and_uses_local_auth(tmp_path):
    service = WebService(tmp_path)
    assert (
        wait(service, service.graph_transaction(graph(), 0, "warm"))["result"]["state"]
        == "COMMITTED"
    )
    app = create_app(service, token="test-token", static_directory=tmp_path / "missing")
    with (
        diagnostic_log(tmp_path) as current,
        TestClient(app, base_url="http://127.0.0.1") as client,
    ):
        assert client.get("/").status_code == 503
        assert "<title>ObliviousMic" in client.get("/health").text
        assert client.get("/health-assets/health.js").status_code == 200
        for path in ("", "/logs", f"/logs/{current.name}"):
            assert client.get(f"/api/v1/health{path}").status_code == 401
        login(client)
        record("graph_failed", reason="test_fault", node_id="module")
        until(lambda: current.stat().st_size > 0)
        report = client.get("/api/v1/health").json()
        assert not report["webui_built"]
        assert report["graph"]["revision"] == 1
        assert report["modules"] == [
            {
                "id": "module",
                "module": "org.obliviousmic.loudness",
                "version": "1.0.0",
                "request": {},
            }
        ]
        assert report["logs"] == {
            "directory": str(current.parent),
            "current": current.name,
            "retention": 20,
            "recording": True,
        }
        assert report["failure"]["node_id"] == "module"
        assert report["failure"]["reason"] == "test_fault"


def test_health_exposes_a_live_mix_warning_and_its_recovery(tmp_path):
    service = WebService(tmp_path)
    document = named_graph(
        [("a", "core.source"), ("b", "core.source"), ("mix", "core.merge"), ("out", "core.sink")],
        [("a.audio", "mix.in1"), ("b.audio", "mix.in2"), ("mix.audio", "out.audio")],
    )
    assert (
        wait(service, service.graph_transaction(document, 0, "warm"))["result"]["state"]
        == "COMMITTED"
    )
    rate = service.manager.compiled.sources["a"]["format"]["sample_rate"]
    block = rate // 100
    with TestClient(create_app(service), base_url="http://127.0.0.1") as client:
        service.manager.process_endpoints({"a": audio(rate, block)}, playout_time=Fraction(1, 2))
        [warning] = client.get("/api/v1/health").json()["merge_warnings"]
        assert (warning["node_id"], warning["port"]) == ("mix", "in2")
        assert "outcome" not in warning
        service.manager.process_endpoints(
            {"a": audio(rate, block, start=block), "b": audio(rate, block * 2)},
            playout_time=Fraction(1, 2),
        )
        service.manager.process_endpoints(
            {"a": audio(rate, block, start=block * 2)}, playout_time=Fraction(1, 2)
        )
        [ongoing] = client.get("/api/v1/health").json()["merge_warnings"]
        assert ongoing["id"] == warning["id"] and "outcome" not in ongoing
        service.manager.process_endpoints(
            {
                "a": audio(rate, block * 10, start=block * 3),
                "b": audio(rate, block * 11, start=block * 2),
            },
            playout_time=Fraction(1, 2),
        )
        [finished] = client.get("/api/v1/health").json()["merge_warnings"]
        assert finished["id"] == warning["id"] and finished["outcome"] == "recovered"
        assert finished["silence_ms"] == 20


def test_health_history_previews_and_prunes_without_exposing_other_files(tmp_path):
    with diagnostic_log(tmp_path) as current:
        older = current.parent / "backend-2026-01-01_00-00-00.000000.log"
        first = "x" * LOG_PREVIEW_BYTES + "\n"
        older.write_bytes((first + "历史日志\n").encode("utf-8"))
        (current.parent / "notes.txt").write_text("local file", encoding="utf-8")
        app = create_app(root=tmp_path)
        with TestClient(app, base_url="http://127.0.0.1") as client:
            url = "/api/v1/health/logs"
            assert client.get(url).json()["files"] == [current.name, older.name]
            assert client.get(f"{url}/{older.name}").json() == {
                "text": "历史日志\n",
                "truncated": True,
            }
            full_log = client.get(f"{url}/{older.name}?full=true")
            assert full_log.headers["content-type"] == "text/plain; charset=utf-8"
            assert full_log.content == older.read_bytes()
            assert client.get(f"{url}/notes.txt?full=true").status_code == 404
            for invalid in (0, -1, True, "2", 1.5):
                assert (
                    client.put("/api/v1/preferences", json={"log_retention": invalid}).status_code
                    == 400
                )
            preferences = client.put("/api/v1/preferences", json={"log_retention": 1})
            assert preferences.json()["log_retention"] == 1
            assert client.get(url).json()["files"] == [current.name]
            assert client.get(f"{url}/{older.name}").status_code == 404
    assert current.is_file() and not older.exists() and (current.parent / "notes.txt").is_file()

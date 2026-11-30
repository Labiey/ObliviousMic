import pytest

from tools.soak_real_models import Timings, copy_private_workspace, fingerprint, save_report


def test_soak_histogram_bounds_memory_and_retains_exact_count_total_max():
    timings = Timings()
    assert timings.report()["quantiles_ms_approx"] == {}
    size = timings.bins.nbytes
    for _ in range(10000):
        timings.add(0.02)
    timings.add(0.12)
    report = timings.report()
    assert report["calls"] == 10001
    assert report["total_seconds"] == pytest.approx(200.12)
    assert report["max_ms"] == 120
    assert 20 <= report["quantiles_ms_approx"]["p99"] <= 21.2
    assert timings.bins.nbytes == size


def test_soak_workspace_copy_isolated_from_source_and_rejects_nested_or_existing(tmp_path):
    source = tmp_path / "source"
    for name in ("assets", "profiles", "plugins-data", "state"):
        folder = source / name
        folder.mkdir(parents=True)
        (folder / "fixture.json").write_text('{"test":true}')
    (source / "state" / "active_workspace.json").write_text('{"profile_id":null}')
    before = fingerprint(source)
    copy_private_workspace(source, tmp_path / "copy")
    assert fingerprint(tmp_path / "copy") == before
    (tmp_path / "copy" / "assets" / "fixture.json").write_text("changed")
    assert fingerprint(source) == before
    for target in (source, source / "nested", tmp_path / "copy", tmp_path):
        with pytest.raises(ValueError, match="separate"):
            copy_private_workspace(source, target)


def test_report_retries_transient_windows_delete_sharing_and_preserves_old_data(
    tmp_path, monkeypatch
):
    from pathlib import Path

    report = tmp_path / "report.json"
    report.write_text('{"previous":true}')
    replace = Path.replace
    attempts = []

    def held(path, target):
        attempts.append(1)
        if len(attempts) < 3:
            assert report.read_text() == '{"previous":true}'
            raise PermissionError("Windows reader holds the destination")
        return replace(path, target)

    monkeypatch.setattr(Path, "replace", held)
    monkeypatch.setattr("tools.soak_real_models.sleep", lambda _: None)
    save_report(report, {"current": True})
    assert len(attempts) == 3
    assert '"current": true' in report.read_text()
    assert not report.with_suffix(".partial").exists()


def test_report_persistent_permission_failure_is_bounded_and_keeps_recovery_copy(
    tmp_path, monkeypatch
):
    from pathlib import Path

    report = tmp_path / "report.json"
    report.write_text('{"previous":true}')
    attempts = []

    def held(*_):
        attempts.append(1)
        raise PermissionError("persistent denial")

    monkeypatch.setattr(Path, "replace", held)
    monkeypatch.setattr("tools.soak_real_models.sleep", lambda _: None)
    with pytest.raises(PermissionError):
        save_report(report, {"current": True})
    assert len(attempts) == 40
    assert report.read_text() == '{"previous":true}'
    assert '"current": true' in report.with_suffix(".partial").read_text()


def test_external_cpu_worker_is_prepared_then_activated_without_a_python_launcher_tree():
    import psutil

    from tools.soak_real_models import activate_load, prepare_load, stop_load

    children = prepare_load(1)
    child = children[0]
    try:
        assert child.poll() is None
        descendants = psutil.Process(child.pid).children(recursive=True)
        # CREATE_NO_WINDOW can still have a hidden Windows conhost sidecar.
        assert not any(p.name().lower().startswith("python") for p in descendants)
        activate_load(children, 0.2)
        assert child.wait(timeout=5) == 0
    finally:
        stop_load(children)
    assert child.stdin.closed and child.stdout.closed


def test_cancel_prepared_cpu_workers_releases_processes_and_readiness_threads():
    from threading import enumerate as threads

    import psutil

    from tools.soak_real_models import prepare_load, stop_load

    children = prepare_load(2)
    pids = [child.pid for child in children]
    stop_load(children)
    assert not any(psutil.pid_exists(pid) for pid in pids)
    assert not any(t.name.startswith("soak-load-ready") for t in threads())

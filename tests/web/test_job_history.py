import json
import os
from threading import Event

import pytest
from fastapi.testclient import TestClient

from obliviousmic.diagnostics import diagnostic_log
from obliviousmic.jobs import JobManager
from obliviousmic.web.api import create_app


def test_history_keeps_ten_finished_jobs_and_survives_restart(tmp_path):
    jobs = JobManager(root=tmp_path)
    ids = []
    try:
        for index in range(15):

            def task(ctx, index=index):
                if index % 3 == 0:
                    raise ValueError("test failure")
                if index % 3 == 1:
                    ctx.event.set()
                    ctx.checkpoint()
                return {"index": index}

            job_id = jobs.submit("sample", task)["job_id"]
            jobs.futures[job_id].result(timeout=3)
            ids.append(job_id)
        assert [r["job_id"] for r in jobs.list()] == ids[-10:][::-1]
        assert set(jobs.futures) == set(ids[-10:])
        assert set(jobs.events) == set(ids[-10:])
        with pytest.raises(KeyError):
            jobs.get(ids[0])
        folder = tmp_path / "state/job-records"
        assert {p.stem for p in folder.glob("*.json")} == set(ids[-10:])
    finally:
        jobs.close()
    recovered = JobManager(root=tmp_path)
    try:
        assert {r["job_id"] for r in recovered.list()} == set(ids[-10:])
        assert {r["state"] for r in recovered.list()} == {"completed", "failed", "cancelled"}
    finally:
        recovered.close()


def test_active_jobs_are_never_hidden_or_evicted_by_history_limit(tmp_path):
    jobs = JobManager(workers=2, root=tmp_path)
    release, entered = Event(), Event()

    def blocking(ctx):
        entered.set()
        assert release.wait(5)
        ctx.checkpoint()

    first = jobs.submit("blocking", blocking)["job_id"]
    first_future = jobs.futures[first]
    try:
        assert entered.wait(3)
        for _ in range(12):
            recent = jobs.submit("fast", lambda ctx: None)["job_id"]
            jobs.futures[recent].result(timeout=3)
        assert len(jobs.list()) == 11
        assert jobs.get(first)["state"] == "running"
        # Queued jobs beyond the visible history limit remain cancellable too.
        second = jobs.submit("blocking", blocking)["job_id"]
        second_future = jobs.futures[second]
        queued = [jobs.submit("queued", lambda ctx: None)["job_id"] for _ in range(11)]
        assert all(jobs.get(key)["state"] == "queued" for key in queued)
        assert len(jobs.list()) == 23
        jobs.cancel(first)
        for key in queued:
            jobs.cancel(key)
        release.set()
        first_future.result(timeout=3)
        second_future.result(timeout=3)
    finally:
        release.set()
        jobs.close()
    assert len(jobs.list()) == 10
    assert len(list((tmp_path / "state/job-records").glob("*.json"))) == 10


def test_terminal_state_is_saved_before_other_jobs_can_prune_it(tmp_path):
    jobs = JobManager(root=tmp_path)
    lock = jobs.lock
    states_on_disk = []

    class ObservedLock:
        def __enter__(self):
            lock.acquire()

        def __exit__(self, *_):
            try:
                for record in jobs.records.values():
                    if record["state"] == "completed":
                        path = jobs.directory / (record["job_id"] + ".json")
                        states_on_disk.append(json.loads(path.read_text("utf-8"))["state"])
            finally:
                lock.release()

    jobs.lock = ObservedLock()
    try:
        job_id = jobs.submit("sample", lambda ctx: None)["job_id"]
        jobs.futures[job_id].result(timeout=3)
    finally:
        jobs.close()
    assert set(states_on_disk) == {"completed"}


def test_old_persisted_history_is_pruned_at_startup(tmp_path):
    folder = tmp_path / "state/job-records"
    folder.mkdir(parents=True)
    for index in range(21):
        path = folder / f"job-{index}.json"
        path.write_text(
            json.dumps(
                {
                    "job_id": f"job-{index}",
                    "committed": False,
                    "state": "running" if index == 20 else "completed",
                }
            )
        )
        os.utime(path, (1000 + index, 1000 + index))
    jobs = JobManager(root=tmp_path)
    try:
        assert [r["job_id"] for r in jobs.list()] == [f"job-{i}" for i in range(20, 10, -1)]
        assert jobs.get("job-20")["error"] == "ServerRestarted"
        assert len(list(folder.glob("*.json"))) == 10
    finally:
        jobs.close()


def test_invalid_history_is_logged_and_kept_while_backend_starts(tmp_path):
    folder = tmp_path / "state/job-records"
    folder.mkdir(parents=True)
    files = {
        "truncated.json": '{"job_id":',
        "bad-shape.json": "[]",
        "bad-offline.json": '{"job_id":"bad-offline","kind":"offline","state":"completed"}',
        "bad-number.json": '{"job_id":"bad-number","state":"completed","progress":NaN}',
        "valid.json": '{"job_id":"valid","kind":"sample","state":"completed"}',
    }
    for name, body in files.items():
        (folder / name).write_text(body, encoding="utf-8")
    with diagnostic_log(tmp_path) as log_path:
        with TestClient(create_app(root=tmp_path), base_url="http://127.0.0.1") as client:
            assert client.get("/api/v1/health").status_code == 200
            assert [item["job_id"] for item in client.get("/api/v1/jobs").json()["jobs"]] == [
                "valid"
            ]
    skipped = [json.loads(line) for line in log_path.read_text("utf-8").splitlines()]
    bad_files = {name: body for name, body in files.items() if name != "valid.json"}
    assert {
        row["file"] for row in skipped if row["event"] == "job_history_skipped"
    } == bad_files.keys()
    assert all((folder / name).read_text("utf-8") == body for name, body in bad_files.items())

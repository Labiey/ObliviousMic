import json
import os
from datetime import datetime
from threading import Event

import pytest

from obliviousmic.jobs import JobManager


@pytest.mark.parametrize("outcome", ["completed", "failed", "cancelled"])
def test_lifecycle_timestamps_are_utc_persisted_and_survive_restart(tmp_path, outcome):
    jobs = JobManager(root=tmp_path)
    entered, release = Event(), Event()

    def operation(ctx):
        assert ctx.record["phase"] == "running"
        ctx.progress(0.5, "working")
        entered.set()
        assert release.wait(3)
        if outcome == "failed":
            raise ValueError("fixture")
        if outcome == "cancelled":
            ctx.event.set()
            ctx.checkpoint()

    record = jobs.submit("fixture", operation)
    try:
        assert record["created_at"] and record["started_at"] is None
        assert entered.wait(3)
        running = jobs.get(record["job_id"])
        assert running["started_at"] and running["finished_at"] is None
        release.set()
        jobs.futures[record["job_id"]].result(timeout=3)
        finished = jobs.get(record["job_id"])
        assert finished["state"] == outcome
        dates = [
            datetime.fromisoformat(finished[key])
            for key in ["created_at", "started_at", "finished_at", "updated_at"]
        ]
        assert all(d.utcoffset().total_seconds() == 0 for d in dates)
        assert dates == sorted(dates)
    finally:
        release.set()
        jobs.close()
    restored = JobManager(root=tmp_path)
    try:
        assert restored.get(record["job_id"]) == finished
    finally:
        restored.close()


def test_legacy_file_time_is_labeled_not_fabricated_submission_and_rejection_is_failed(tmp_path):
    folder = tmp_path / "state/job-records"
    folder.mkdir(parents=True)
    path = folder / "legacy.json"
    path.write_text(
        json.dumps(
            {
                "job_id": "legacy",
                "kind": "graph_transaction",
                "state": "completed",
                "phase": "completed",
                "committed": False,
                "result": {"state": "REJECTED", "error": "ValueError"},
            }
        )
    )
    os.utime(path, (1000, 1000))
    jobs = JobManager(root=tmp_path)
    try:
        record = jobs.get("legacy")
        assert "created_at" not in record
        assert datetime.fromisoformat(record["recorded_at"]).timestamp() == 1000
        assert record["state"] == "failed"
        assert record["error_code"] == "graph_apply_failed"
    finally:
        jobs.close()
    restored = JobManager(root=tmp_path)
    try:
        assert restored.get("legacy") == record
    finally:
        restored.close()

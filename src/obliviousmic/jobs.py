"""Bounded asynchronous control-plane actions with explicit progress/cancel/commit."""

import copy
import json
import uuid
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Event, RLock

from .diagnostics import record as diagnostic
from .sdk.errors import PublicModuleError, public_error_code
from .storage import atomic_json, contained, utc_now


class Cancelled(RuntimeError):
    pass


class JobFailed(PublicModuleError):
    def __init__(self, code, result):
        super().__init__(code)
        self.result = copy.deepcopy(result)


def offline_job_files(root, job):
    """Resolve the artifacts of a completed offline job from its history record."""
    if job["state"] != "completed":
        return {}
    result = job.get("result")
    if job["kind"] == "offline_endpoints":
        folder = contained(root, "state", "jobs", result["bundle_id"])
        outputs = result["outputs"]
        if not isinstance(outputs, list):
            raise ValueError("invalid offline outputs")
        entries = [(item["output_id"], item["container"]) for item in outputs]
        entries.append((result["report_id"], "json"))
        return {
            file_id: contained(folder, file_id + "." + suffix)
            for file_id, suffix in entries
            if suffix in {"wav", "flac", "jsonl", "json"}
        }
    if job["kind"] == "offline":
        name = "processed." + result["container"]
        folder = contained(root, "state", "jobs", result["output_id"])
        if not isinstance(result["report_id"], str):
            raise ValueError("invalid offline report ID")
        return {
            result["output_id"]: contained(folder, name),
            result["report_id"]: contained(folder, name + ".processing.json"),
        }
    return {}


def _invalid_json_number(_):
    raise ValueError("invalid number in job record")


class JobContext:
    def __init__(self, record, lock, event, commit_lock):
        self.record, self.lock, self.event = record, lock, event
        self.commit_lock = commit_lock
        self._commit_depth = 0

    def progress(self, value, phase):
        self.checkpoint()
        with self.lock:
            self.record.update(
                progress=min(1, max(0, float(value))), phase=phase, updated_at=utc_now()
            )

    def checkpoint(self):
        if self.event.is_set():
            raise Cancelled()

    def commit(self, operation):
        # Serialize publication, not job submissions, progress, reads or downloads.
        with self.commit_lock:
            return self._commit(operation)

    def _commit(self, operation):
        with self.lock:
            self.checkpoint()
            self._commit_depth += 1
            self.record["committing"] = True
        try:
            result = operation()
            with self.lock:
                self.record["committed"] = True
            return result
        finally:
            with self.lock:
                self._commit_depth -= 1
                self.record["committing"] = self._commit_depth > 0
                self.record["updated_at"] = utc_now()


class JobManager:
    HISTORY_LIMIT = 10
    DEVICE_STARTS = {"device_start", "endpoint_device_start"}
    DEVICE_STOPS = {"device_stop", "endpoint_device_stop"}
    INSTALLATIONS = frozenset({"package_install", "module_install", "module_update_all"})

    def __init__(self, workers=2, max_active=16, root=None, installation_workers=4):
        self.pool = ThreadPoolExecutor(workers, thread_name_prefix="obmic-jobs")
        self.install_pool = ThreadPoolExecutor(
            installation_workers, thread_name_prefix="obmic-install"
        )
        self.device_pool = ThreadPoolExecutor(1, thread_name_prefix="obmic-device-job")
        self.lock = RLock()
        self.commit_lock = RLock()
        self.stop_commit_lock = RLock()
        self.install_commit_lock = RLock()
        self.records = OrderedDict()
        self.events = {}
        self.futures = {}
        self.max_active = max_active
        self.directory = contained(root, "state", "job-records") if root else None
        if self.directory and self.directory.exists():
            self._restore_history(root)
            self._prune_history()

    def _restore_history(self, root):
        loaded = []
        for path in self.directory.glob("*.json"):
            try:
                modified = path.stat().st_mtime
                record = json.loads(path.read_text("utf-8"), parse_constant=_invalid_json_number)
                if (
                    not isinstance(record, dict)
                    or record.get("job_id") != path.stem
                    or record.get("state")
                    not in {"queued", "running", "completed", "failed", "cancelled"}
                    or not isinstance(record.get("kind", "unknown"), str)
                ):
                    raise ValueError("invalid job record")
                record.setdefault("kind", "unknown")
                offline_job_files(root, record)
                self._recover_record(path, modified, record)
                loaded.append((modified, path.name, record))
            except (
                OSError,
                ValueError,
                KeyError,
                TypeError,
                AttributeError,
                RecursionError,
            ) as exc:
                diagnostic("job_history_skipped", file=path.name, error=exc)
        for _, _, record in sorted(loaded):
            self.records[record["job_id"]] = record

    @staticmethod
    def _recover_record(path, modified, record):
        changed = False
        if not record.get("created_at") and not record.get("recorded_at"):
            # The original submission time is unknown for old records.
            record["recorded_at"] = datetime.fromtimestamp(modified, UTC).isoformat()
            changed = True
        if record["kind"] == "graph_transaction" and record["state"] == "completed":
            result = record.get("result") or {}
            if result.get("state") in {
                "REJECTED",
                "ROLLED_BACK",
                "SAFE_GRAPH",
                "COMMIT_REQUESTED",
                "SWITCHING",
                "VERIFYING",
            }:
                record.update(
                    state="failed",
                    phase="failed",
                    error_code=result.get("error_code") or "graph_apply_failed",
                )
                changed = True
        if record["state"] in {"queued", "running"}:
            record.update(
                state="failed",
                phase="interrupted",
                error="ServerRestarted",
                finished_at=utc_now(),
                updated_at=utc_now(),
            )
            changed = True
        if changed:
            atomic_json(path, record)

    def _prune_history(self):
        """Keep recent finished jobs without evicting queued/running controls.

        Called under self.lock (or during construction before workers start).
        Only history metadata is removed; downloaded results remain untouched.
        """
        finished = [
            key
            for key, record in self.records.items()
            if record["state"] not in {"queued", "running"}
        ]
        for key in finished[: -self.HISTORY_LIMIT]:
            if self.directory:
                try:
                    contained(self.directory, key + ".json").unlink(missing_ok=True)
                except (OSError, ValueError) as exc:
                    diagnostic("job_history_prune_failed", file=key + ".json", error=exc)
            self.records.pop(key)
            self.events.pop(key, None)
            self.futures.pop(key, None)

    def _save(self, record):
        if self.directory:
            atomic_json(self.directory / (record["job_id"] + ".json"), record)

    def submit(self, kind, operation, *, target=None):
        with self.lock:
            stopping_device = kind in self.DEVICE_STOPS
            installing = kind in self.INSTALLATIONS
            if stopping_device:
                for record in self.records.values():
                    if record["kind"] == kind and record["state"] in {"queued", "running"}:
                        return copy.deepcopy(record)
            if target:
                for record in self.records.values():
                    if record["state"] in {"queued", "running"} and all(
                        (record.get("target") or {}).get(key) == target[key]
                        for key in ("package_type", "package_id")
                    ):
                        return copy.deepcopy(record)
            if (
                not stopping_device
                and sum(
                    r["state"] in {"queued", "running"}
                    and (r["kind"] in self.INSTALLATIONS) == installing
                    for r in self.records.values()
                )
                >= self.max_active
            ):
                raise ValueError(
                    "installation job queue is full" if installing else "control job queue is full"
                )
            job_id = uuid.uuid4().hex
            record = {
                "job_id": job_id,
                "kind": kind,
                "state": "queued",
                "phase": "queued",
                "progress": 0.0,
                "committed": False,
                "committing": False,
                "result": None,
                "error": None,
                "created_at": utc_now(),
                "started_at": None,
                "finished_at": None,
                "updated_at": utc_now(),
            }
            if target:
                record["target"] = copy.deepcopy(target)
            self.records[job_id] = record
            self._save(record)
            event = Event()
            self.events[job_id] = event
            pool, commit_lock = self.pool, self.commit_lock
            if installing:
                pool, commit_lock = self.install_pool, self.install_commit_lock
            elif stopping_device:
                pool, commit_lock = self.device_pool, self.stop_commit_lock
            elif kind in self.DEVICE_STARTS:
                pool = self.device_pool
            context = JobContext(record, self.lock, event, commit_lock)

            def run():
                outcome = {}
                try:
                    with self.lock:
                        record["state"] = "running"
                        record["phase"] = "running"
                        record["started_at"] = record["updated_at"] = utc_now()
                        self._save(record)
                    context.checkpoint()
                    result = operation(context)
                    outcome.update(
                        state="completed", progress=1.0, phase="completed", result=result
                    )
                except Cancelled:
                    outcome.update(state="cancelled", phase="cancelled")
                except Exception as exc:
                    outcome.update(state="failed", phase="failed", error=type(exc).__name__)
                    if isinstance(exc, JobFailed):
                        outcome["result"] = exc.result
                    code = public_error_code(exc)
                    if code is not None:
                        outcome["error_code"] = code
                finally:
                    with self.lock:
                        # Publish the terminal state and prune history under the same lock.
                        record.update(outcome)
                        record["finished_at"] = record["updated_at"] = utc_now()
                        try:
                            self._save(record)
                            self.records.move_to_end(job_id)
                            self._prune_history()
                        except OSError:
                            record.update(state="failed", error="JobPersistenceFailed")

            self.futures[job_id] = pool.submit(run)
            return dict(record)

    def get(self, job_id):
        with self.lock:
            return copy.deepcopy(self.records[job_id])

    def list(self):
        with self.lock:
            return [copy.deepcopy(r) for r in reversed(self.records.values())]

    def cancel(self, job_id):
        with self.lock:
            record = self.records[job_id]
            if (
                not record["committed"]
                and not record.get("committing")
                and record["state"] in {"queued", "running"}
            ):
                self.events[job_id].set()
                record["phase"] = "cancelling"
                record["updated_at"] = utc_now()
            return dict(record)

    def close(self):
        with self.lock:
            for key, event in self.events.items():
                if not self.records[key]["committed"] and not self.records[key].get("committing"):
                    event.set()
        self.pool.shutdown(wait=True, cancel_futures=False)
        self.install_pool.shutdown(wait=True, cancel_futures=False)
        self.device_pool.shutdown(wait=True, cancel_futures=False)

import json

import pytest

from obliviousmic.adapters.process import ProcessModule, python_worker_command
from obliviousmic.jobs import JobManager
from obliviousmic.sdk import PublicModuleError
from obliviousmic.sdk.errors import public_error_code


@pytest.mark.parametrize("public", [False, True])
def test_worker_failure_retains_only_explicit_public_codes_in_jobs(tmp_path, public):
    secret = "fixture-private-key-and-prompt"
    exception = (
        'PublicModuleError("tts_provider_http_401")' if public else f"ValueError({secret!r})"
    )
    (tmp_path / "failure.py").write_text(
        "from obliviousmic.sdk import PublicModuleError\n"
        "class Module:\n"
        "    def process(self, bundle):\n"
        f"        raise {exception}\n"
        "    def dispose(self): pass\n",
        encoding="utf-8",
    )
    jobs = JobManager(root=tmp_path)

    def run(_ctx):
        worker = ProcessModule(python_worker_command(tmp_path, "failure:Module"))
        try:
            try:
                worker.process(None)
            except Exception as error:
                raise RuntimeError("private graph wrapper " + secret) from error
        finally:
            worker.dispose()

    try:
        submitted = jobs.submit("offline_endpoints", run)
        jobs.futures[submitted["job_id"]].result(timeout=10)
        record = jobs.get(submitted["job_id"])
        assert record["state"] == "failed" and record["error"] == "RuntimeError"
        assert record.get("error_code") == ("tts_provider_http_401" if public else None)
        saved = next((tmp_path / "state" / "job-records").glob("*.json"))
        assert secret not in saved.read_text("utf-8")
        assert secret not in json.dumps(jobs.list())
    finally:
        jobs.close()


def test_public_error_rejects_messages_and_ignores_ordinary_or_suppressed_context():
    with pytest.raises(ValueError, match="invalid public"):
        PublicModuleError("private prompt https://example.invalid?key=fixture")
    assert public_error_code(ValueError("tts_provider_http_401")) is None
    try:
        try:
            raise PublicModuleError("tts_provider_http_401")
        except PublicModuleError:
            raise RuntimeError("hidden cause") from None
    except RuntimeError as error:
        assert public_error_code(error) is None
    invalid = PublicModuleError("tts_provider_http_401")
    invalid.code = "private content"
    assert public_error_code(invalid) is None

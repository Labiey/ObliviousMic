import pytest

from obliviousmic.sdk import PublicModuleError, RequestStatus


class ProviderError(PublicModuleError):
    pass


def test_request_failure_is_local_next_request_succeeds_and_private_exception_is_not_hidden():
    status = RequestStatus(ProviderError)

    def fail():
        raise ProviderError("tts_provider_http_429")

    assert status.call(fail) is None
    assert status.report() == {
        "request_successes": 0,
        "request_failures": 1,
        "request_error_code": "tts_provider_http_429",
    }
    assert status.call(lambda: "audio") == "audio"
    assert status.report() == {
        "request_successes": 1,
        "request_failures": 1,
        "request_error_code": None,
    }

    def bug():
        raise RuntimeError("unexpected module bug")

    with pytest.raises(RuntimeError):
        status.call(bug)
    status.reset()
    assert status.report()["request_failures"] == 0

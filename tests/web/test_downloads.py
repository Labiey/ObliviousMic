import io
import socket
import ssl
import sys
import urllib.error
import urllib.request
from unittest.mock import patch

import pytest

from obliviousmic import downloads
from obliviousmic.catalog import OfficialCatalog
from obliviousmic.jobs import JobManager
from obliviousmic.sdk.errors import PublicModuleError


def test_download_context_verifies_peers_without_global_ssl_injection():
    original = ssl.SSLContext
    context = downloads.tls_context()
    assert context.check_hostname
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert ssl.SSLContext is original
    if sys.platform == "win32":
        assert type(context).__module__.startswith("truststore")
    response = io.BytesIO(b"verified package")
    request = urllib.request.Request("https://example.com/package.zip")
    with patch.object(downloads.urllib.request, "urlopen", return_value=response) as opener:
        with downloads.open_download(request, timeout=45) as result:
            assert result.read() == b"verified package"
    opener.assert_called_once_with(request, timeout=45, context=context)
    assert response.closed


@pytest.mark.parametrize(
    ("reason", "code"),
    [
        (ssl.SSLCertVerificationError("private issuer"), "download_certificate_failed"),
        (ssl.SSLError("private TLS diagnostics"), "download_tls_failed"),
        (TimeoutError("private timeout"), "download_timeout"),
        (socket.gaierror("private hostname"), "download_dns_failed"),
        (ConnectionRefusedError("private proxy address"), "download_connection_failed"),
    ],
)
def test_download_failures_are_public_codes_with_no_unverified_retry(reason, code):
    with patch.object(
        downloads.urllib.request, "urlopen", side_effect=urllib.error.URLError(reason)
    ) as opener:
        with pytest.raises(PublicModuleError, match="^" + code + "$"):
            with downloads.open_download("https://example.com/package", timeout=45):
                pytest.fail("an untrusted response must never be exposed")
    assert opener.call_count == 1


def test_http_failure_closes_the_response_and_hides_server_body():
    body = io.BytesIO(b"private provider response")
    error = urllib.error.HTTPError("https://example.com/private", 503, "private", {}, body)
    with patch.object(downloads.urllib.request, "urlopen", side_effect=error):
        with pytest.raises(PublicModuleError, match="^download_http_error$"):
            with downloads.open_download("https://example.com/package", timeout=45):
                pytest.fail("HTTP failure")
    assert body.closed


def test_download_read_timeout_is_reported_and_closes_the_response():
    class Response(io.BytesIO):
        def read(self, *_):
            raise TimeoutError("private address")

    response = Response()
    with patch.object(downloads.urllib.request, "urlopen", return_value=response):
        with pytest.raises(PublicModuleError, match="^download_timeout$"):
            with downloads.open_download("https://example.com/package", timeout=45) as result:
                result.read()
    assert response.closed


def test_native_download_certificate_failure_keeps_bundled_catalog_available(tmp_path):
    with patch.object(
        downloads.urllib.request,
        "urlopen",
        side_effect=urllib.error.URLError(ssl.SSLCertVerificationError("private issuer")),
    ):
        catalog = OfficialCatalog(tmp_path, None, None).read()
    assert len(catalog["modules"]) == 8


def test_module_install_failure_is_saved_as_a_public_certificate_error_without_partial_install(
    tmp_path,
):
    from obliviousmic.catalog import CATALOG_URL
    from tests.web.test_catalog import environment

    host, _, item, calls = environment(tmp_path)
    fake_catalog = host.opener(urllib.request.Request(CATALOG_URL))
    host.opener = downloads.open_download
    jobs = JobManager(root=tmp_path)
    try:
        with patch.object(
            downloads.urllib.request,
            "urlopen",
            side_effect=[
                fake_catalog,
                urllib.error.URLError(ssl.SSLCertVerificationError("private issuer details")),
            ],
        ):
            job = jobs.submit(
                "module_install", lambda context: host.install(item["module_id"], context)
            )
            jobs.futures[job["job_id"]].result(timeout=5)
        result = jobs.get(job["job_id"])
        assert result["state"] == "failed"
        assert result["error_code"] == "download_certificate_failed"
        assert "private" not in str(result)
        assert not calls
        assert not list((tmp_path / "state/module-downloads").iterdir())
    finally:
        jobs.close()

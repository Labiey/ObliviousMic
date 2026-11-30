"""Verified framework downloads with native Windows certificate-chain handling."""

import socket
import ssl
import sys
import urllib.error
import urllib.request
from contextlib import contextmanager
from functools import lru_cache

from .sdk.errors import PublicModuleError


@lru_cache(maxsize=1)
def tls_context():
    if sys.platform == "win32":
        import truststore

        # Scope the native verifier to this client. Never patch global ssl or
        # retry without certificate/hostname verification after a TLS failure.
        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    return ssl.create_default_context()


def network_error_code(error):
    reason = error.reason if isinstance(error, urllib.error.URLError) else error
    if isinstance(reason, ssl.SSLCertVerificationError):
        return "download_certificate_failed"
    if isinstance(reason, ssl.SSLError):
        return "download_tls_failed"
    if isinstance(reason, TimeoutError):
        return "download_timeout"
    if isinstance(reason, socket.gaierror):
        return "download_dns_failed"
    return "download_connection_failed"


@contextmanager
def open_download(request, *, timeout):
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=tls_context()) as response:
            yield response
    except urllib.error.HTTPError as exc:
        exc.close()
        raise PublicModuleError("download_http_error") from exc
    except (urllib.error.URLError, ssl.SSLError, TimeoutError, ConnectionError) as exc:
        raise PublicModuleError(network_error_code(exc)) from exc

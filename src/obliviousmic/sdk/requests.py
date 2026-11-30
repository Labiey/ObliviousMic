"""Contain a failed remote request without hiding module or transport bugs."""

from .errors import PublicModuleError


class RequestStatus:
    """Call inside a module's request boundary, before committing output/state.

    Only the module's explicit provider error type is recoverable. Preparation,
    PCM contracts, IPC failures and unexpected exceptions still fail normally.
    A failed request emits no result; the next request can use the same worker.
    """

    def __init__(self, error_type):
        if not issubclass(error_type, PublicModuleError):
            raise TypeError("request errors must expose a public error code")
        self.error_type = error_type
        self.reset()

    def reset(self):
        self.successes = self.failures = 0
        self.error_code = None

    def call(self, operation, *args):
        try:
            result = operation(*args)
        except self.error_type as exc:
            self.failures += 1
            self.error_code = PublicModuleError(exc.code).code
            return None
        self.successes += 1
        self.error_code = None
        return result

    def report(self):
        return {
            "request_successes": self.successes,
            "request_failures": self.failures,
            "request_error_code": self.error_code,
        }

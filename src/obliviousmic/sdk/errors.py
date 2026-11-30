"""Opt-in public error identifiers; exception messages remain private."""

import re


class PublicModuleError(ValueError):
    """Modules may expose a stable code, never provider bodies or user content."""

    def __init__(self, code):
        if not isinstance(code, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,95}", code):
            raise ValueError("invalid public module error code")
        self.code = code
        super().__init__(code)


def public_error_code(error):
    """Find an explicit public error through adapter/runtime exception wrappers."""
    visited = set()
    while error is not None and id(error) not in visited and len(visited) < 32:
        visited.add(id(error))
        if isinstance(error, PublicModuleError):
            # Validate again because user code may have mutated an exception.
            try:
                return PublicModuleError(error.code).code
            except ValueError:
                return None
        error = error.__cause__ or (None if error.__suppress_context__ else error.__context__)
    return None

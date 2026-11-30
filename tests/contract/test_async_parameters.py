"""A pending cloud request must not block graph control or consume new settings."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import numpy as np
import pytest

from obliviousmic.adapters.python import PythonAdapter, State
from obliviousmic.sdk import (
    AudioFormat,
    PortBundle,
    PrepareContext,
    PublicModuleError,
    StreamContext,
)
from tests.contract.test_sdk import packet
from tests.helpers import Identity, declaration, registration


def test_updates_queue_while_process_is_blocked_and_apply_before_next_request():
    entered, release = Event(), Event()

    class Slow(Identity):
        def process(self, bundle):
            entered.set()
            assert release.wait(3)
            return super().process(bundle)

        def validate_parameters(self, settings):
            if settings["gain"] == 0:
                raise PublicModuleError("fixture_invalid_setting")

    manifest = declaration(async_process=True)
    adapter = PythonAdapter(registration(manifest, lambda: Slow(manifest)), "node")
    fmt = {"audio": AudioFormat(16000)}
    adapter.prepare(PrepareContext("node", fmt, fmt), {})
    adapter.start(StreamContext())
    try:
        with ThreadPoolExecutor(2) as pool:
            processing = pool.submit(adapter.process, PortBundle.audio(packet()))
            assert entered.wait(1)
            try:
                updating = pool.submit(
                    adapter.update_parameters, {"gain": 0.5}, expected_revision=0
                )
                updating.result(timeout=0.5)  # It must finish before releasing the cloud request.
                assert adapter.parameter_revision == 0
                assert adapter.settings["gain"] == 1
                with pytest.raises(ValueError, match="pending"):
                    adapter.update_parameters({"gain": 1}, expected_revision=0)
            finally:
                release.set()
            np.testing.assert_allclose(processing.result().ports["audio"][0].samples, 1)
        result = adapter.process(PortBundle.audio(packet())).ports["audio"][0]
        np.testing.assert_allclose(result.samples, 0.5)
        assert adapter.parameter_revision == 1
        with pytest.raises(PublicModuleError, match="fixture_invalid_setting"):
            adapter.update_parameters({"gain": 0}, expected_revision=1)
        assert adapter.state == State.RUNNING
        assert adapter.settings["gain"] == 0.5
        assert adapter._pending is None
    finally:
        release.set()
        adapter.dispose()

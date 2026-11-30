from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from types import SimpleNamespace

import pytest

from obliviousmic.external_services import ExternalServices


def test_shared_service_survives_warm_overlap_and_closes_after_last_lease():
    pool, closed = ExternalServices(), []
    one = pool.acquire(
        "private-endpoint", lambda: SimpleNamespace(close=lambda: closed.append(True))
    )
    two = pool.acquire("private-endpoint", lambda: pytest.fail("duplicate startup"))
    assert one.value is two.value and pool.report()[0]["references"] == 2
    assert "private-endpoint" not in str(pool.report())
    one.release()
    one.release()
    assert not closed
    pool.close()
    with pytest.raises(ValueError, match="closed"):
        pool.acquire("new", lambda: None)
    two.release()
    assert closed == [True] and not pool.report()


def test_concurrent_acquisitions_start_once_and_failed_factory_is_recoverable():
    pool = ExternalServices()
    barrier = Barrier(2)
    calls = []

    def create():
        calls.append(True)
        return SimpleNamespace(close=lambda: None)

    def acquire():
        barrier.wait(1)
        return pool.acquire("service", create)

    with ThreadPoolExecutor(2) as executor:
        a, b = [future.result() for future in [executor.submit(acquire), executor.submit(acquire)]]
    assert calls == [True] and a.value is b.value
    a.release()
    b.release()
    with pytest.raises(RuntimeError, match="startup failed"):
        pool.acquire("service", lambda: (_ for _ in ()).throw(RuntimeError("startup failed")))
    assert not pool.report()
    pool.acquire("service", create).release()

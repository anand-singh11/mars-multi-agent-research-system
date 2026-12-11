"""Tests for bounded retries on transient provider failures."""

from unittest.mock import Mock

import pytest

from mars.retries import is_transient_error, retry_call


class ServiceError(Exception):
    def __init__(self, status_code: int):
        self.status_code = status_code
        super().__init__(f"HTTP {status_code}")


def test_retry_call_retries_transient_status_then_succeeds():
    operation = Mock(side_effect=[ServiceError(503), "ok"])
    sleeps = []
    retries = []

    result = retry_call(
        operation,
        sleep=sleeps.append,
        on_retry=lambda error, attempt, delay: retries.append(attempt),
    )

    assert result == "ok"
    assert operation.call_count == 2
    assert sleeps == [0.25]
    assert retries == [1]


def test_retry_call_does_not_retry_permanent_status():
    operation = Mock(side_effect=ServiceError(401))

    with pytest.raises(ServiceError):
        retry_call(operation, sleep=Mock())

    assert operation.call_count == 1


def test_retry_call_stops_after_max_attempts():
    operation = Mock(side_effect=ServiceError(429))
    sleeps = []

    with pytest.raises(ServiceError):
        retry_call(operation, max_attempts=3, sleep=sleeps.append)

    assert operation.call_count == 3
    assert sleeps == [0.25, 0.5]


def test_is_transient_error_checks_wrapped_cause():
    root = ServiceError(503)
    wrapped = RuntimeError("outer failure")
    wrapped.__cause__ = root

    assert is_transient_error(wrapped)

"""Bounded retries for transient errors from external services."""

import time
from collections.abc import Callable
from typing import TypeVar

T = TypeVar("T")

_RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504}
_RETRYABLE_EXCEPTION_NAMES = {
    "APIConnectionError",
    "APITimeoutError",
    "ConnectError",
    "ConnectTimeout",
    "NetworkError",
    "ReadTimeout",
    "RemoteProtocolError",
    "Timeout",
    "TimeoutException",
}


def is_transient_error(error: Exception) -> bool:
    """Return whether an exception represents a likely transient service failure."""
    seen: set[int] = set()
    current: BaseException | None = error

    while current is not None and id(current) not in seen:
        seen.add(id(current))
        status_code = getattr(current, "status_code", None)
        response = getattr(current, "response", None)
        status_code = status_code or getattr(response, "status_code", None)
        if status_code in _RETRYABLE_STATUS_CODES:
            return True
        if isinstance(current, (ConnectionError, TimeoutError, OSError)):
            return True
        if current.__class__.__name__ in _RETRYABLE_EXCEPTION_NAMES:
            return True
        current = current.__cause__ or current.__context__

    return False


def retry_call(
    operation: Callable[[], T],
    *,
    max_attempts: int = 3,
    base_delay: float = 0.25,
    sleep: Callable[[float], None] = time.sleep,
    on_retry: Callable[[Exception, int, float], None] | None = None,
) -> T:
    """Retry transient failures with bounded exponential backoff."""
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")
    if base_delay < 0:
        raise ValueError("base_delay cannot be negative")

    for attempt in range(1, max_attempts + 1):
        try:
            return operation()
        except Exception as error:
            if attempt == max_attempts or not is_transient_error(error):
                raise

            delay = base_delay * (2 ** (attempt - 1))
            if on_retry:
                on_retry(error, attempt, delay)
            sleep(delay)

    raise RuntimeError("Retry operation ended without a result")

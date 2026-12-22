"""Schedule webhook delivery retries under the standard policy (ADR-0021, ADR-0094)."""

from datetime import timedelta

WAITS = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=30))
JITTER = 0.1


def retry_wait(attempts: int, unit: float) -> timedelta | None:
    """Return the wait before the next attempt, or None when none remains.

    Args:
        attempts: Attempts already made, including the one that failed.
        unit: A number in [0, 1). It places the wait within the jitter band,
            which is 10 per cent either side of the schedule.

    Returns:
        The wait, or None once the schedule has no wait left.
    """
    if attempts > len(WAITS):
        return None
    return WAITS[attempts - 1] * (1 + JITTER * (2 * unit - 1))


def is_retryable(error_class: str) -> bool:
    """Return whether another attempt may succeed where this one failed.

    Transport faults, failed DNS lookups, timeouts, rate limits and server
    errors are transient. Refused targets, unreadable secrets and other client
    errors are not, and redirects are never followed, so a 3xx stops at once.
    """
    if error_class in ("transport", "dns"):
        return True
    if not error_class.startswith("http_"):
        return False
    status = int(error_class.removeprefix("http_"))
    return status in (408, 429) or 500 <= status <= 599

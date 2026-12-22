"""Schedule webhook retries under the standard policy (ADR-0021, ADR-0094)."""

from datetime import timedelta

import pytest

from prozesswerk.notifications.retries import is_retryable, retry_wait


@pytest.mark.parametrize(
    ("attempts", "minutes"),
    [(1, 1), (2, 5), (3, 30)],
)
def test_waits_follow_the_standard_schedule_without_jitter(
    attempts: int, minutes: int
) -> None:
    assert retry_wait(attempts, 0.5) == timedelta(minutes=minutes)


@pytest.mark.parametrize("attempts", [4, 5])
def test_no_wait_is_returned_once_the_attempts_are_spent(attempts: int) -> None:
    assert retry_wait(attempts, 0.5) is None


@pytest.mark.parametrize("attempts", [1, 2, 3])
def test_jitter_stays_within_ten_per_cent(attempts: int) -> None:
    base = retry_wait(attempts, 0.5)
    assert base is not None
    low = retry_wait(attempts, 0.0)
    high = retry_wait(attempts, 0.999_999)
    assert low is not None and high is not None
    assert low == base * 0.9
    assert base * 0.9 <= low <= base * 1.1
    assert base * 0.9 <= high <= base * 1.1
    assert low < base < high


@pytest.mark.parametrize(
    ("error_class", "retryable"),
    [
        ("transport", True),
        ("dns", True),
        ("http_408", True),
        ("http_429", True),
        ("http_500", True),
        ("http_503", True),
        ("http_599", True),
        ("http_400", False),
        ("http_404", False),
        ("http_302", False),
        ("unsafe_target", False),
        ("secret", False),
    ],
)
def test_only_transient_errors_are_retried(error_class: str, retryable: bool) -> None:
    assert is_retryable(error_class) is retryable

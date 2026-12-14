"""Check actual pytest markers, including inherited and parametrised markers."""

import re
from collections.abc import Iterable
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def story_errors(document: str, marked: Iterable[str]) -> list[str]:
    """List missing tests and references to unknown stories."""
    stories = dict(
        re.findall(r"^\*\*(US-[A-Z]+-\d+)\.([^\n]*)", document, re.MULTILINE)
    )
    active = {key for key, title in stories.items() if "Withdrawn" not in title}
    covered = set(marked)
    return [f"Missing test: {key}" for key in sorted(active - covered)] + [
        f"Unknown story: {key}" for key in sorted(covered - stories.keys())
    ]


if __name__ == "__main__":
    raise SystemExit(
        pytest.main(["--collect-only", "--no-cov", "-qq", str(ROOT / "tests")])
    )

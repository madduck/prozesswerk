"""Interfaces for the golden-run harness."""

from collections.abc import Iterable, Mapping
from pathlib import Path


def load_example(name: str) -> Path:
    """Locate a named process bundle for a golden run."""
    raise NotImplementedError


def run_script(
    bundle: Path, actions: Iterable[Mapping[str, object]]
) -> list[dict[str, object]]:
    """Run timed actions and return the event trace."""
    raise NotImplementedError

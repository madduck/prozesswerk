"""Check actual pytest markers, including inherited and parametrised markers."""

import argparse
import re
import subprocess
from collections.abc import Iterable
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def story_errors(
    document: str,
    marked: Iterable[str],
    pending: Iterable[str] = (),
    *,
    release: bool = False,
) -> list[str]:
    """List missing tests and references to unknown stories."""
    stories = dict(
        re.findall(r"^\*\*(US-[A-Z]+-\d+)\.([^\n]*)", document, re.MULTILINE)
    )
    active = {key for key, title in stories.items() if "Withdrawn" not in title}
    covered = set(marked)
    missing = active - covered
    baseline = set(pending)
    return (
        [
            f"Missing test: {key}"
            for key in sorted(missing if release else missing - baseline)
        ]
        + [f"Unknown story: {key}" for key in sorted(covered - stories.keys())]
        + [f"Remove from baseline: {key}" for key in sorted(baseline - missing)]
    )


def main() -> None:
    """Check the markers of the whole suite, and the list of pending stories."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--release", action="store_true")
    args = parser.parse_args()
    diff = subprocess.check_output(
        [
            "git",
            "diff",
            "--diff-filter=M",
            "--unified=0",
            "HEAD",
            "--",
            "tests/pending-stories.txt",
        ],
        cwd=ROOT,
        text=True,
    )
    if re.search(r"^\+[^+]", diff, re.MULTILINE):
        raise SystemExit("Remove new entries from tests/pending-stories.txt.")
    options = ["--collect-only", "--no-cov", "-qq", str(ROOT / "tests")]
    if args.release:
        options.append("--release-stories")
    raise SystemExit(pytest.main(options))


if __name__ == "__main__":
    main()

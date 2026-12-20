"""Content-addressed local file store for attachments (ADR-0081)."""

import hashlib
import os
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO
from uuid import uuid4

CHUNK = 64 * 1024


class TooLarge(Exception):
    """The stream is longer than the store's limit."""


class IntegrityError(Exception):
    """A stored file no longer matches its digest."""


@dataclass(frozen=True)
class Stored:
    """The digest and size of one stored file."""

    digest: str
    size: int


class LocalStore:
    """Name each file by its SHA-256 digest; the engine hashes every byte itself."""

    def __init__(self, root: Path, max_bytes: int) -> None:
        self._root = root
        self._max_bytes = max_bytes
        (root / "tmp").mkdir(parents=True, exist_ok=True)

    def _path(self, digest: str) -> Path:
        return self._root / digest[:2] / digest

    def put(self, source: BinaryIO) -> Stored:
        """Write the stream to a temporary file, then move it to its digest name."""
        hasher = hashlib.sha256()
        size = 0
        temporary = self._root / "tmp" / uuid4().hex
        try:
            with temporary.open("xb") as out:
                while chunk := source.read(CHUNK):
                    size += len(chunk)
                    if size > self._max_bytes:
                        raise TooLarge
                    hasher.update(chunk)
                    out.write(chunk)
            target = self._path(hasher.hexdigest())
            target.parent.mkdir(exist_ok=True)
            os.replace(temporary, target)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
        return Stored(hasher.hexdigest(), size)

    def read(self, digest: str) -> Iterator[bytes]:
        """Yield the file in chunks and check its digest once the last one is sent."""
        hasher = hashlib.sha256()
        with self._path(digest).open("rb") as stored:
            for chunk in iter(lambda: stored.read(CHUNK), b""):
                hasher.update(chunk)
                yield chunk
        if hasher.hexdigest() != digest:
            raise IntegrityError

    def delete(self, digest: str) -> None:
        """Remove the file; a missing file is not an error."""
        self._path(digest).unlink(missing_ok=True)

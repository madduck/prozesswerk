"""Inspect an untrusted ZIP without extracting paths to the filesystem."""

import zlib
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
from stat import S_IFDIR, S_IFMT, S_IFREG
from types import MappingProxyType
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile, ZipInfo

from ..config.bundle import BundleConfig

BPMN_MEDIA_TYPES = frozenset({"application/bpmn+xml", "application/xml", "text/xml"})


class BundleError(ValueError):
    """A validation code and the offending archive member, if known."""

    def __init__(self, code: str, path: str | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.path = path


@dataclass(frozen=True)
class Bundle:
    """Immutable archive contents. BPMN and template validation follow separately."""

    files: Mapping[str, bytes]
    digest: str


def _check_entry(entry: ZipInfo) -> None:
    path = entry.orig_filename
    parts = path.removesuffix("/").split("/")
    if (
        path != entry.filename
        or "\\" in path
        or any(part in ("", ".", "..") for part in parts)
        or (
            path != "process.bpmn"
            and (parts[0] not in ("templates", "assets") or "/" not in path)
        )
    ):
        raise BundleError("invalid_path", path)
    expected = S_IFDIR if entry.is_dir() else S_IFREG
    if (
        S_IFMT(entry.external_attr >> 16) not in (0, expected)
        or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
        or entry.flag_bits & 1
        or (entry.is_dir() and entry.file_size)
    ):
        raise BundleError("invalid_entry", path)


def archive_for_upload(media_type: str, body: bytes) -> bytes:
    """Return the ZIP to check for an uploaded body.

    A plain BPMN body becomes a ZIP holding only `process.bpmn`.

    Raises:
        ValueError: The media type is not accepted for uploads.
    """
    if media_type == "application/zip":
        return body
    if media_type not in BPMN_MEDIA_TYPES:
        raise ValueError(media_type)
    archive = BytesIO()
    with ZipFile(archive, "w", ZIP_DEFLATED) as zipped:
        zipped.writestr("process.bpmn", body)
    return archive.getvalue()


def add_files(archive: bytes, files: Mapping[str, bytes]) -> bytes:
    """Return the ZIP with more files in it."""
    data = BytesIO(archive)
    with ZipFile(data, "a", ZIP_DEFLATED) as zipped:
        for path, content in files.items():
            zipped.writestr(path, content)
    return data.getvalue()


def read_bundle(data: bytes, limits: BundleConfig) -> Bundle:
    """Check the layout and bounds, then hash sorted, length-prefixed files.

    Raises:
        BundleError: The archive is malformed, unsafe, incomplete or too large.
    """
    remaining = limits.max_bundle_bytes
    if len(data) > remaining:
        raise BundleError("bundle_too_large")
    files: dict[str, bytes] = {}
    seen: set[str] = set()
    try:
        with ZipFile(BytesIO(data)) as archive:
            for entry in archive.infolist():
                _check_entry(entry)
                path = entry.filename
                if path in seen:
                    raise BundleError("duplicate_path", path)
                seen.add(path)
                if entry.is_dir():
                    continue
                if entry.file_size > remaining:
                    raise BundleError("bundle_too_large", path)
                if (
                    path.startswith("assets/")
                    and entry.file_size > limits.max_asset_bytes
                ) or (
                    path.startswith("templates/")
                    and entry.file_size > limits.max_template_bytes
                ):
                    raise BundleError("file_too_large", path)
                with archive.open(entry) as stream:
                    content = stream.read(entry.file_size + 1)
                if len(content) != entry.file_size:
                    raise BundleError("invalid_entry", path)
                files[path] = content
                remaining -= len(content)
    except (
        BadZipFile,
        NotImplementedError,
        UnicodeError,
        EOFError,
        zlib.error,
    ) as error:
        raise BundleError("invalid_archive") from error
    if "process.bpmn" not in files:
        raise BundleError("missing_process")
    digest = sha256()
    for path in sorted(files):
        for part in (path.encode(), files[path]):
            digest.update(len(part).to_bytes(8, "big"))
            digest.update(part)
    return Bundle(MappingProxyType(files), digest.hexdigest())

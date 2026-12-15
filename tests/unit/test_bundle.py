"""Bound untrusted archives and hash file contents, not ZIP metadata."""

from io import BytesIO
from stat import S_IFLNK
from zipfile import ZIP_BZIP2, ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo

import pytest

from prozesswerk.config.bundle import BundleConfig
from prozesswerk.processes.bundle import BundleError, read_bundle

CONFIG = BundleConfig()
BPMN = b"<definitions/>"


def _zip(*files: tuple[str | ZipInfo, bytes], compression: int = ZIP_STORED) -> bytes:
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=compression) as archive:
        for path, content in files:
            archive.writestr(path, content)
    return buffer.getvalue()


def test_hash_depends_on_logical_files_only() -> None:
    files = [
        ("process.bpmn", BPMN),
        ("templates/mail.txt", b"Hello"),
        ("assets/logo.svg", b"<svg/>"),
    ]
    first = read_bundle(_zip(*files), CONFIG)
    second = read_bundle(
        _zip(
            ("templates/", b""),
            ("assets/", b""),
            *reversed(files),
            compression=ZIP_DEFLATED,
        ),
        CONFIG,
    )
    assert first == second
    assert first.files["process.bpmn"] == BPMN
    assert first.files["templates/mail.txt"] == b"Hello"
    assert len(first.digest) == 64
    for path, body in [
        ("assets/logo.svg", b"different"),
        ("assets/icon.svg", b"<svg/>"),
    ]:
        assert (
            read_bundle(_zip(*files[:2], (path, body)), CONFIG).digest != first.digest
        )
    assert read_bundle(_zip(files[0]), CONFIG).digest != first.digest
    assert (
        read_bundle(_zip(files[0]), CONFIG).digest
        == "7c75a6b00fa3a9bf4f5d3f16628896c50112b52013e4f0377824404e992f06f9"
    )
    with pytest.raises(TypeError):
        first.files["process.bpmn"] = b"changed"


@pytest.mark.parametrize(
    "bad",
    [
        "/process.bpmn",
        "../process.bpmn",
        "templates/../x",
        "assets/./x",
        "assets//x",
        "assets\\x",
        "something.txt",
        "unknown/",
        "process.bpmn/",
        "assets",
        "templates/folder//",
    ],
)
def test_reject_paths(bad: str) -> None:
    with pytest.raises(BundleError, match="invalid_path") as exc:
        read_bundle(_zip(("process.bpmn", BPMN), (bad, b"")), CONFIG)
    assert exc.value.path == bad


def test_reject_duplicate_and_special_files() -> None:
    with pytest.warns(UserWarning, match="Duplicate"):
        archive = _zip(("process.bpmn", BPMN), ("process.bpmn", b"different"))
    with pytest.raises(BundleError, match="duplicate_path"):
        read_bundle(archive, CONFIG)
    link = ZipInfo("assets/link")
    link.external_attr = (S_IFLNK | 0o777) << 16
    with pytest.raises(BundleError, match="invalid_entry"):
        read_bundle(_zip(("process.bpmn", BPMN), (link, b"../process.bpmn")), CONFIG)
    with pytest.raises(BundleError, match="invalid_entry"):
        read_bundle(_zip(("process.bpmn", BPMN), compression=ZIP_BZIP2), CONFIG)
    with pytest.raises(BundleError, match="invalid_entry"):
        read_bundle(_zip(("assets/", b"data"), ("process.bpmn", BPMN)), CONFIG)
    with pytest.raises(BundleError, match="invalid_path"):
        read_bundle(
            _zip(("process.bpmn", BPMN), ("assets/x.txt", b"abc")).replace(
                b"x.txt", b"x\x00txt"
            ),
            CONFIG,
        )


def test_inconsistent_uncompressed_length() -> None:
    data = bytearray(_zip(("process.bpmn", BPMN)))
    start = data.index(b"PK\x01\x02") + 24
    data[start : start + 4] = (len(BPMN) + 1).to_bytes(4, "little")
    with pytest.raises(BundleError, match="invalid_entry"):
        read_bundle(bytes(data), CONFIG)


def test_zip_errors() -> None:
    with pytest.raises(BundleError, match="missing_process"):
        read_bundle(_zip(("assets/hello", b"")), CONFIG)
    with pytest.raises(BundleError, match="invalid_archive"):
        read_bundle(b"garbage", CONFIG)
    with pytest.raises(BundleError, match="invalid_archive"):
        read_bundle(
            _zip(("process.bpmn", BPMN)).replace(BPMN, b"x" * len(BPMN)), CONFIG
        )


def test_limits_before_and_after_decompression() -> None:
    stored = _zip(("process.bpmn", BPMN))
    assert (
        read_bundle(stored, BundleConfig(max_bundle_bytes=len(stored))).files[
            "process.bpmn"
        ]
        == BPMN
    )
    with pytest.raises(BundleError, match="bundle_too_large"):
        read_bundle(stored, BundleConfig(max_bundle_bytes=len(stored) - 1))
    compressed = _zip(
        ("process.bpmn", b"x" * 300),
        ("assets/icon", b"x" * 300),
        compression=ZIP_DEFLATED,
    )
    assert len(compressed) < 500
    with pytest.raises(BundleError, match="bundle_too_large"):
        read_bundle(compressed, BundleConfig(max_bundle_bytes=500))
    for path in ("assets/icon", "templates/mail"):
        with pytest.raises(BundleError, match="file_too_large") as exc:
            read_bundle(
                _zip(("process.bpmn", BPMN), (path, b"12345")),
                BundleConfig(max_template_bytes=4, max_asset_bytes=4),
            )
        assert exc.value.path == path

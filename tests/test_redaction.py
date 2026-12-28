"""Synthetic VERS records only; never log native license fields."""

from pathlib import Path

import pytest

from zemax_mcp.errors import BackendError
from zemax_mcp.zos.subsystems.redaction import _redact, _rewrite, redact


@pytest.mark.parametrize("codec", ["ascii", "utf-8-sig", "utf-16", "utf-16le", "utf-16be"])
def test_header_only(codec: str) -> None:
    data = "VERS 250115 1 123 L456\r\nNAME 123 L456\n".encode(codec)
    expected = "VERS 250115 1 000 L000\r\nNAME 123 L456\n".encode(codec)
    assert _redact(data) == _redact(expected) == expected


def test_reject(tmp_path: Path) -> None:
    src = tmp_path / "a.zar"
    dst = tmp_path / "b.zar"
    src.write_bytes(b"malformed")
    with pytest.raises(BackendError, match="trusted"):
        redact(None, object(), str(src), str(dst), False)
    with pytest.raises(BackendError):
        _rewrite(src.read_bytes())
    assert not dst.exists()
    src = src.with_suffix(".zmx")
    dst = dst.with_suffix(".zmx")
    src.write_bytes(b"VERS 250115 1 123 unknown\n")
    with pytest.raises(BackendError, match="VERS"):
        redact(None, None, str(src), str(dst), False)
    assert not dst.exists()
    src.write_bytes(b"VERS 250115 1 123\n")
    dst.write_bytes(b"keep")
    for target in [src, dst]:
        with pytest.raises(BackendError, match="exists"):
            redact(None, None, str(src), str(target), False)
    assert dst.read_bytes() == b"keep"

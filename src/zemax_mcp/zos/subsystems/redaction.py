"""Redact first-line VERS fields; adapted from zemax_automation.redaction."""

from __future__ import annotations

import hashlib
import os
import re
import struct
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from ...errors import BackendError
from .exchange import _destination, _stage
from .zar import _safe_name

_OP = "redact_license"
_LENS_LIMIT = 32 << 20
_ARCHIVE_LIMIT = 128 << 20
_HEADER = 648
_VERS = re.compile(
    r"VERS[ \t]+[0-9]{5,6}[ \t]+[0-9]{1,4}[ \t]+([0-9]{1,16})(?:[ \t]+L?([0-9]{1,16}))?[ \t]*"
)


def _redact(data: bytes) -> bytes:
    encoding, offset = "ascii", 0
    for bom, codec in (
        (b"\xff\xfe", "utf-16le"),
        (b"\xfe\xff", "utf-16be"),
        (b"\xef\xbb\xbf", "ascii"),
    ):
        if data.startswith(bom):
            encoding, offset = codec, len(bom)
            break
    else:
        for codec in ("utf-16le", "utf-16be"):
            if data.startswith("VERS".encode(codec)):
                encoding = codec
    width = 1 if encoding == "ascii" else 2
    if len(data) % width:
        raise BackendError(_OP, "Truncated lens encoding")
    # Decode only the header. The prescription can include legacy code-page text.
    prefix = data[offset : offset + 512].decode(encoding, errors="replace")
    line = re.split("[\r\n]", prefix, maxsplit=1)[0]
    match = _VERS.fullmatch(line)
    if not match or len(line) == len(prefix):
        raise BackendError(_OP, "Unsupported or incomplete first-line VERS record")
    masked = list(line)
    for index in (1, 2):
        start, end = match.span(index)
        if start >= 0:
            masked[start:end] = "0" * (end - start)
    end = offset + len(line) * width
    return data[:offset] + "".join(masked).encode(encoding) + data[end:]


def _expand(payload: bytes, expected: int) -> bytes:
    """Observed OpticStudio MSB-first LZW, 9-16 bit codes, no clear code."""
    table = [bytes([i]) for i in range(256)]
    result = bytearray()
    previous = b""
    bits = buffer = 0
    width = 9
    for byte in payload:
        buffer = (buffer << 8) | byte
        bits += 8
        if bits < width:
            continue
        bits -= width
        code = buffer >> bits
        buffer &= (1 << bits) - 1
        if code < len(table):
            entry = table[code]
        elif code == len(table) and previous:
            entry = previous + previous[:1]
        else:
            raise BackendError(_OP, "Invalid LZW code")
        if len(result) + len(entry) > expected:
            raise BackendError(_OP, "LZW payload exceeds declared size")
        result.extend(entry)
        if previous and len(table) < 65536:
            table.append(previous + entry[:1])
            if len(table) == 1 << width and width < 16:
                width += 1
        previous = entry
    if len(result) != expected or bits >= 8 or buffer:
        raise BackendError(_OP, "Unsupported LZW termination or decoded length")
    return bytes(result)


def _archive(data: bytes) -> tuple[str, bytes, int]:
    """Validate the whole member chain before invoking a native restore."""
    offset = total = 0
    names: set[str] = set()
    lens = None
    while offset < len(data):
        header = data[offset : offset + _HEADER]
        if len(header) != _HEADER or len(names) >= 512:
            raise BackendError(_OP, "Invalid or oversized ZAR inventory")
        version, kind, compressed, stored, size = struct.unpack_from("<IIQQQ", header)
        end = offset + _HEADER + stored
        total += size
        if (
            version not in (1004, 1005)
            or compressed not in (0, 1)
            or not stored
            or not size
            or end > len(data)
            or total > 512 << 20
            or (not compressed and stored != size)
        ):
            raise BackendError(_OP, "Unsupported ZAR layout or member size")
        name, sep, tail = header[48:].decode("utf-16le", errors="replace").partition("\0")
        if (
            not sep
            or tail.strip("\0")
            or "�" in name
            or not _safe_name(name)
            or bool(compressed) != name.lower().endswith(".lzw")
        ):
            raise BackendError(_OP, "Unsupported ZAR member name")
        name = name[:-4] if compressed else name
        if not _safe_name(name) or name.casefold() in names:
            raise BackendError(_OP, "Ambiguous ZAR member")
        names.add(name.casefold())
        if kind == 0 or name.lower().endswith((".zmx", ".zos")):
            if (
                lens is not None
                or offset
                or kind != 0
                or size > _LENS_LIMIT
                or not name.lower().endswith(".zmx" if version == 1004 else ".zos")
            ):
                raise BackendError(_OP, "Expected one supported primary text lens")
            payload = data[offset + _HEADER : end]
            lens = (name, _expand(payload, size) if compressed else payload, end)
        offset = end
    if lens is None:
        raise BackendError(_OP, "Missing ZAR lens")
    return lens


def _rewrite(data: bytes) -> bytes:
    name, raw, end = _archive(data)
    clean = _redact(raw)
    # Native restore can resave the lens under the local license. Never use that
    # rewritten file as the source; keep every original companion record intact.
    header = bytearray(data[:_HEADER])
    struct.pack_into("<QQ", header, 8, 0, len(clean))
    header[48:] = name.encode("utf-16le").ljust(600, b"\0")
    return bytes(header) + clean + data[end:]


def _read(path: Path, limit: int) -> bytes:
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise BackendError(_OP, "File exceeds redaction size limit")
    return data


def _restored(backend: Any, archive: Path, folder: Path) -> tuple[bytes, dict[Path, bytes]]:
    result = backend.restore_zar(file_path=str(archive), output_folder=str(folder))
    if len(result["lens_paths"]) != 1:
        raise BackendError(_OP, "Expected one restored lens")
    lens = Path(result["lens_paths"][0])
    assets = {}
    for path in folder.rglob("*"):
        if path.is_file() and path != lens and path.suffix.lower() != ".bgf":
            with path.open("rb") as stream:
                assets[path.relative_to(folder)] = hashlib.file_digest(stream, "sha256").digest()
    return _redact(_read(lens, _LENS_LIMIT)), assets


def redact(backend: Any, app: Any, source: str, destination: str, trusted: bool) -> dict[str, Any]:
    ext = Path(source).suffix.lower()
    if ext not in (".zar", ".zmx"):
        raise BackendError(_OP, "Expected .zmx or .zar")
    archive = ext == ".zar"
    if archive and (trusted is not True or app is None):
        raise BackendError(_OP, "ZAR requires trusted=true and owned standalone mode")
    src = _destination(_OP, source, ext, existing=True)
    dst = _destination(_OP, destination, ext)
    if os.name == "nt":
        import ctypes

        if any(ctypes.windll.kernel32.GetDriveTypeW(p.anchor) not in (2, 3, 6) for p in (src, dst)):
            raise BackendError(_OP, "Use local drives only")
    if app is not None:
        protected = [
            Path(app.GlassDir),
            Path(app.CoatingDir),
            Path(app.ProgramDir),
            Path(app.ZemaxDataDir) / "ABG_DATA",
        ]
        if any(dst.is_relative_to(p.resolve()) for p in protected):
            raise BackendError(_OP, "Use a private output folder outside shared catalogs")
    limit = _ARCHIVE_LIMIT if archive else _LENS_LIMIT
    transform = _rewrite if archive else _redact
    data = _read(src, limit)
    clean = transform(data)
    if len(clean) > limit:
        raise BackendError(_OP, "Output exceeds size limit")
    with _stage(_OP, dst) as staged:
        staged.write_bytes(clean)
        if _read(staged, limit) != clean or transform(clean) != clean:
            raise BackendError(_OP, "Redaction verification failed")
        if archive:
            with TemporaryDirectory(dir=staged.parent) as tmp:
                root = Path(tmp)
                # Restore the exact validated snapshot, not a mutable external input.
                original = root / "source.zar"
                original.write_bytes(data)
                if _restored(backend, original, root / "before") != _restored(
                    backend, staged, root / "after"
                ):
                    raise BackendError(_OP, "Restored lens or companion mismatch")
        if _read(src, limit) != data or _read(staged, limit) != clean:
            raise BackendError(_OP, "Source or staged file changed")
    return {
        "status": "completed",
        "format": ext[1:],
        "changed": clean != data,
        "native_restore_verified": archive,
        "scope": "first-line VERS license fields",
    }

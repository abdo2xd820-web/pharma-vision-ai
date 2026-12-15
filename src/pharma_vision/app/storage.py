"""Private image storage abstraction.

Images live outside any web root, are addressed by opaque keys, and are
only reachable through short-lived signed URLs (see security.py).
EXIF/metadata removal happens on ingest, but that is NOT patient
de-identification: visible identifiers are handled by image masks.
"""
from __future__ import annotations

import hashlib
import os
import secrets
import struct
from pathlib import Path


class ImageValidationError(ValueError):
    pass


def detect_image_type(data: bytes) -> str | None:
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    return None


def strip_jpeg_metadata(data: bytes) -> bytes:
    """Drop APPn (EXIF/XMP/etc.) and COM segments from a JPEG."""
    if data[:2] != b"\xff\xd8":
        return data
    out = bytearray(b"\xff\xd8")
    i = 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            break
        marker = data[i + 1]
        if marker == 0xDA:  # start of scan: copy the rest verbatim
            out += data[i:]
            return bytes(out)
        length = struct.unpack(">H", data[i + 2:i + 4])[0]
        segment = data[i:i + 2 + length]
        if not (0xE0 <= marker <= 0xEF or marker == 0xFE):
            out += segment
        i += 2 + length
    out += data[i:]
    return bytes(out)


def strip_png_metadata(data: bytes) -> bytes:
    """Drop text/time/EXIF ancillary chunks from a PNG."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return data
    drop = {b"tEXt", b"zTXt", b"iTXt", b"tIME", b"eXIf"}
    out = bytearray(data[:8])
    i = 8
    while i + 8 <= len(data):
        length = struct.unpack(">I", data[i:i + 4])[0]
        chunk_type = data[i + 4:i + 8]
        chunk = data[i:i + 12 + length]
        if chunk_type not in drop:
            out += chunk
        i += 12 + length
        if chunk_type == b"IEND":
            break
    return bytes(out)


def image_dimensions(data: bytes, content_type: str) -> tuple[int, int]:
    """Read pixel dimensions from headers only (no full decode)."""
    if content_type == "image/png":
        if len(data) < 24 or data[12:16] != b"IHDR":
            raise ImageValidationError("malformed PNG header")
        return struct.unpack(">II", data[16:24])
    if content_type == "image/jpeg":
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                break
            marker = data[i + 1]
            length = struct.unpack(">H", data[i + 2:i + 4])[0]
            if marker in (0xC0, 0xC1, 0xC2):  # SOF0/1/2
                height, width = struct.unpack(">HH", data[i + 5:i + 9])
                return width, height
            i += 2 + length
        raise ImageValidationError("malformed JPEG: no frame header")
    raise ImageValidationError("unsupported image type")


def strip_metadata(data: bytes, content_type: str) -> bytes:
    if content_type == "image/jpeg":
        return strip_jpeg_metadata(data)
    if content_type == "image/png":
        return strip_png_metadata(data)
    return data


class PrivateStorage:
    """Filesystem implementation of the private storage abstraction."""

    def __init__(self, root: str):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        # Keys are server-generated; refuse anything path-like.
        if "/" in key or "\\" in key or ".." in key:
            raise ImageValidationError("invalid storage key")
        return self.root / key

    def put(self, data: bytes, content_type: str, max_bytes: int,
            max_dimension: int = 8000, max_pixels: int = 40_000_000) -> dict:
        if len(data) == 0 or len(data) > max_bytes:
            raise ImageValidationError("image size out of allowed range")
        detected = detect_image_type(data)
        if detected is None or detected != content_type:
            raise ImageValidationError("unsupported or mismatched image type")
        width, height = image_dimensions(data, content_type)
        if width <= 0 or height <= 0 or width > max_dimension or height > max_dimension:
            raise ImageValidationError("image dimensions out of allowed range")
        if width * height > max_pixels:
            raise ImageValidationError("image pixel count out of allowed range")
        cleaned = strip_metadata(data, content_type)
        key = secrets.token_hex(24) + (".jpg" if content_type == "image/jpeg" else ".png")
        path = self._path(key)
        path.write_bytes(cleaned)
        os.chmod(path, 0o600)
        return {
            "storage_key": key,
            "byte_size": len(cleaned),
            "sha256": hashlib.sha256(cleaned).hexdigest(),
            "exif_removed": 1,
            "width": width, "height": height,
        }

    def get(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def secure_delete(self, key: str) -> bool:
        path = self._path(key)
        if not path.exists():
            return False
        size = path.stat().st_size
        # Best-effort overwrite before unlink. NOTE: on SSDs, copy-on-write
        # filesystems, snapshots or backups this cannot guarantee physical
        # erasure; see docs/security-privacy-checklist.md.
        with path.open("r+b") as fh:
            fh.write(secrets.token_bytes(size))
            fh.flush()
            os.fsync(fh.fileno())
        path.unlink()
        return True

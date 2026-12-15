"""Apply identifier masks to served image bytes (Phase 2.0.1 P0).

Masked output is re-encoded from decoded pixels with mask rectangles
painted opaque black, so masked content cannot be recovered from the
served file. PNG is handled in pure Python; JPEG requires Pillow and
fails closed (never serves the unmasked original) when unavailable.
"""
from __future__ import annotations

import io
import struct
import zlib


class MaskingUnavailable(RuntimeError):
    pass


def _png_chunk(kind: bytes, data: bytes) -> bytes:
    return (struct.pack(">I", len(data)) + kind + data
            + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))


def _decode_png(data: bytes):
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise MaskingUnavailable("not a PNG")
    pos, idat, plte, trns = 8, b"", None, None
    width = height = bit_depth = color_type = None
    while pos + 8 <= len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        kind = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        if kind == b"IHDR":
            width, height, bit_depth, color_type = struct.unpack(">IIBB", body[:10])
            if body[10:13] != b"\x00\x00\x00":
                raise MaskingUnavailable("interlaced/compressed PNG unsupported")
        elif kind == b"PLTE":
            plte = body
        elif kind == b"tRNS":
            trns = body
        elif kind == b"IDAT":
            idat += body
        elif kind == b"IEND":
            break
        pos += 12 + length
    channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(color_type)
    if channels is None or bit_depth not in (8, 16):
        raise MaskingUnavailable(f"unsupported PNG color_type={color_type} depth={bit_depth}")
    # M2: cap decompressed size (decompression-bomb guard).
    expected = height * (1 + width * channels * (bit_depth // 8))
    raw = zlib.decompressobj().decompress(idat, expected + 1)
    if len(raw) > expected:
        raise MaskingUnavailable("PNG decompressed size exceeds header claim")
    bpp = channels * (bit_depth // 8)
    stride = width * bpp
    rows, prev, offset = [], bytearray(stride), 0
    for _ in range(height):
        filt = raw[offset]
        line = bytearray(raw[offset + 1:offset + 1 + stride])
        offset += 1 + stride
        for i in range(stride):
            left = line[i - bpp] if i >= bpp else 0
            up = prev[i]
            up_left = prev[i - bpp] if i >= bpp else 0
            if filt == 1:
                line[i] = (line[i] + left) & 0xFF
            elif filt == 2:
                line[i] = (line[i] + up) & 0xFF
            elif filt == 3:
                line[i] = (line[i] + (left + up) // 2) & 0xFF
            elif filt == 4:
                p = left + up - up_left
                pa, pb, pc = abs(p - left), abs(p - up), abs(p - up_left)
                pred = left if (pa <= pb and pa <= pc) else (up if pb <= pc else up_left)
                line[i] = (line[i] + pred) & 0xFF
            elif filt != 0:
                raise MaskingUnavailable("bad PNG filter")
        rows.append(line)
        prev = line
    return width, height, bit_depth, color_type, channels, rows, plte, trns


def _mask_png(data: bytes, masks: list[dict]) -> bytes:
    width, height, bit_depth, color_type, channels, rows, plte, trns = _decode_png(data)
    bpp = channels * (bit_depth // 8)
    for m in masks:
        x0, y0 = int(m["x"] * width), int(m["y"] * height)
        x1 = min(width, int((m["x"] + m["w"]) * width) + 1)
        y1 = min(height, int((m["y"] + m["h"]) * height) + 1)
        for y in range(max(0, y0), y1):
            row = rows[y]
            for x in range(max(0, x0), x1):
                start = x * bpp
                for k in range(bpp):
                    # Alpha channel (color types 4/6) stays opaque.
                    is_alpha = color_type in (4, 6) and k >= bpp - (bit_depth // 8)
                    row[start + k] = 0xFF if is_alpha else 0x00
    ihdr = struct.pack(">IIBBBBB", width, height, bit_depth, color_type, 0, 0, 0)
    raw = b"".join(b"\x00" + bytes(r) for r in rows)
    out = b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr)
    if plte:
        out += _png_chunk(b"PLTE", plte)
    if trns:
        out += _png_chunk(b"tRNS", trns)
    out += _png_chunk(b"IDAT", zlib.compress(raw)) + _png_chunk(b"IEND", b"")
    return out


def _mask_with_pillow(data: bytes, masks: list[dict], content_type: str) -> bytes:
    try:
        from PIL import Image, ImageDraw
    except ImportError as exc:
        raise MaskingUnavailable(
            "JPEG masking requires Pillow; refusing to serve unmasked image") from exc
    img = Image.open(io.BytesIO(data)).convert("RGB")
    draw = ImageDraw.Draw(img)
    for m in masks:
        draw.rectangle([m["x"] * img.width, m["y"] * img.height,
                        (m["x"] + m["w"]) * img.width, (m["y"] + m["h"]) * img.height],
                       fill=(0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="JPEG" if content_type == "image/jpeg" else "PNG")
    return buf.getvalue()


def apply_masks(data: bytes, content_type: str, masks: list[dict]) -> bytes:
    if not masks:
        return data
    if content_type == "image/png":
        try:
            return _mask_png(data, masks)
        except MaskingUnavailable:
            return _mask_with_pillow(data, masks, content_type)
    return _mask_with_pillow(data, masks, content_type)

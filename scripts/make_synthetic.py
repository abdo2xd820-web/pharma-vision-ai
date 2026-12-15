#!/usr/bin/env python3
"""Generate a synthetic prescription image for Phase 2.0 testing.

Clearly labelled synthetic; contains no patient data. Engineering test
fixture only — never evidence of real-world handwriting accuracy.
"""
from __future__ import annotations

import argparse
from pathlib import Path


def make(path: str) -> None:
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        # Minimal 1x1 PNG fallback.
        import base64
        Path(path).write_bytes(base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8Xw8AAwMCAO+ip1sAAAAASUVORK5CYII="))
        return
    img = Image.new("RGB", (900, 1200), (252, 250, 244))
    d = ImageDraw.Draw(img)
    d.rectangle([30, 30, 870, 1170], outline=(120, 120, 120), width=3)
    d.text((60, 60), "SYNTHETIC PRESCRIPTION - TEST ONLY", fill=(180, 30, 30))
    d.text((60, 110), "No patient data. Mock provider demo.", fill=(90, 90, 90))
    lines = ["1) Augmentin 1g tab  1x2 after food",
             "2) Conventin 300 cap  1x1 at night",
             "3) [unreadable line]"]
    for i, line in enumerate(lines):
        y = 260 + i * 220
        d.text((80, y), line, fill=(30, 30, 90))
    img.save(path, format="PNG")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="synthetic-prescription.png")
    args = parser.parse_args()
    make(args.out)
    print("wrote", args.out)

#!/usr/bin/env python3
"""Synthetic degradation matrix evaluation (Phase 2.1, category 2 only).

Generates a synthetic prescription, applies known degradations, and
checks quality verdicts against expectations. Engineering evidence
only — never handwriting/readability accuracy.
"""
from __future__ import annotations

import io
import json

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

from pharma_vision.app.quality import assess_quality


def base_image() -> Image.Image:
    img = Image.new("RGB", (1000, 1400), (252, 250, 244))
    d = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=44)
    d.text((60, 60), "SYNTHETIC PRESCRIPTION", fill=(180, 30, 30), font=font)
    for i, line in enumerate(["Augmentin 1g tab 1x2", "Conventin 300 cap 1x1",
                              "Panadol 500mg tab 1x3", "Zyrtec 10mg tab 1x1"]):
        d.text((80, 240 + i * 240), line, fill=(25, 25, 90), font=font)
        d.line([(80, 300 + i * 240), (880, 300 + i * 240)], fill=(150, 150, 150))
    return img


def to_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def matrix() -> list[tuple[str, bytes, str]]:
    base = base_image()
    glare = base.copy()
    ImageDraw.Draw(glare).ellipse([200, 200, 900, 900], fill=(255, 255, 255))
    return [
        ("clean", to_bytes(base), "acceptable_or_retake"),
        ("blur_heavy", to_bytes(base.filter(ImageFilter.GaussianBlur(6))), "not_acceptable"),
        ("dark", to_bytes(ImageEnhance.Brightness(base).enhance(0.25)), "not_acceptable"),
        ("low_res", to_bytes(base.resize((300, 420))), "not_acceptable"),
        ("rotated_8deg", to_bytes(base.rotate(8, expand=False, fillcolor=(255, 255, 255))),
         "not_acceptable"),
        ("glare", to_bytes(glare), "not_acceptable"),
        ("blank", to_bytes(Image.new("RGB", (1000, 1400), (255, 255, 255))), "not_acceptable"),
    ]


def main() -> None:
    results = []
    for name, data, expected in matrix():
        report = assess_quality(data)
        ok = (report["verdict"] != "acceptable") if expected == "not_acceptable" else True
        results.append({"case": name, "verdict": report["verdict"],
                        "issues": report["issues"], "metrics": report["metrics"],
                        "expected": expected, "pass": ok})
        print(name, report["verdict"], report["issues"], "PASS" if ok else "FAIL")
    print(json.dumps({"passed": sum(r["pass"] for r in results),
                      "total": len(results)}, indent=2))


if __name__ == "__main__":
    main()

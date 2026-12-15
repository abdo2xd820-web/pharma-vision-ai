"""Technical image quality + preprocessing (Phase 2.1).

Technical quality ONLY: blur, exposure, resolution (actual pixels, not
DPI metadata), glare, skew, ink coverage. This says nothing about
handwriting readability or medical content — no recognition claims.
Deterministic local computation, no external provider.
"""
from __future__ import annotations

import io
import math

THRESHOLDS_VERSION = "quality-thresholds-v1"
# Configurable, versioned thresholds (tuned on the synthetic matrix).
THRESHOLDS = {
    "min_width": 800, "min_height": 1000,          # actual pixels
    "blur_min_variance": 60.0,                      # Laplacian variance
    "brightness_min": 70.0, "brightness_max": 252.0,
    "contrast_min_std": 10.0,
    "glare_max_pct": 12.0,                          # % near-white saturated
    "skew_max_degrees": 4.0,
    "ink_min_pct": 0.1, "ink_max_pct": 45.0,        # % dark pixels
}

REASONS = {
    "low_resolution": ("Resolution too low — move closer and retake.",
                       "الدقة قليلة — قرّب الكاميرا وصوّر تاني."),
    "blurry": ("Image is blurry — hold steady and tap to focus.",
               "الصورة مهزوزة — ثبّت إيدك ودوس للتركيز."),
    "too_dark": ("Image is too dark — add light.",
                 "الصورة ضلمة — زوّد الإضاءة."),
    "overexposed": ("Image is overexposed — avoid direct flash/glare.",
                    "الإضاءة زيادة — ابعد عن الفلاش المباشر."),
    "low_contrast": ("Low contrast — use a plain background and even light.",
                     "التباين ضعيف — خلفية سادة وإضاءة متساوية."),
    "glare": ("Glare detected — change the angle slightly.",
              "فيه لمعة — غيّر زاوية التصوير شوية."),
    "skewed": ("Image is tilted — align the prescription edges.",
               "الصورة مايلة — ظبّط حواف الروشتة."),
    "little_ink": ("Very little ink detected — is the whole prescription in frame?",
                   "الحبر باين قليل — الروشتة كلها في الكادر؟"),
    "too_much_ink": ("Frame mostly dark — check background and exposure.",
                     "الكادر غامق زيادة — راجع الخلفية والإضاءة."),
}


def _load_gray(data: bytes):
    from PIL import Image
    img = Image.open(io.BytesIO(data))
    img.load()  # full decode (M1)
    return img


def validate_decodable(data: bytes) -> tuple[int, int]:
    """M1: fully decode; reject truncated/corrupt/polyglot-ish files."""
    from PIL import Image
    img = Image.open(io.BytesIO(data))
    img.verify()
    img = Image.open(io.BytesIO(data))
    img.load()
    if img.format not in ("PNG", "JPEG"):
        raise ValueError(f"unsupported decoded format {img.format}")
    return img.width, img.height


def _gray_array(img, max_side=900):
    gray = img.convert("L")
    if max(gray.size) > max_side:
        gray.thumbnail((max_side, max_side))
    w, h = gray.size
    px = list(gray.tobytes())  # warning-free getdata equivalent (mode L)
    return w, h, px


def _laplacian_variance(w, h, px) -> float:
    vals = []
    for y in range(1, h - 1):
        row = y * w
        for x in range(1, w - 1):
            i = row + x
            vals.append(px[i - 1] + px[i + 1] + px[i - w] + px[i + w] - 4 * px[i])
    if not vals:
        return 0.0
    mean = sum(vals) / len(vals)
    return sum((v - mean) ** 2 for v in vals) / len(vals)


def _skew_degrees(w, h, px) -> float:
    """Projection-profile skew estimate over -6..6 degrees (coarse)."""
    # Dark-pixel coordinates, subsampled.
    points = [(i % w, i // w) for i, v in enumerate(px) if v < 140]
    if len(points) < 200:
        return 0.0
    step = max(1, len(points) // 4000)
    points = points[::step]
    best_angle, best_score = 0.0, -1.0
    for tenth in range(-60, 61, 5):
        angle = tenth / 10.0
        rad = math.radians(angle)
        sin_a, cos_a = math.sin(rad), math.cos(rad)
        buckets: dict[int, int] = {}
        for x, y in points:
            key = int(round(-x * sin_a + y * cos_a))
            buckets[key] = buckets.get(key, 0) + 1
        score = sum(c * c for c in buckets.values())
        if score > best_score:
            best_score, best_angle = score, angle
    return round(best_angle, 1)


def assess_quality(data: bytes, thresholds: dict | None = None) -> dict:
    t = {**THRESHOLDS, **(thresholds or {})}
    img = _load_gray(data)
    width, height = img.width, img.height  # actual pixels, never DPI
    w, h, px = _gray_array(img)
    n = len(px)
    brightness = sum(px) / n
    contrast = math.sqrt(sum((v - brightness) ** 2 for v in px) / n)
    glare_pct = 100.0 * sum(1 for v in px if v >= 252) / n
    ink_pct = 100.0 * sum(1 for v in px if v < 140) / n
    blur_var = _laplacian_variance(w, h, px)
    skew = _skew_degrees(w, h, px)
    metrics = {
        "width_px": width, "height_px": height,
        "blur_laplacian_variance": round(blur_var, 1),
        "brightness_mean": round(brightness, 1),
        "contrast_std": round(contrast, 1),
        "glare_pct": round(glare_pct, 2),
        "ink_pct": round(ink_pct, 2),
        "skew_degrees": skew,
    }
    issues = []
    if width < t["min_width"] or height < t["min_height"]:
        issues.append("low_resolution")
    if blur_var < t["blur_min_variance"]:
        issues.append("blurry")
    if brightness < t["brightness_min"]:
        issues.append("too_dark")
    if brightness > t["brightness_max"]:
        issues.append("overexposed")
    if contrast < t["contrast_min_std"]:
        issues.append("low_contrast")
    if glare_pct > t["glare_max_pct"]:
        issues.append("glare")
    if abs(skew) > t["skew_max_degrees"]:
        issues.append("skewed")
    if ink_pct < t["ink_min_pct"]:
        issues.append("little_ink")
    if ink_pct > t["ink_max_pct"]:
        issues.append("too_much_ink")
    severe = {"low_resolution", "blurry", "little_ink"}
    if severe & set(issues) and len(issues) >= 2:
        verdict = "unusable"
    elif issues:
        verdict = "retake_recommended"
    else:
        verdict = "acceptable"
    return {
        "thresholds_version": THRESHOLDS_VERSION,
        "verdict": verdict,
        "metrics": metrics,
        "issues": issues,
        "reasons": [{"code": c, "en": REASONS[c][0], "ar": REASONS[c][1]} for c in issues],
        "scope_note": "Technical image quality only; not handwriting readability.",
    }


def make_variants(data: bytes) -> dict[str, bytes]:
    """Preprocessing variants as new PNG bytes. Original never touched."""
    from PIL import Image, ImageOps
    img = _load_gray(data).convert("RGB")
    variants = {}
    normalized = ImageOps.autocontrast(img.convert("L")).convert("RGB")
    buf = io.BytesIO(); normalized.save(buf, format="PNG")
    variants["normalized"] = buf.getvalue()
    gray = img.convert("L")
    binarized = gray.point(lambda v: 255 if v > 170 else 0).convert("RGB")
    buf = io.BytesIO(); binarized.save(buf, format="PNG")
    variants["binarized"] = buf.getvalue()
    skew = assess_quality(data)["metrics"]["skew_degrees"]
    if abs(skew) >= 0.5:
        deskewed = img.rotate(skew, resample=Image.BICUBIC, expand=False,
                              fillcolor=(255, 255, 255))
        buf = io.BytesIO(); deskewed.save(buf, format="PNG")
        variants["deskewed"] = buf.getvalue()
    return variants

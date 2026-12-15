"""Phase 2.2: deterministic text-region detection + item segmentation.

Classical image processing only (ink projection profiles) — no AI
provider, no recognition claims. Regions are bound to an image_id by
the caller; coordinates are normalized 0..1 so they survive resizing.
Evaluation category 3 (detection/segmentation) only.
"""
from __future__ import annotations

import io

DETECTOR_VERSION = "projection-regions-v3"


def detect_regions(data: bytes) -> dict:
    from PIL import Image
    img = Image.open(io.BytesIO(data))
    img.load()
    gray = img.convert("L")
    w, h = gray.size
    px = bytearray(gray.tobytes())
    # Remove long horizontal/vertical strokes (brackets, ruled lines,
    # printed borders) that merge separate handwritten lines.
    for y in range(h):
        run = 0
        for x in range(w + 1):
            if x < w and px[y * w + x] < 160:
                run += 1
            else:
                if run > w * 0.25:
                    for xx in range(x - run, x):
                        px[y * w + xx] = 255
                run = 0
    for x in range(w):
        run = 0
        for y in range(h + 1):
            if y < h and px[y * w + x] < 160:
                run += 1
            else:
                if run > h * 0.20:
                    for yy in range(y - run, y):
                        px[yy * w + x] = 255
                run = 0
    # Ink rows: dark pixel fraction per row.
    row_ink = []
    for y in range(h):
        row = px[y * w:(y + 1) * w]
        row_ink.append(sum(1 for v in row if v < 160))
    threshold = max(2, int(w * 0.002))
    bands = []
    start = None
    gap = 0
    max_gap = max(3, h // 400)  # merge lines split by small gaps
    for y, ink in enumerate(row_ink):
        if ink > threshold:
            if start is None:
                start = y
            gap = 0
            last = y
        elif start is not None:
            gap += 1
            if gap > max_gap:
                bands.append((start, last))
                start = None
                gap = 0
    if start is not None:
        bands.append((start, last))
    # Valley splitting: tall merged bands (real handwriting touching
    # across lines) split at local ink minima well below band median.
    split_bands = []
    for y0, y1 in bands:
        stack = [(y0, y1)]
        while stack:
            a, b = stack.pop()
            if b - a < h * 0.09:
                split_bands.append((a, b))
                continue
            segment = sorted(row_ink[a:b + 1])
            median = segment[len(segment) // 2]
            # search valley in middle 70% away from edges
            lo, hi = a + int((b - a) * 0.15), b - int((b - a) * 0.15)
            valley = min(range(lo, hi), key=lambda y: row_ink[y])
            if row_ink[valley] <= max(threshold * 3, median * 0.35):
                stack.append((a, valley))
                stack.append((valley + 1, b))
            else:
                split_bands.append((a, b))
    bands = sorted(split_bands)
    regions = []
    for idx, (y0, y1) in enumerate(bands):
        if y1 - y0 < 6:  # noise band
            continue
        # Horizontal extent of ink inside the band.
        min_x, max_x = w, 0
        for y in range(y0, y1 + 1):
            row = px[y * w:(y + 1) * w]
            for x, v in enumerate(row):
                if v < 160:
                    if x < min_x:
                        min_x = x
                    if x > max_x:
                        max_x = x
        if max_x <= min_x:
            continue
        regions.append({
            "region_index": len(regions) + 1,
            "bbox": {"x": round(min_x / w, 4), "y": round(y0 / h, 4),
                     "w": round((max_x - min_x) / w, 4),
                     "h": round((y1 - y0) / h, 4)},
            "ink_pixels": int(sum(row_ink[y0:y1 + 1])),
        })
    return {"detector_version": DETECTOR_VERSION, "image_width": w,
            "image_height": h, "regions": regions,
            "scope_note": "Region detection only; no text recognition."}

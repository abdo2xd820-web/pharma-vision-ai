"""Layer 3 for hard lines: enlarged per-line re-read, candidate-checked.

Only ambiguous/abstained items are re-read, one cropped line at a time.
The reader is injected by the caller (free ensemble providers in
production, a fake in tests); this module makes no network call and
never confirms a candidate. A re-read can only add evidence for the
pharmacist: raw transcription first, candidate match second, NONE
when the ink does not support any candidate.
"""
from __future__ import annotations

import base64
import io
import re

AMBIGUOUS_STATES = {"ambiguous_abstain", "unreadable_abstain"}


def select_hard_items(items):
    """Items worth a cropped re-read: abstained ones only."""
    return [it for it in items if it.get("state") in AMBIGUOUS_STATES]


def crop_line(image_bytes, bbox, *, pad_x=0.04, pad_y=0.6, scale=3):
    """Crop one line by normalized bbox, pad, upscale. Returns JPEG bytes.

    Padding is relative: pad_x of image width each side, pad_y of the
    line height above/below, so ascenders/descenders are not clipped.
    Upscaling uses LANCZOS; no sharpening that could invent strokes.
    """
    from PIL import Image
    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    w, h = img.size
    x0 = max(0, int((bbox["x"] - pad_x) * w))
    x1 = min(w, int((bbox["x"] + bbox["w"] + pad_x) * w))
    line_h = max(1.0, bbox["h"] * h)
    y0 = max(0, int(bbox["y"] * h - pad_y * line_h))
    y1 = min(h, int((bbox["y"] + bbox["h"]) * h + pad_y * line_h))
    if x1 <= x0 or y1 <= y0:
        raise ValueError("empty_crop")
    crop = img.crop((x0, y0, x1, y1))
    if scale > 1:
        crop = crop.resize((crop.width * scale, crop.height * scale),
                           Image.LANCZOS)
    out = io.BytesIO()
    crop.save(out, "JPEG", quality=92)
    return out.getvalue()


def build_reread_prompt(raw, candidates):
    names = ", ".join(c["name"] for c in candidates[:3]) or "(none)"
    return (
        "This crop is ONE handwritten medication line from an Egyptian "
        "prescription, enlarged. First transcribe it letter by letter "
        "exactly as written, marking uncertain letters with ?. "
        f"A previous reading was: {raw!r}. Candidate drug names from "
        f"the Egyptian index: {names}. "
        "Only if the ink clearly matches one candidate, name it; "
        "otherwise answer NONE. Never force a match. "
        "Reply in exactly two lines:\nRAW: <transcription>\nMATCH: <candidate name or NONE>"
    )


def parse_reread(text, candidates):
    raw, match = "", None
    for line in str(text).splitlines():
        line = line.strip()
        if line.upper().startswith("RAW:"):
            raw = line[4:].strip()
        elif line.upper().startswith("MATCH:"):
            value = line[6:].strip()
            if value and value.upper() != "NONE":
                # Only a listed candidate may be matched; anything else
                # the model invents is discarded, not trusted.
                for c in candidates[:3]:
                    if re.sub(r"[^a-z0-9]", "", value.lower()) == \
                       re.sub(r"[^a-z0-9]", "", c["name"].lower()):
                        match = c["name"]
                        break
    return {"raw_transcription": raw, "matched_candidate": match}


def reread_hard_lines(image_bytes, items, reader, *,
                      real_patient=False, paid_privacy_confirmed=False,
                      consented_anonymized=False):
    """Re-read abstained items that carry a bbox.

    reader(crop_jpeg_bytes, prompt) -> response text, injected.
    Items without a bbox are skipped with a reason: guessing which
    region a consensus line came from would re-read the wrong ink.
    Free-tier cloud readers must not receive real-patient images
    unless paid privacy is confirmed or the sample is consented and
    anonymized (identifiers already removed by the caller).
    """
    if real_patient and not (paid_privacy_confirmed or consented_anonymized):
        raise PermissionError("free_tier_real_patient_refused")
    def _one(item):
        entry = {"raw": item.get("raw"), "state_before": item.get("state"),
                 "candidates": item.get("candidates", [])[:3],
                 "confirmed": False, "requires_pharmacist_review": True}
        bbox = item.get("bbox")
        if not bbox:
            entry.update({"reread": "skipped", "reason": "no_bbox"})
            return entry
        try:
            crop = crop_line(image_bytes, bbox)
            prompt = build_reread_prompt(item.get("raw", ""), entry["candidates"])
            parsed = parse_reread(reader(crop, prompt), entry["candidates"])
        except Exception:
            entry.update({"reread": "failed"})
            return entry
        entry.update({"reread": "done",
                      "crop_bytes": len(crop),
                      "crop_b64_len": len(base64.b64encode(crop)),
                      **parsed,
                      "state_after": "ambiguous_abstain"})
        return entry
    hard = select_hard_items(items)[:4]  # cap: speed
    if len(hard) > 1:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=len(hard)) as ex:
            results = list(ex.map(_one, hard))
    else:
        results = [_one(it) for it in hard]
    return {"hard_lines": results,
            "scope_note": "Cropped re-read evidence only; no candidate "
                          "confirmed; pharmacist chooses."}


def assign_bboxes(items, regions):
    """Attach region bboxes to items by vertical order.

    Consensus lines arrive roughly top-to-bottom as read; detected
    regions are top-to-bottom by construction. When counts differ,
    map proportionally by position. This is an approximation labelled
    in evidence (bbox_source=region_order), never exact alignment.
    """
    boxes = [r["bbox"] for r in sorted(regions, key=lambda r: r["bbox"]["y"])
             if isinstance(r, dict) and isinstance(r.get("bbox"), dict)]
    if not boxes or not items:
        return items
    for i, item in enumerate(items):
        if item.get("bbox"):
            continue
        pos = i / max(1, len(items) - 1) if len(items) > 1 else 0
        idx = min(len(boxes) - 1, round(pos * (len(boxes) - 1)))
        item["bbox"] = boxes[idx]
        item["bbox_source"] = "region_order_approx"
    return items

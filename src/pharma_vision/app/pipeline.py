"""Final-stage free pipeline: quality -> regions -> ensemble raw
readings -> retrieval correction -> pharmacist-review report.
Paid providers slot in later via the same provider interface."""
from __future__ import annotations
from .quality import assess_quality
from .regions import detect_regions
from .hard_line import assign_bboxes
from .ensemble import combine_readings
from .retrieval import retrieve
from .analysis import analyze_line
from .context import apply_context

def run_pipeline(image_bytes, readings, *, index_path=None,
                 real_patient=False, paid_privacy_confirmed=False):
    quality = assess_quality(image_bytes)
    regions = detect_regions(image_bytes)
    consensus = combine_readings(readings, real_patient=real_patient,
                                 paid_privacy_confirmed=paid_privacy_confirmed)
    items = []
    for line in consensus["lines"]:
        import re as _re
        _fm = _re.search(r"\b(tab|tabs|tablet|cap|caps|capsule|sup|supp|syrup|amp|vial|inj|cream|oint|gel|drops|sachet)\b",
                         line["text"], _re.I)
        r = retrieve(line["text"], form=_fm.group(1) if _fm else None,
                     index_path=index_path)
        _top = r["candidates"][0]["score"] if r["candidates"] else 0
        items.append({"raw": line["text"], "agreement": line["agreement"],
                      # Honest coverage flag: a correct raw reading of a
                      # brand absent from the Egyptian index must not be
                      # dressed up as a weak look-alike candidate.
                      "index_match": "strong" if _top >= 0.85 else "weak_or_absent",
                      "providers": line["providers"], "state": r["state"],
                      "candidates": r["candidates"][:3],
                      "confirmed": False,
                      "requires_pharmacist_review": True})
    ctx = apply_context(items)
    for item in items:
        item["analysis"] = analyze_line(item["raw"], item["candidates"])
    assign_bboxes(items, regions["regions"])
    return {"quality": quality, "regions": regions["regions"],
            "items": items, "context": ctx, "providers_used": consensus["providers_used"],
            "provider_status": [{"provider": r.get("provider"),
                                 "lines": len(r.get("lines") or []),
                                 "error": r.get("error")} for r in readings],
            "providers_refused": consensus["providers_refused"],
            "total_cost_usd": consensus["total_cost_usd"],
            "scope_note": "Free-tier ensemble; no candidate confirmed; pharmacist review required."}

EDDB_SEARCH_URL = ("https://eservices.edaegypt.gov.eg/EDASearch/"
                   "SearchRegDrugs.aspx")

def eddb_verify_link(candidate_name):
    """One-tap official verification: opens EDDB search; pharmacist
    enters the verification code (human step) and searches the name.
    The name travels in the fragment only, never auto-submitted."""
    from urllib.parse import quote
    return f"{EDDB_SEARCH_URL}#trade={quote(str(candidate_name)[:64])}"

def pharmacist_report(result):
    """Human report: every item shows its top candidates with scores,
    especially ambiguous ones — pharmacist chooses, system never does."""
    lines = []
    for item in result["items"]:
        cands = ", ".join(f"{c['name']} ({c['score']})" for c in item["candidates"][:3]) or "لا مرشحين"
        flag = "⚠️ غامض — اختر بنفسك" if item["state"] == "ambiguous_abstain" else "مراجعة"
        top = item["candidates"][0]["name"] if item["candidates"] else ""
        verify = f" | تحقق هيئة الدواء: {eddb_verify_link(top)}" if top else ""
        lines.append(f"- {item['raw']} [{item['agreement']}] {flag}: {cands}{verify}")
    return "\n".join(lines)

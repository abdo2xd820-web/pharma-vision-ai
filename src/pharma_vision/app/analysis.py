"""Pharmacist-style analysis layer: literal reading + candidate +
ingredient/form/strength + dose group + confirmation level, mirroring
how a pharmacist annotates a line. Never confirms automatically."""
import re

DOSE_GROUPS = [
    (r"بعد الفطار|بعد الافطار|after breakfast", "بعد الفطار"),
    (r"قبل الفطار|before breakfast", "قبل الفطار"),
    (r"بعد الغداء|بعد الغدا|after lunch", "بعد الغداء"),
    (r"بعد العشاء|after dinner", "بعد العشاء"),
    (r"قبل النوم|at bedtime|hs\b", "قبل النوم"),
    (r"قبل الاكل|قبل الأكل|before meals", "قبل الأكل"),
    (r"بعد الاكل|بعد الأكل|after meals", "بعد الأكل"),
    (r"عند الحاجة|عند اللزوم|prn", "عند الحاجة"),
]
STRENGTH = re.compile(r"(\d+(?:\.\d+)?)\s*(mg|gm|g|ml|mcg|iu)\b", re.I)
FREQ = re.compile(r"(كل\s*\d+\s*ساعة|every\s*\d+\s*h|\d\s*[x×]\s*\d|مرة يومي|مرتين|ثلاث مرات)", re.I)
DURATION = re.compile(r"([×x]\s*\d+\s*(?:يوم|أيام|ايام|days?))", re.I)
FORMS = {"tab":"أقراص","cap":"كبسول","sup":"لبوس","syrup":"شراب",
         "amp":"أمبول","vial":"فيال","cream":"كريم","gel":"جل","drops":"نقط"}

def analyze_line(raw, candidates, context_text=""):
    text = f"{raw} {context_text}"
    group = next((label for pat, label in DOSE_GROUPS
                  if re.search(pat, text, re.I)), None)
    strength = STRENGTH.search(text)
    form = next((label for key, label in FORMS.items()
                 if re.search(rf"\b{key}\b", raw, re.I)), None)
    top = candidates[0] if candidates else None
    if top and top.get("evidence", {}).get("alias_reviewed"):
        level = "مؤكد بقاموس الصيدلي"
    elif top and top["score"] >= 0.95:
        level = "مرشح قوي — مراجعة"
    elif top:
        level = "غامض — اختر بنفسك"
    else:
        level = "غير مقروء — يحتاج مراجعة الصيدلي"
    return {
        "literal": raw,
        "candidate": top["name"] if top else None,
        "ingredient": (", ".join((top.get("ingredient") or "").split(",")[:2]).strip()[:80] or None) if top else None,
        "form": form,
        "strength": f"{strength.group(1)}{strength.group(2).lower()}" if strength else None,
        "frequency": (FREQ.search(text).group(1) if FREQ.search(text) else None),
        "duration": (DURATION.search(text).group(1) if DURATION.search(text) else None),
        "dose_group": group,
        "confirmation": level,
        "confirmed": False,
        "alternatives": [c["name"] for c in candidates[1:3]],
    }

def analysis_report(items):
    lines = []
    for it in items:
        a = it["analysis"]
        parts = [f"- {a['literal']} → {a['candidate'] or '؟'}",
                 f"({a['confirmation']})"]
        if a["ingredient"]: parts.append(f"المادة: {a['ingredient']}")
        if a["form"]: parts.append(f"الشكل: {a['form']}")
        if a["strength"]: parts.append(f"التركيز: {a['strength']}")
        if a["dose_group"]: parts.append(f"المجموعة: {a['dose_group']}")
        if a["frequency"]: parts.append(f"التكرار: {a['frequency']}")
        if a["duration"]: parts.append(f"المدة: {a['duration']}")
        lines.append(" | ".join(parts))
    return "\n".join(lines)

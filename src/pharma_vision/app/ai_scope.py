"""AI scope: answers ONLY from app data (drug index + case reference),
with the source shown. No outside knowledge, no invented facts."""
from .drug_search import search
from .cases import CASES
def ask(q):
    q=(q or "").strip()
    if len(q)<2: return {"error":"اكتب السؤال."}
    # case match by keyword in title
    for cid,c in CASES.items():
        if any(w in q for w in c["title"].split("/") if len(w.strip())>3):
            return {"answer":f"{c['title']}\n{c['explain']}\nترشيحات: "+", ".join(c["recommendations"]),
                    "source":"مرجع الحالات الشائعة في التطبيق"}
    # drug search: try whole query, then longest word
    res=search(q,limit=5)["results"]
    if not res:
        words=sorted(q.split(),key=len,reverse=True)
        for w in words:
            if len(w)>=3:
                res=search(w,limit=5)["results"]
                if res: break
    if not res:
        return {"answer":"مش لاقي ده في داتا التطبيق، ومش هجاوب من بره الداتا.",
                "source":"فهرس الأدوية المصري (62,995 اسم)"}
    lines=[]
    for r in res[:3]:
        lines.append(f"{r['name']} ({r.get('arabic_name') or ''}) — المادة: {', '.join(r['ingredients']) or '—'}"
                     f" • الشكل: {', '.join(r['forms']) or '—'} • التركيز: {', '.join(r['strengths']) or '—'}"
                     f" • الشركة: {r.get('company') or '—'}"
                     + (f" • بدائل: {', '.join(r['alternatives'])}" if r["alternatives"] else ""))
    return {"answer":"\n".join(lines),"source":"فهرس الأدوية المصري في التطبيق (62,995 اسم)"}

"""Symptom Q&A bot: answers by complaint for doctor/pharmacist user.
Gives recommendations with a review note (marvin 2026-12-27), asks
history questions, escalates red flags. Uses Gemini text; falls back
to the common-case reference by keywords."""
import json, os, urllib.request
from .cases import CASES

KEYWORDS = {
 "common_cold":["برد","رشح","عطس","زكام","كحة","زور"],
 "gastroenteritis":["اسهال","إسهال","ترجيع","نزلة معوية","مغص"],
 "uti":["حرقان","بول","تبول"],
 "allergic_rhinitis":["حساسية","حكه","حكة"],
 "gerd":["حموضة","ارتجاع","حرقان صدر"],
 "tension_headache":["صداع"],
}
PROMPT = """انت مساعد طبي للطبيب/الصيدلي اللي بيستخدم التطبيق. المستخدم بيوصف شكوى.
رد بالعربي المصري البسيط وبنفس لغة المستخدم لو كتب انجليزي.
اعمل الآتي باختصار: 1) أسئلة تاريخ مرضي مهمة للشكوى 2) احتمالات مرتبة
3) ترشيحات علاجية (فئات وأمثلة) مع جملة «راجعها قبل الاستخدام»
4) علامات خطر تستدعي طوارئ/طبيب فورًا لو موجودة.
متقولش تشخيص أكيد. لو الشكوى فيها علامة خطر ابدأ بيها."""
def answer(text):
    text=(text or "").strip()
    if len(text)<3:
        return {"error":"اكتب الشكوى."}
    key=os.environ.get("GEMINI_API_KEY") or os.environ.get("gemini")
    if key:
        payload={"model":"gemini-3.5-flash-lite","temperature":0.2,"messages":[
            {"role":"system","content":PROMPT},{"role":"user","content":text}]}
        req=urllib.request.Request(
            "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
            data=json.dumps(payload).encode(),
            headers={"Content-Type":"application/json","Authorization":f"Bearer {key}"})
        try:
            with urllib.request.urlopen(req,timeout=40) as r:
                d=json.loads(r.read())
            msg=d["choices"][0]["message"]["content"]
            return {"answer":msg,"review":"ترشيحات للطبيب/الصيدلي — راجعها قبل الاستخدام."}
        except Exception:
            pass
    for cid,words in KEYWORDS.items():
        if any(w in text for w in words):
            c=CASES[cid]
            return {"answer":f"{c['title']}\n{c['explain']}\nأسئلة: "+ " ".join(c["history"])+
                    "\nترشيحات: "+", ".join(c["recommendations"])+
                    "\nعلامات خطر: "+", ".join(c["red_flags"]),
                    "review":"ترشيحات للطبيب/الصيدلي — راجعها قبل الاستخدام."}
    return {"answer":"مش قادر أحدد الحالة من الوصف ده. اكتب الأعراض بالتفصيل: من امتى، الحرارة، والأدوية الحالية.",
            "review":"ترشيحات للطبيب/الصيدلي — راجعها قبل الاستخدام."}

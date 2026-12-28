"""Smart drug search over the deployed Egyptian name index.

Search by brand, ingredient or Arabic name; results carry form,
strength, ingredient, company and same-ingredient alternatives.
Prices are intentionally absent until an official auto-updating
source exists (marvin's standing rule).
"""
from __future__ import annotations
import difflib, gzip, json, os, re
from pathlib import Path

_CACHE = None

def _index():
    global _CACHE
    if _CACHE is not None:
        return _CACHE
    path = os.environ.get("PHARMA_NAME_INDEX") or "data/name-index-egypt.json.gz"
    p = Path(path)
    if not p.exists():
        p = Path(__file__).resolve().parents[3] / "data" / "name-index-egypt.json.gz"
    try:
        opener = gzip.open if str(p).endswith(".gz") else open
        with opener(p, "rt", encoding="utf-8") as fh:
            _CACHE = json.load(fh)
    except Exception:
        _CACHE = {}
    return _CACHE

def _norm(s):
    s = (s or "").lower()
    for a, b in [("أ","ا"),("إ","ا"),("آ","ا"),("ة","ه"),("ى","ي"),("ؤ","و"),("ئ","ي")]:
        s = s.replace(a, b)
    s = re.sub(r"[\u064B-\u0652]", "", s)
    return re.sub(r"[^a-z0-9\u0600-\u06FF]+", "", s)

# Common Arabic spellings -> English brand/ingredient (index arabic_name
# coverage is partial, so map the famous ones explicitly).
AR_ALIASES = {
 "اوجمنتين":"augmentin","اوغمنتين":"augmentin","بانادول":"panadol",
 "انتينال":"antinal","كونجستال":"congestal","سيتال":"cetal",
 "بروفين":"brufen","فولتارين":"voltaren","كاتافلام":"cataflam",
 "زيثروماكس":"zithromax","ازيثروميسين":"azithromycin",
 "اموكسيسيلين":"amoxicillin","باراسيتامول":"paracetamol",
 "ايبوبروفين":"ibuprofen","سيتريزين":"cetirizine","زيرتك":"zyrtec",
 "كلاريتين":"claritin","لوراتادين":"loratadine","اوميبرازول":"omeprazole",
 "نيكسيوم":"nexium","كونكور":"concor","لازيكس":"lasix",
 "جلوكوفاج":"glucophage","ميتفورمين":"metformin","اسبرين":"aspirin",
 "ديكلوفيناك":"diclofenac","موتيليوم":"motilium","زوفران":"zofran",
 "فلاجيل":"flagyl","ميترونيدازول":"metronidazole","سيبروفلوكساسين":"ciprofloxacin",
 "ليفوثيروكسين":"levothyroxine","التروكسين":"eltroxin","فنتولين":"ventolin",
 "سالبيوتامول":"salbutamol","بريدنيزولون":"prednisolone","ديكساميثازون":"dexamethasone",
 "سيفترياكسون":"ceftriaxone","كلافوران":"claforan","يوناسين":"unasyn",
 "هايبيوتيك":"hibiotic","كيورام":"curam","ميجاموكس":"megamox",
 "تافانيك":"tavanic","ليفوفلوكساسين":"levofloxacin","كلاريثروميسين":"clarithromycin",
 "كلاسيد":"klacid","دولوكسيتين":"duloxetine","سيمبالتا":"cymbalta",
 "بريجابالين":"pregabalin","ليريكا":"lyrica","جابابنتين":"gabapentin",
 "كونفنتين":"conventin","ميلجا":"milga","نيوريماكس":"neurimax",
 "موفليكس":"movelex","كاربالتا":"karbalta","اريثريكس":"arythrex",
 "سيليبريكس":"celebrex","سيليكوكسيب":"celecoxib","فاموتيدين":"famotidine",
 "انتودين":"antodine","مالوكس":"maalox","جافيسكون":"gaviscon",
 "سميكتا":"smecta","نانازوكسيد":"nanazoxid","دومبيريدون":"domperidone",
 "اوندانسيترون":"ondansetron","لاكتيولوز":"lactulose","دوفالاك":"duphalac",
}

def search(q, limit=20, lite=False, _fuzzy=False):
    q = (q or "").strip()
    if len(q) < 2:
        return {"results": []}
    idx = _index()
    nq = _norm(q)
    if nq in AR_ALIASES:
        q = AR_ALIASES[nq]; nq = _norm(q)
    global _PRE
    try: pre=_PRE
    except NameError:
        pre=[]
        for key,e in idx.items():
            if isinstance(e,dict):
                name=e.get("display_name") or key
                pre.append((key,e,name,_norm(key),_norm(name),e.get("arabic_name") or "",
                            [_norm(i) for i in (e.get("ingredients") or [])]))
        _PRE=pre
    scored = []
    for key, e, name, nk, nn, arabic, ning in pre:
        ings = e.get("ingredients") or []
        score = 0
        if nk == nq or nn == nq: score = 100
        elif nk.startswith(nq) or nn.startswith(nq): score = 80
        elif nq in nk or nq in nn: score = 60
        elif nq and nq in _norm(arabic): score = 70
        elif any(nq in i for i in ning): score = 40
        elif _fuzzy and len(nq)>=3:
            # Fuzzy: user may not remember all letters / spelling.
            first=_norm(name.split()[0]) if name.split() else ""
            ratio=difflib.SequenceMatcher(None,nq,first).ratio()
            if ratio>=0.62: score=int(30*ratio)
        if score:
            # Common dose-calculator drugs first in suggestions.
            if any(k in i for i in ning for k in
                   ("paracetamol","ibuprofen","amoxicillin","cetirizine","omeprazole")):
                score+=15
            scored.append((score, name, key, e))
    if not _fuzzy and len(scored)<6:
        return search(q, limit, lite, _fuzzy=True)
    scored.sort(key=lambda t: (-t[0], len(t[1]), t[1].lower()))
    # Dedupe pack-size variants: one result per base brand (first two words).
    seen=set(); deduped=[]
    for item in scored:
        base=" ".join(item[1].lower().split()[:2])
        if base in seen: continue
        seen.add(base); deduped.append(item)
    scored=deduped
    out = []
    for score, name, key, e in scored[:limit]:
        ings = [i for i in (e.get("ingredients") or [])][:4]
        alts = []
        if ings and not lite:
            main = _norm(ings[0])
            for k2, e2 in idx.items():
                if k2 == key or not isinstance(e2, dict):
                    continue
                if any(_norm(i) == main for i in (e2.get("ingredients") or [])):
                    alts.append(e2.get("display_name") or k2)
                    if len(alts) >= 6:
                        break
        out.append({
            "name": name, "arabic_name": e.get("arabic_name"),
            "forms": (e.get("forms") or [])[:6],
            "strengths": (e.get("strengths") or [])[:8],
            "ingredients": ings, "company": e.get("company"),
            "classification": e.get("classification"),
            "alternatives": sorted(set(alts)),
            "pregnancy_info": __import__("pharma_vision.app.pregnancy",fromlist=["info"]).info(ings),
        })
    return {"results": out, "total_indexed": len(idx)}

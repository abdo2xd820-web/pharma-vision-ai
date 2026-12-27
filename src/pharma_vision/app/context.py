"""Prescription-context intelligence (marvin 2026-12-16): a neurology
prescription's unclear line is a neurology drug, not a hemorrhoid one.
Infer specialty from the strong lines, then nudge ambiguous candidates
toward that specialty. Context bonus capped 0.05, penalty capped 0.05;
ink evidence always dominates, never confirms."""
SPECIALTIES = {
 "مخ وأعصاب": ["pregabalin","gabapentin","levetiracetam","carbamazepine","valpro","lamotrigine","topiramate","clonazepam","diazepam","alprazolam","sertraline","escitalopram","fluoxetine","paroxetine","venlafaxine","duloxetine","amitriptyline","mirtazapine","quetiapine","olanzapine","risperidone","haloperidol","donepezil","memantine","levodopa","pramipexole","sumatriptan","rizatriptan","conventin","lyrica","tegretol","depakine","cipralex","zoloft","prozac","effexor","cymbalta","seroquel","zyprexa","risperdal","aricept","sinemet","imigran","amitript"],
 "قلب وضغط": ["amlodipine","losartan","valsartan","irbesartan","olmesartan","telmisartan","enalapril","ramipril","lisinopril","perindopril","bisoprolol","metoprolol","atenolol","carvedilol","nebivolol","furosemide","hydrochlorothiazide","spironolactone","atorvastatin","rosuvastatin","simvastatin","clopidogrel","aspirin","warfarin","apixaban","rivaroxaban","digoxin","amiodarone","nitroglycerin","isosorbide","coversyl","concor","norvasc","diovan","micardis","plavix","lipitor","crestor","lasix","aldactone","eliquis","xarelto"],
 "سكر": ["metformin","glimepiride","gliclazide","sitagliptin","vildagliptin","empagliflozin","dapagliflozin","insulin","glargine","aspart","januvia","galvus","jardiance","forxiga","amaryl","diamicron","glucophage","lantus","novorapid","janumet"],
 "جهاز هضمي": ["omeprazole","esomeprazole","pantoprazole","lansoprazole","rabeprazole","domperidone","metoclopramide","ondansetron","lactulose","bisacodyl","mesalazine","sucralfate","nexium","controloc","motilium","primperan","zofran","duphalac","pentasa","gaviscon","antinal","streptoquin","nifuroxazide"],
 "مضاد حيوي": ["amoxicillin","clavulan","azithromycin","clarithromycin","ciprofloxacin","levofloxacin","moxifloxacin","cefixime","ceftriaxone","cefuroxime","cephalexin","metronidazole","doxycycline","augmentin","zithromax","klacid","cipro","tavanic","suprax","flagyl","vibramycin","curam","hibiotic"],
 "نسا": ["progesterone","dydrogesterone","estradiol","clomiphene","letrozole","metronidazole vaginal","clotrimazole","miconazole","duphaston","utrogestan","cyclogest","candicure","gynera","yasmin","diane","prenatin","folic"],
 "عظام ومسكنات": ["diclofenac","ibuprofen","ketoprofen","meloxicam","celecoxib","etoricoxib","paracetamol","tramadol","voltaren","cataflam","brufen","mobic","celebrex","arcoxia","panadol","adol","ketolac","declophen"],
 "صدر وحساسية": ["salbutamol","formoterol","budesonide","fluticasone","montelukast","cetirizine","loratadine","fexofenadine","levocetirizine","ventolin","symbicort","seretide","singulair","zyrtec","claritine","telfast","xyzall","theophylline","ipratropium"],
 "جلدية": ["hydrocortisone","betamethasone cream","mometasone","tacrolimus","isotretinoin","adapalene","benzoyl","fusidic","mupirocin","fucidin","bactroban","differin","roaccutane","elocon","dermovate"],
 "بواسير وشرج": ["daflon","diosmin","hesperidin","proctosedyl","procto","scheriproct","faktu","hemoclin","lidocaine gel","gtn ointment","nifedipine ointment"],
 "عيون": ["timolol eye","latanoprost","dorzolamide","brimonidine","ciprofloxacin eye","tobramycin eye","dexamethasone eye","xalatan","cosopt","alphagan","vigamox","tobrex","maxitrol"],
 "كلى ومسالك": ["tamsulosin","alfuzosin","silodosin","finasteride","dutasteride","solifenacin","mirabegron","nitrofurantoin","fosfomycin","omnic","xatral","proscar","avodart","vesicare","betmiga","monuril","rowachol","rowatinex","uralyt","proximol"],
}
def _match(name, stems):
    n = (name or "").lower()
    return any(s in n for s in stems)
def infer_specialty(items):
    votes = {}
    for it in items:
        cands = it.get("candidates") or []
        if not cands or cands[0].get("score", 0) < 0.8:
            continue
        for spec, stems in SPECIALTIES.items():
            if _match(cands[0]["name"], stems) or _match(cands[0].get("ingredient"), stems):
                votes[spec] = votes.get(spec, 0) + 1
    if not votes:
        return None, votes
    top = max(votes, key=votes.get)
    return (top if votes[top] >= 2 else None), votes
def apply_context(items):
    spec, votes = infer_specialty(items)
    if not spec:
        return {"specialty": None, "votes": votes}
    for it in items:
        for c in it.get("candidates") or []:
            if (c.get("evidence") or {}).get("pharmacist_alias"):
                continue  # taught correction: context never demotes it
            name = c["name"]; ing = c.get("ingredient")
            if _match(name, SPECIALTIES[spec]) or _match(ing, SPECIALTIES[spec]):
                c["score"] = round(min(1.0, c["score"] + 0.05), 4)
                c.setdefault("evidence", {})["context_specialty"] = spec
            else:
                for other, stems in SPECIALTIES.items():
                    if other != spec and (_match(name, stems) or _match(ing, stems)):
                        c["score"] = round(max(0.0, c["score"] - 0.05), 4)
                        c.setdefault("evidence", {})["context_mismatch"] = other
                        break
        cands = it.get("candidates") or []
        pinned = [c for c in cands
                  if (c.get("evidence") or {}).get("pharmacist_alias")]
        rest = sorted((c for c in cands if c not in pinned),
                      key=lambda c: -c["score"])
        it["candidates"] = pinned + rest
    return {"specialty": spec, "votes": votes}

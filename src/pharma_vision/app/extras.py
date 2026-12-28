"""Interactions, renal, IV fluids, allergy, child contraindications. Curated."""
PAIRS={
 frozenset(["warfarin","ibuprofen"]):("خطر","يزيد خطر النزيف"),
 frozenset(["warfarin","diclofenac"]):("خطر","يزيد خطر النزيف"),
 frozenset(["warfarin","aspirin"]):("خطر","يزيد خطر النزيف إلا بوصفة مقصودة"),
 frozenset(["paracetamol","warfarin"]):("حذر","جرعات عالية منتظمة قد ترفع INR"),
 frozenset(["ibuprofen","aspirin"]):("حذر","يقلل حماية الأسبرين للقلب ويزيد تهيج المعدة"),
 frozenset(["omeprazole","clopidogrel"]):("حذر","قد يقلل فعالية كلوبيدوجريل"),
 frozenset(["metronidazole","alcohol"]):("خطر","تفاعل شديد مع الكحول"),
 frozenset(["amoxicillin","methotrexate"]):("خطر","قد يرفع سمية الميثوتركسات"),
 frozenset(["cetirizine","alcohol"]):("حذر","يزيد النعاس"),
 frozenset(["duloxetine","tramadol"]):("خطر","خطر متلازمة السيروتونين"),
 frozenset(["clarithromycin","atorvastatin"]):("خطر","يرفع مستوى الستاتين وخطر تلف العضلات"),
 frozenset(["azithromycin","ondansetron"]):("حذر","كلاهما قد يطيل QT"),
 frozenset(["metformin","alcohol"]):("حذر","خطر حماض لاكتيكي مع الإفراط"),
 frozenset(["amlodipine","simvastatin"]):("حذر","حد أقصى لجرعة سيمفاستاتين مع أملوديبين"),
 frozenset(["pregabalin","tramadol"]):("حذر","يزيد النعاس وتثبيط التنفس"),
 frozenset(["celecoxib","warfarin"]):("خطر","يزيد خطر النزيف"),
 frozenset(["diclofenac","aspirin"]):("حذر","تهيج معدة ونزيف"),
 frozenset(["omeprazole","iron"]):("حذر","يقلل امتصاص الحديد"),
 frozenset(["ciprofloxacin","iron"]):("حذر","يقلل امتصاص المضاد الحيوي"),
 frozenset(["levothyroxine","iron"]):("حذر","يقلل امتصاص الليفوثيروكسين — افصل 4 ساعات"),
 frozenset(["levothyroxine","omeprazole"]):("حذر","قد يقلل امتصاص الليفوثيروكسين"),
 frozenset(["warfarin","metronidazole"]):("خطر","يرفع INR وخطر النزيف"),
 frozenset(["sildenafil","nitroglycerin"]):("خطر","هبوط ضغط شديد — ممنوع الجمع"),
 frozenset(["tramadol","duloxetine"]):("خطر","خطر متلازمة السيروتونين وتشنجات"),
 frozenset(["ibuprofen","lisinopril"]):("حذر","قد يضعف تأثير دواء الضغط ويؤذي الكلى"),
 frozenset(["diclofenac","lisinopril"]):("حذر","قد يضعف تأثير دواء الضغط ويؤذي الكلى"),
 frozenset(["paracetamol","alcohol"]):("حذر","خطر على الكبد مع الإفراط"),
 frozenset(["azithromycin","warfarin"]):("حذر","قد يرفع INR"),
 frozenset(["domperidone","ketoconazole"]):("خطر","يرفع مستوى دومبيريدون وخطر القلب"),
 frozenset(["ondansetron","tramadol"]):("حذر","يقلل فعالية الترامادول وخطر سيروتونين"),
}
def interaction(a,b):
    key=frozenset([a.strip().lower(),b.strip().lower()])
    if key in PAIRS:
        level,note=PAIRS[key]
        return {"level":level,"note":note,"review":"راجع قبل الاستخدام."}
    return {"level":"غير معروف","note":"لا يوجد تفاعل معروف في قائمتنا المرجعية — ده مش معناه إنه آمن، راجع مصدر تفاعلات كامل.","review":"راجع قبل الاستخدام."}
def crcl(age,weight,scr,female=False):
    if min(age,weight,scr)<=0: return {"error":"دخل قيم صحيحة"}
    v=((140-age)*weight)/(72*scr)
    if female: v*=0.85
    stage="طبيعي" if v>=90 else "خفيف" if v>=60 else "متوسط — راجع جرعات الأدوية" if v>=30 else "شديد — تعديل جرعات ضروري" if v>=15 else "فشل كلوي"
    return {"crcl":round(v,1),"stage":stage,"review":"راجع جرعات كل دوا حسب CrCl قبل الاستخدام."}
def iv_maintenance(weight):
    if weight<=0: return {"error":"دخل الوزن"}
    if weight<=10: ml=weight*100
    elif weight<=20: ml=1000+(weight-10)*50
    else: ml=1500+(weight-20)*20
    return {"ml_per_day":round(ml),"ml_per_hour":round(ml/24,1),
            "note":"Holliday-Segar — سوائل صيانة، راجع الحالة والتحاليل."}
ALLERGY={"penicillin":["amoxicillin","ampicillin","augmentin","penicillin"],
"sulfa":["sulfamethoxazole","septrin"],"aspirin":["aspirin","ibuprofen","diclofenac","ketorolac"]}
def allergy(allergen,drug):
    fam=ALLERGY.get(allergen.strip().lower(),[])
    hit=any(f in drug.strip().lower() for f in fam)
    return {"warning":hit,"note":"⚠️ الدوا من عيلة الحساسية — متصرفش وراجع الطبيب" if hit else "مش من عيلة الحساسية المعروفة عندنا — اسأل المريض برضو."}
CHILD=[("aspirin",16,"خطر متلازمة راي"),("tetracycline",8,"يؤثر على الأسنان والعظام"),
("doxycycline",8,"يؤثر على الأسنان"),("codeine",12,"خطر تثبيط التنفس"),
("tramadol",12,"خطر تثبيط التنفس"),("metoclopramide",1,"آثار عصبية"),
("ibuprofen",0.25,"أقل من 3 شهور بمراجعة الطبيب")]
def child_check(drug,age_years):
    for name,min_age,why in CHILD:
        if name in drug.strip().lower() and age_years<min_age:
            return {"contraindicated":True,"note":f"⚠️ ممنوع/حذر تحت {min_age} سنة: {why}"}
    return {"contraindicated":False,"note":"لا يوجد منع معروف في قائمتنا — راجع جرعة السن."}

ORGAN={
"ibuprofen":("غير مناسب غالبًا","حذر شديد","مسكنات NSAIDs تضر الكلى والكبد عند الجرعات العالية"),
"diclofenac":("غير مناسب غالبًا","حذر","NSAID — راجع وظائف الكلى والكبد"),
"paracetamol":("مناسب بحذر","حذر — أقل جرعة","الكبد هو الخطر الأساسي عند زيادة الجرعة"),
"amoxicillin":("مناسب مع تعديل جرعة","مناسب غالبًا","عدل الجرعة حسب CrCl"),
"metformin":("غير مناسب عند CrCl منخفض","حذر","خطر حماض لاكتيكي"),
"omeprazole":("مناسب غالبًا","حذر في القصور الشديد",""),
"cetirizine":("مناسب مع تعديل جرعة","حذر","قلل الجرعة في قصور الكلى"),
"celecoxib":("غير مناسب غالبًا","حذر","NSAID — راجع الكلى والكبد"),
}
def organ(drug):
    d=drug.strip().lower()
    for k,(kidney,liver,note) in ORGAN.items():
        if k in d:
            return {"kidney":"الكلى: "+kidney,"liver":"الكبد: "+liver,"note":note,"review":"راجع قبل الاستخدام."}
    return {"note":"لا توجد ملاحظة كلى/كبد معروفة في قائمتنا — راجع نشرة الدوا.","review":"راجع قبل الاستخدام."}

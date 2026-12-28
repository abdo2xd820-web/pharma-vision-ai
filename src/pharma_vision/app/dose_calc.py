"""Pediatric dose calculator: small verified set, hard caps, review note.

Ranges are standard pediatric references (BNFC-style). The user is a
doctor/pharmacist; every result carries a review-before-use note.
Unknown drugs are refused, never guessed.
"""
DRUGS = {
 "paracetamol": {"label":"Paracetamol (باراسيتامول)","per_dose_mg_kg":(10,15),
   "interval":"كل 4-6 ساعات","max_day_mg_kg":60,"max_day_mg":4000,"min_age_months":1,
   "note":"الحد الأقصى 4 جرعات في اليوم"},
 "ibuprofen": {"label":"Ibuprofen (إيبوبروفين)","per_dose_mg_kg":(5,10),
   "interval":"كل 6-8 ساعات","max_day_mg_kg":40,"max_day_mg":2400,"min_age_months":3,
   "note":"مع الأكل، وتجنبه مع الجفاف أو مشاكل الكلى"},
 "amoxicillin": {"label":"Amoxicillin (أموكسيسيلين)","per_day_mg_kg":(40,50),
   "doses_per_day":3,"interval":"مقسمة كل 8 ساعات","max_day_mg":3000,"min_age_months":1,
   "note":"الجرعة العالية 80-90 مجم/كجم/يوم لحالات معينة بقرار الطبيب"},
 "cetirizine": {"label":"Cetirizine (سيتريزين)","fixed_by_age":[(6,24,2.5),(24,72,2.5),(72,999,5)],
   "interval":"مرة يوميًا (2-5 سنوات ممكن مرتين)","min_age_months":6,
   "note":"جرعة ثابتة بالسن مش بالوزن"},
 "azithromycin": {"label":"Azithromycin (أزيثروميسين)","per_dose_mg_kg":(10,10),
   "interval":"مرة يوميًا لمدة 3 أيام","max_day_mg_kg":10,"max_day_mg":500,"min_age_months":6,
   "note":"أول يوم ممكن جرعة مضاعفة في بروتوكولات معينة بقرار الطبيب"},
 "metronidazole": {"label":"Metronidazole (ميترونيدازول)","per_day_mg_kg":(20,30),
   "doses_per_day":3,"interval":"مقسمة كل 8 ساعات","max_day_mg":2000,"min_age_months":1,
   "note":"للطفيليات/البكتيريا اللاهوائية حسب التشخيص"},
 "domperidone": {"label":"Domperidone (دومبيريدون)","per_dose_mg_kg":(0.25,0.25),
   "interval":"قبل الأكل بحد أقصى 3 مرات يوميًا","max_day_mg_kg":0.75,"max_day_mg":30,"min_age_months":12,
   "note":"أقصر مدة ممكنة، حذر مع مشاكل القلب"},
 "ondansetron": {"label":"Ondansetron (أوندانسيترون)","per_dose_mg_kg":(0.15,0.15),
   "interval":"كل 8 ساعات عند الحاجة","max_day_mg_kg":0.45,"max_day_mg":16,"min_age_months":6,
   "note":"للقيء، حذر مع إطالة QT"},
 "loratadine": {"label":"Loratadine (لوراتادين)","fixed_by_age":[(24,72,5),(72,999,10)],
   "interval":"مرة يوميًا","min_age_months":24,
   "note":"جرعة ثابتة بالسن"},
 "prednisolone": {"label":"Prednisolone (بريدنيزولون)","per_dose_mg_kg":(1,2),
   "interval":"مرة صباحًا حسب الحالة","max_day_mg_kg":2,"max_day_mg":60,"min_age_months":1,
   "note":"كورتيزون — بقرار الطبيب فقط وتقليل تدريجي لو طالت المدة"},
 "salbutamol": {"label":"Salbutamol (سالبيوتامول)","per_dose_mg_kg":(0.1,0.15),
   "interval":"كل 6-8 ساعات عند الحاجة","max_day_mg_kg":0.6,"max_day_mg":16,"min_age_months":24,
   "note":"ممكن يسبب رعشة وسرعة ضربات قلب"},
 "diclofenac": {"label":"Diclofenac (ديكلوفيناك)","per_day_mg_kg":(2,3),
   "doses_per_day":3,"interval":"مقسمة مع الأكل","max_day_mg":150,"min_age_months":12,
   "note":"حذر مع المعدة والكلى والجفاف"},
}
def calculate(drug, weight_kg, age_months=None, conc_mg_per_ml=None):
    d = DRUGS.get((drug or "").lower())
    if not d:
        return {"error":"الدوا ده مش في الحاسبة لسه، مش هنخمن جرعته."}
    try:
        w = float(weight_kg)
    except Exception:
        return {"error":"دخل الوزن بالكيلو."}
    if w <= 0 or w > 120:
        return {"error":"الوزن مش منطقي."}
    if age_months is None or float(age_months) <= 0:
        return {"error":"دخل السن سنة وشهر ويوم الأول عشان نتأكد إنه مناسب."}
    if float(age_months) > 216:
        return {"error":"السن ده مش أطفال، استخدم جرعات الكبار."}
    if d.get("min_age_months") and float(age_months) < d["min_age_months"]:
        return {"error":f"⚠️ مش مناسب للسن ده: الدوا ده مش موصى بيه تحت {d['min_age_months']} شهر. مش هنعرض جرعة، راجع الطبيب."}
    out = {"drug":d["label"],"interval":d["interval"],"note":d.get("note"),
           "review":"ترشيح للحساب — راجعه قبل الاستخدام."}
    if "per_dose_mg_kg" in d:
        lo,hi = d["per_dose_mg_kg"]
        out["dose_mg"] = [round(lo*w), round(hi*w)]
        out["max_day_mg"] = min(round(d["max_day_mg_kg"]*w), d["max_day_mg"])
    elif "per_day_mg_kg" in d:
        lo,hi = d["per_day_mg_kg"]; n = d["doses_per_day"]
        out["dose_mg"] = [round(lo*w/n), round(hi*w/n)]
        out["max_day_mg"] = min(round(hi*w), d["max_day_mg"])
        out["doses_per_day"] = n
    elif "fixed_by_age" in d:
        if age_months is None:
            return {"error":"الدوا ده جرعته بالسن، دخل السن بالشهور."}
        a=float(age_months)
        for lo_m,hi_m,mg in d["fixed_by_age"]:
            if lo_m <= a < hi_m:
                out["dose_mg"]=[mg,mg]; break
    if age_months is not None:
        ew=expected_weight(age_months)
        if ew: out["expected_weight"]=ew
    if conc_mg_per_ml:
        try:
            c=float(conc_mg_per_ml)
            if c>0 and "dose_mg" in out:
                out["dose_ml"]=[round(out["dose_mg"][0]/c,1),round(out["dose_mg"][1]/c,1)]
        except Exception:
            pass
    return out

ADULTS = {
 "paracetamol": {"label":"Paracetamol (باراسيتامول)","dose":"500-1000 مجم كل 4-6 ساعات","max":"الحد الأقصى 4000 مجم/يوم"},
 "ibuprofen": {"label":"Ibuprofen (إيبوبروفين)","dose":"200-400 مجم كل 6-8 ساعات مع الأكل","max":"الحد الأقصى بدون وصفة 1200 مجم/يوم"},
 "amoxicillin": {"label":"Amoxicillin (أموكسيسيلين)","dose":"500 مجم كل 8 ساعات أو 875 مجم كل 12 ساعة حسب الحالة","max":"بقرار الطبيب حسب العدوى ووظائف الكلى"},
 "cetirizine": {"label":"Cetirizine (سيتريزين)","dose":"10 مجم مرة يوميًا","max":"تقليل الجرعة مع مشاكل الكلى"},
 "omeprazole": {"label":"Omeprazole (أوميبرازول)","dose":"20 مجم مرة يوميًا قبل الأكل","max":"لفترة محددة بقرار الطبيب"},
 "azithromycin": {"label":"Azithromycin (أزيثروميسين)","dose":"500 مجم مرة يوميًا 3 أيام (حسب الحالة)","max":"حذر مع القلب والكبد"},
 "metronidazole": {"label":"Metronidazole (ميترونيدازول)","dose":"500 مجم كل 8 ساعات حسب الحالة","max":"ممنوع الكحول أثناء وبعد 48 ساعة"},
 "diclofenac": {"label":"Diclofenac (ديكلوفيناك)","dose":"50 مجم كل 8 ساعات مع الأكل","max":"الحد الأقصى 150 مجم/يوم، أقصر مدة"},
 "loratadine": {"label":"Loratadine (لوراتادين)","dose":"10 مجم مرة يوميًا","max":"حذر مع مشاكل الكبد الشديدة"},
 "domperidone": {"label":"Domperidone (دومبيريدون)","dose":"10 مجم قبل الأكل بحد أقصى 3 مرات يوميًا","max":"الحد الأقصى 30 مجم/يوم وأقصر مدة"},
 "ondansetron": {"label":"Ondansetron (أوندانسيترون)","dose":"4-8 مجم كل 8 ساعات عند الحاجة","max":"حذر مع إطالة QT"},
 "famotidine": {"label":"Famotidine (فاموتيدين)","dose":"20 مجم مرة أو مرتين يوميًا","max":"تقليل الجرعة مع مشاكل الكلى"},
 "metformin": {"label":"Metformin (ميتفورمين)","dose":"يبدأ 500 مجم مع الأكل ويتزود تدريجيًا بقرار الطبيب","max":"مراجعة وظائف الكلى دوريًا"},
 "amlodipine": {"label":"Amlodipine (أملوديبين)","dose":"5 مجم مرة يوميًا، ممكن 10 مجم بقرار الطبيب","max":"متابعة الضغط وتورم الكاحل"},
 "atorvastatin": {"label":"Atorvastatin (أتورفاستاتين)","dose":"10-20 مجم مرة يوميًا مساءً غالبًا","max":"حذر مع مشاكل الكبد وآلام العضلات"},
 "aspirin": {"label":"Aspirin (أسبرين)","dose":"حسب الغرض بقرار الطبيب (75 مجم للوقاية القلبية غالبًا)","max":"حذر مع المعدة والنزيف"},
 "celecoxib": {"label":"Celecoxib (سيليكوكسيب)","dose":"200 مجم مرة أو مقسمة مرتين يوميًا مع الأكل","max":"أقل جرعة وأقصر مدة، حذر قلب وكلى"},
 "duloxetine": {"label":"Duloxetine (دولوكسيتين)","dose":"30-60 مجم مرة يوميًا بقرار الطبيب","max":"عدم الإيقاف المفاجئ"},
 "pregabalin": {"label":"Pregabalin (بريجابالين)","dose":"يبدأ 75 مجم مرتين يوميًا ويتزود بقرار الطبيب","max":"تقليل الجرعة مع مشاكل الكلى، عدم الإيقاف المفاجئ"},
}
def calculate_adult(drug):
    d=ADULTS.get((drug or "").lower())
    if not d: return {"error":"الدوا ده مش في حاسبة الكبار لسه."}
    return {"drug":d["label"],"dose_text":d["dose"],"max_text":d["max"],
            "review":"ترشيح للطبيب/الصيدلي — راجعه قبل الاستخدام."}

# WHO median weight-for-age (kg), boys/girls averaged, approx.
_WHO=[(0,3.3),(1,4.4),(2,5.6),(3,6.4),(4,7.0),(5,7.5),(6,7.9),(9,8.9),
(12,9.5),(18,10.9),(24,12.0),(36,14.3),(48,16.3),(60,18.3),(72,20.5),
(84,22.9),(96,25.6),(108,28.7),(120,32.2),(132,36.3),(144,40.8),
(156,45.5),(168,50.0),(180,54.0),(192,57.5),(204,60.5),(216,63.0)]
def expected_weight(age_months):
    try: a=float(age_months)
    except Exception: return None
    if a<0 or a>216: return None
    for (a1,w1),(a2,w2) in zip(_WHO,_WHO[1:]):
        if a1<=a<=a2:
            w=w1+(w2-w1)*(a-a1)/(a2-a1)
            return {"expected_kg":round(w,1),
                    "healthy_range_kg":[round(w*0.85,1),round(w*1.15,1)],
                    "note":"وزن متوسط تقريبي حسب منظمة الصحة العالمية، بيختلف حسب الطول والجنس."}
    return None

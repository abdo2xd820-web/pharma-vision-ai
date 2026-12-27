"""Server-side provider calls using env keys (Railway Variables)."""
import base64, json, os, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor, wait
PROMPT=("You are an expert pharmacist reading an Egyptian handwritten prescription. "
        "Doctors write fast: letters merge, i dots and t crosses drift, capitals look like "
        "lowercase. Read each drug line letter by letter from the ink only. Common Egyptian "
        "patterns: -dal, -zin, -mab, -tin, -lol, -pril, -sartan, -lex, -rex, -mix, -mex, -max endings; letters with descenders (y, g, j, p) drop far below the line and are easy to miss; the written strength must fit the brand: if 200 is written, do not name a brand that has no 200 strength; count the drug lines first, then read that many lines, no more, no fewer; Mornidal, Iverzine, "
        "Juliea are real examples of how ink maps to brands. First decide the specialty from the whole prescription and let it guide unclear lines: an unclear drug in a neurology prescription is a neurology drug, never a hemorrhoid one. Use the clinical context silently, "
        "never output it. Output ONLY drug lines, one per line, in EXACT top-to-bottom order as written on the prescription, with form and strength if "
        "visible. No specialty, no analysis, no headings, no explanations. Never invent "
        "unsupported letters; mark uncertain with ?. Never substitute a famous brand (Lyrica, Augmentin, Antinal, Neurimax) unless every letter is visible; these four are the most common false substitutions for unclear supplement lines ending in -mix/-mex, so for such a line transcribe the letters you see instead of naming a famous brand. If no drug is visible output nothing.")
def _call(url, key, payload):
    req=urllib.request.Request(url,data=json.dumps(payload).encode(),
        headers={"Content-Type":"application/json","User-Agent":"Mozilla/5.0",
                 "Authorization":f"Bearer {key}"},method="POST")
    with urllib.request.urlopen(req,timeout=30) as r:
        return json.loads(r.read())
def _lines(text):
    return [l.strip("-•0123456789. ") for l in text.splitlines() if l.strip()]
def _enhance(image: bytes) -> bytes:
    """Mild contrast/sharpen/upscale so merged ink separates for the
    vision models. Falls back to the original bytes on any failure."""
    try:
        import io
        from PIL import Image, ImageEnhance, ImageFilter, ImageOps
        img = Image.open(io.BytesIO(image)).convert("RGB")
        if img.width < 1400:
            img = img.resize((1400, int(img.height * 1400 / img.width)),
                             Image.LANCZOS)
        img.thumbnail((1800, 1800), Image.LANCZOS)
        img = ImageOps.autocontrast(img, cutoff=1)
        img = ImageEnhance.Sharpness(img).enhance(1.6)
        img = img.filter(ImageFilter.UnsharpMask(radius=2, percent=80))
        out = io.BytesIO(); img.save(out, "JPEG", quality=88)
        return out.getvalue()
    except Exception:
        return image
def fetch_readings(image: bytes) -> list:
    b64=base64.b64encode(image).decode()  # enhancement A/B worsened raw readings 2026-12-27, disabled
    msg=[{"role":"user","content":[{"type":"text","text":PROMPT},
        {"type":"image_url","image_url":{"url":f"data:image/jpeg;base64,{b64}"}}]}]
    jobs=[]
    if (os.environ.get("GEMINI_API_KEY") or os.environ.get("gemini")):
        jobs.append(("gemini_free","https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
                     (os.environ.get("GEMINI_API_KEY") or os.environ.get("gemini")),{"model":"gemini-3.5-flash-lite","messages":msg,"temperature":0}))
    if (os.environ.get("GEMINI_API_KEY") or os.environ.get("gemini")):
        # Free second primary (OpenAI quota is $0): a different Gemini
        # model gives an independent vote without paid credits.
        jobs.append(("gemini_flash","https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
                     (os.environ.get("GEMINI_API_KEY") or os.environ.get("gemini")),{"model":"gemini-3.5-flash","messages":msg,"temperature":0}))
    _oa = next((os.environ[k] for k in
                ("openaii", "OPENAI_API_KEY", "openai", "Openai", "OPENAI")
                if os.environ.get(k)), None)
    if _oa:
        jobs.append(("openai_gpt","https://api.openai.com/v1/chat/completions",
                     _oa,{"model":"gpt-4o-mini","messages":msg,"temperature":0}))
    def run(job):
        name,url,key,payload=job
        for attempt in range(2):
            try:
                out=_call(url,key,payload)
                text=(out.get("result") or out)["choices"][0]["message"]["content"]
                return {"provider":name,"lines":_lines(text)}
            except urllib.error.HTTPError as e:
                # Sanitized status only (http_429 etc.), never the body/key.
                if e.code in (429,500,502,503) and attempt==0:
                    time.sleep(4); continue
                return {"provider":name,"lines":[],"error":f"http_{e.code}"}
            except Exception as e:
                if attempt==0:
                    time.sleep(2); continue
                return {"provider":name,"lines":[],"error":type(e).__name__}
    readings=[]
    with ThreadPoolExecutor(max_workers=5) as ex:
        futs=[ex.submit(run,j) for j in jobs]
        done,_=wait(futs,timeout=40)
        for f in done:
            r=f.result()
            if r: readings.append(r)
    # Second Gemini pass only as fallback when a primary came back
    # empty/failed. Running it every time doubled Gemini quota use
    # and tripped rate limits, which returned zero items.
    if (os.environ.get("GEMINI_API_KEY") or os.environ.get("gemini")) and \
            (len(readings)<len(jobs) or any(not r.get("lines") for r in readings)):
        readings.append(run(("gemini_free_pass2",
            "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
            (os.environ.get("GEMINI_API_KEY") or os.environ.get("gemini")),
            {"model":"gemini-3.5-flash-lite","messages":msg,"temperature":0.2})))
    return readings


def read_crop(crop: bytes, prompt: str) -> str:
    """One enlarged hard-line crop -> Gemini text (empty on failure)."""
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("gemini")
    if not key:
        return ""
    b64 = base64.b64encode(crop).decode()
    msg = [{"role": "user", "content": [{"type": "text", "text": prompt},
        {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]}]
    try:
        out = _call("https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
                    key, {"model": "gemini-3.5-flash-lite", "messages": msg, "temperature": 0})
        return out["choices"][0]["message"]["content"]
    except Exception:
        return ""

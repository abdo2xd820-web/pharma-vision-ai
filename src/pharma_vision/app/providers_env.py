"""Server-side provider calls using env keys (Railway Variables)."""
import base64, json, os, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor, wait
PROMPT=("You are an expert pharmacist reading an Egyptian handwritten prescription. "
        "Doctors write fast: letters merge, i dots and t crosses drift, capitals look like "
        "lowercase. Read each drug line letter by letter from the ink only. Common Egyptian "
        "patterns: -dal, -zin, -mab, -tin, -lol, -pril, -sartan endings; Mornidal, Iverzine, "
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
def fetch_readings(image: bytes) -> list:
    b64=base64.b64encode(image).decode()
    msg=[{"role":"user","content":[{"type":"text","text":PROMPT},
        {"type":"image_url","image_url":{"url":f"data:image/jpeg;base64,{b64}"}}]}]
    jobs=[]
    if (os.environ.get("GEMINI_API_KEY") or os.environ.get("gemini")):
        jobs.append(("gemini_free","https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
                     (os.environ.get("GEMINI_API_KEY") or os.environ.get("gemini")),{"model":"gemini-3.5-flash-lite","messages":msg,"temperature":0}))
    if (os.environ.get("OPENAI_API_KEY") or os.environ.get("openai")):
        jobs.append(("openai_gpt","https://api.openai.com/v1/chat/completions",
                     (os.environ.get("OPENAI_API_KEY") or os.environ.get("openai")),{"model":"gpt-4o-mini","messages":msg,"temperature":0}))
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

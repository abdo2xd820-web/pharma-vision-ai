"""Server-side provider calls using env keys (Railway Variables)."""
import base64, json, os, time, urllib.request
from concurrent.futures import ThreadPoolExecutor, wait
PROMPT=("You are an expert pharmacist reading an Egyptian handwritten prescription. "
        "Doctors write fast: letters merge, i dots and t crosses drift, capitals look like "
        "lowercase. Read each drug line letter by letter from the ink only. Common Egyptian "
        "patterns: -dal, -zin, -mab, -tin, -lol, -pril, -sartan endings; Mornidal, Iverzine, "
        "Juliea are real examples of how ink maps to brands. First decide the specialty from the whole prescription and let it guide unclear lines: an unclear drug in a neurology prescription is a neurology drug, never a hemorrhoid one. Use the clinical context silently, "
        "never output it. Output ONLY drug lines, one per line, in EXACT top-to-bottom order as written on the prescription, with form and strength if "
        "visible. No specialty, no analysis, no headings, no explanations. Never invent "
        "unsupported letters; mark uncertain with ?. Never substitute a famous brand (Lyrica, Augmentin) unless every letter is visible. If no drug is visible output nothing.")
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
                     (os.environ.get("GEMINI_API_KEY") or os.environ.get("gemini")),{"model":"gemini-3.5-flash-lite","messages":msg}))
    if (os.environ.get("OPENROUTER_API_KEY") or os.environ.get("router")):
        jobs.append(("openrouter_muse_ember_free","https://openrouter.ai/api/v1/chat/completions",
                     (os.environ.get("OPENROUTER_API_KEY") or os.environ.get("router")),{"model":"meta/muse-ember-1.1:free","messages":msg}))
    if (os.environ.get("GROQ_API_KEY") or os.environ.get("groq")):
        jobs.append(("groq_qwen_free","https://api.groq.com/openai/v1/chat/completions",
                     (os.environ.get("GROQ_API_KEY") or os.environ.get("groq")),{"model":"qwen/qwen3.8-27b","messages":msg}))
    if (os.environ.get("CLOUDFLARE_API_TOKEN") or os.environ.get("cloudflare")) and (os.environ.get("CF_ACCOUNT_ID") or os.environ.get("cloudflareid")):
        jobs.append(("cloudflare_llama_vision_free",
            f"https://api.cloudflare.com/client/v4/accounts/{(os.environ.get('CF_ACCOUNT_ID') or os.environ.get('cloudflareid'))}/ai/run/@cf/meta/llama-3.2-11b-vision-instruct",
            (os.environ.get("CLOUDFLARE_API_TOKEN") or os.environ.get("cloudflare")),{"messages":msg}))
    if (os.environ.get("OPENAI_API_KEY") or os.environ.get("openai")):
        jobs.append(("openai_gpt","https://api.openai.com/v1/chat/completions",
                     (os.environ.get("OPENAI_API_KEY") or os.environ.get("openai")),{"model":"gpt-4o-mini","messages":msg}))
    def run(job):
        name,url,key,payload=job
        try:
            out=_call(url,key,payload)
            text=(out.get("result") or out)["choices"][0]["message"]["content"]
            return {"provider":name,"lines":_lines(text)}
        except Exception as e:
            return {"provider":name,"lines":[],"error":str(e)[:120]}
    # Second Gemini pass: independent re-read, consensus strengthens.
    if (os.environ.get("GEMINI_API_KEY") or os.environ.get("gemini")):
        jobs.append(("gemini_free_pass2","https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
                     (os.environ.get("GEMINI_API_KEY") or os.environ.get("gemini")),
                     {"model":"gemini-3.5-flash-lite","messages":msg,"temperature":0.4}))
    readings=[]
    with ThreadPoolExecutor(max_workers=5) as ex:
        futs=[ex.submit(run,j) for j in jobs]
        done,_=wait(futs,timeout=25)
        for f in done:
            r=f.result()
            if r: readings.append(r)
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
                    key, {"model": "gemini-3.5-flash-lite", "messages": msg})
        return out["choices"][0]["message"]["content"]
    except Exception:
        return ""

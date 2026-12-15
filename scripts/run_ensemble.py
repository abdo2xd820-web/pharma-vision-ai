"""Run free ensemble on an identifier-free crop: Gemini + OpenRouter
Muse Ember + Groq Qwen + Cloudflare Llama Vision -> pharmacist report.
Usage: run_ensemble.py <crop.jpg> [specialty]"""
import base64, json, sys, time, urllib.request
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path
sys.path.insert(0,"/opt/muse/skills/custom-connector-setup/bin")
sys.path.insert(0,str(Path(__file__).parent.parent/"src"))
from dynamic_credentials import add_surrogate_to_request, read_json_response
from pharma_vision.app.pipeline import run_pipeline, pharmacist_report

def call(url, conn, host, payload, ua="Mozilla/5.0"):
    req=urllib.request.Request(url,data=json.dumps(payload).encode(),
        headers={"Content-Type":"application/json","User-Agent":ua},method="POST")
    add_surrogate_to_request(req,conn,allowed_hosts=[host])
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*a): raise RuntimeError("redirect refused")
    opener=urllib.request.build_opener(urllib.request.ProxyHandler(urllib.request.getproxies()),NoRedirect())
    with opener.open(req,timeout=25) as r: return read_json_response(r)

def lines_from(text):
    return [l.strip("-•0123456789. ") for l in text.splitlines() if l.strip()]

def main():
    crop=Path(sys.argv[1]); specialty=sys.argv[2] if len(sys.argv)>2 else ""
    data=crop.read_bytes(); b64=base64.b64encode(data).decode()
    prompt=(f"Transcribe each handwritten drug name in this Egyptian {specialty} prescription crop, "
            "one per line, exactly as written with form if visible. Mark unclear ?.")
    def msg(): return [{"role":"user","content":[
        {"type":"text","text":prompt},
        {"type":"image_url","image_url":{"url":f"data:image/jpeg;base64,{b64}"}}]}]
    readings=[]
    jobs=[
      ("gemini_free","https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
       "custom.gemini","generativelanguage.googleapis.com",{"model":"gemini-3.5-flash-lite","messages":msg()}),
      ("openrouter_muse_ember_free","https://openrouter.ai/api/v1/chat/completions",
       "custom.openrouter","openrouter.ai",{"model":"meta/muse-ember-1.1:free","messages":msg()}),
      ("groq_qwen_free","https://api.groq.com/openai/v1/chat/completions",
       "custom.groq","api.groq.com",{"model":"qwen/qwen3.8-27b","messages":msg()}),
    ]
    import os
    acct=os.environ.get("CF_ACCOUNT_ID","")
    if acct:
        jobs.append(("cloudflare_llama_vision_free",
          f"https://api.cloudflare.com/client/v4/accounts/{acct}/ai/run/@cf/meta/llama-3.2-11b-vision-instruct",
          "custom.cloudflare","api.cloudflare.com",{"messages":msg()}))
    def run_job(job):
        name,url,conn,host,payload=job
        t0=time.time()
        try:
            out=call(url,conn,host,payload,ua="groq-python/0.9.0" if conn=="custom.groq" else "Mozilla/5.0")
            content=(out.get("result") or out)["choices"][0]["message"]["content"]
            lines=lines_from(content)
            print(name,"ok",len(lines),"lines",round(time.time()-t0,1),"s")
            return {"provider":name,"lines":lines,"cost_usd":0}
        except Exception as e:
            print(name,"FAILED",type(e).__name__,str(e)[:120],round(time.time()-t0,1),"s")
            return None
    t_start=time.time()
    ex=ThreadPoolExecutor(max_workers=4)
    futs=[ex.submit(run_job,j) for j in jobs]
    done,_=wait(futs,timeout=20)
    for f in done:
        r=f.result()
        if r: readings.append(r)
    if len(done)<len(futs):
        print("slow providers skipped after 20s:",len(futs)-len(done))
    ex.shutdown(wait=False)
    index=Path(__file__).parent.parent.parent/"drug-data-sources/normalized-typed/name-index.json"
    result=run_pipeline(data,readings,index_path=str(index) if index.exists() else None)
    print(pharmacist_report(result))
    print("elapsed",round(time.time()-t_start,1),"s")
    print("cost",result["total_cost_usd"],"providers",result["providers_used"])
if __name__=="__main__": main()

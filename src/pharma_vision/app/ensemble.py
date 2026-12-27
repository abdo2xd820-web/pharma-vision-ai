"""Free-tier recognition ensemble (Phase 2.6-prep).

Combines independent raw readings; never interprets drugs itself.
Providers: gemini_free (synthetic/consented-nonpatient only),
azure_read_free (500 pages/mo), google_vision_free (1000/mo),
tesseract_local (offline, printed), qwen_local (offline weights).
Real patient prescriptions are refused for free-tier cloud providers
unless paid-tier privacy is confirmed in config.
"""
from __future__ import annotations
from collections import Counter
import re

PROVIDERS = {
 "gemini_free": {"kind":"cloud_free","monthly_free":"rate-limited","arabic_handwriting":"best measured (KITAB CER 0.19 KHATT)","privacy":"free tier may improve products; synthetic only"},
 "azure_read_free": {"kind":"cloud_free","monthly_free":500,"arabic_handwriting":"documented v4.0; weak measured CER","privacy":"confirm terms"},
 "google_vision_free": {"kind":"cloud_free","monthly_free":1000,"arabic_handwriting":"not listed; printed ar","privacy":"confirm terms"},
 "ocr_space_free": {"kind":"cloud_free","monthly_free":"demo key limited","arabic_handwriting":"very weak measured on trial","privacy":"synthetic only"},
 "tesseract_local": {"kind":"local","monthly_free":"unlimited","arabic_handwriting":"printed only, weak","privacy":"offline"},
 "qwen_local": {"kind":"local","monthly_free":"unlimited","arabic_handwriting":"unverified; needs GPU","privacy":"offline"},
 # Checked 2026-12-15: one OpenRouter key, no card, 50 free-model
 # requests/day shared across :free models (20/min). Several distinct
 # vision models behind that one key, so each model is its own provider
 # id below; votes must never count one gateway as one voice.
 "openrouter_nemotron_vl_free": {"kind":"cloud_free","monthly_free":"50 req/day shared :free pool","model":"nvidia/nemotron-3.5-super-vl:free","privacy":"free tier; synthetic/consented-nonpatient only"},
 "openrouter_gemma4_free": {"kind":"cloud_free","monthly_free":"50 req/day shared :free pool","model":"google/gemma-4-31b-it:free","privacy":"free tier; synthetic/consented-nonpatient only"},
 "openrouter_muse_ember_free": {"kind":"cloud_free","monthly_free":"50 req/day shared :free pool","model":"meta/muse-ember-1.1:free","privacy":"free tier; synthetic/consented-nonpatient only"},
 "groq_llama4_scout_free": {"kind":"cloud_free","monthly_free":"free plan rate-limited","model":"meta-llama/llama-4-scout-17b-16e-instruct","privacy":"free tier; synthetic/consented-nonpatient only"},
 "groq_llama4_maverick_free": {"kind":"cloud_free","monthly_free":"free plan rate-limited","model":"meta-llama/llama-4-maverick-17b-128e-instruct","privacy":"free tier; synthetic/consented-nonpatient only"},
 # Mistral Free mode is deliberately NOT registered: current reports
 # conflict on whether direct API/OCR calls work at all in Free mode
 # (402/zero quota) and inputs may train models unless opted out.
}

# OpenAI-compatible free gateways. The key is supplied by the caller at
# runtime from secure storage; it is never stored in this module.
GATEWAYS = {
 "openrouter": "https://openrouter.ai/api/v1/chat/completions",
 "groq": "https://api.groq.com/openai/v1/chat/completions",
}

READING_PROMPT = (
 "Transcribe each handwritten medication line exactly as written, one line "
 "per medication, preserving uncertain letters with ?. Do not interpret, "
 "correct, or invent drug names. Output only the lines."
)

def build_vision_request(gateway, provider, image_b64, *, prompt=READING_PROMPT):
    """Build (url, payload) for a free vision model. No network call."""
    if gateway not in GATEWAYS:
        raise ValueError(f"unknown gateway: {gateway}")
    info = PROVIDERS.get(provider)
    if not info or "model" not in info:
        raise ValueError(f"provider has no registered model: {provider}")
    if not provider.startswith(gateway + "_"):
        raise ValueError(f"provider {provider} is not served by {gateway}")
    payload = {
        "model": info["model"],
        "temperature": 0,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "image_url",
             "image_url": {"url": "data:image/jpeg;base64," + image_b64}},
        ]}],
    }
    return GATEWAYS[gateway], payload

def parse_vision_response(provider, data):
    """Turn an OpenAI-compatible response into a combine_readings entry."""
    try:
        text = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ValueError("unexpected vision response shape") from exc
    lines = [ln.strip(" -*\t") for ln in str(text).splitlines()]
    lines = [ln for ln in lines if ln]
    return {"provider": provider, "lines": lines, "cost_usd": 0}

def read_with_gateway(gateway, provider, image_b64, api_key, *,
                      real_patient=False, paid_privacy_confirmed=False,
                      transport=None):
    """One raw reading from a free gateway.

    Refuses real-patient images on free tiers before any network call.
    `transport(url, payload, api_key) -> dict` is injectable for tests;
    the default uses urllib with redirects left to the stdlib default
    for this fixed https endpoint.
    """
    info = PROVIDERS.get(provider, {})
    if real_patient and info.get("kind") == "cloud_free" \
            and not paid_privacy_confirmed:
        raise PermissionError("free_tier_real_patient_refused")
    url, payload = build_vision_request(gateway, provider, image_b64)
    if transport is None:
        import json as _json
        import urllib.request
        req = urllib.request.Request(
            url, data=_json.dumps(payload).encode(),
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + api_key})
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = _json.loads(resp.read().decode())
    else:
        data = transport(url, payload, api_key)
    return parse_vision_response(provider, data)

FORM_WORDS={"tab","tabs","tablet","cap","caps","capsule","sup","supp","syrup","amp","vial","cream","oint","gel","drops","sachet","r",
 # dose/frequency tokens: marvin 2026-12-20, the same Movelex line arrived as
 # "mebelex odma 1 daily" from one primary and "mevelex" from the other; the
 # dose suffix kept them from merging, so Movelex showed twice and the
 # suffixed spelling matched Bebelac. Strip dose/frequency before merging.
 "mg","gm","g","ml","mcg","iu","daily","od","bd","tds","qid","odma","once","twice","morning","night","x"}
def _norm(s):
    words=re.sub(r"[^a-z0-9 ]","",s.lower()).split()
    return " ".join(w for w in words if w not in FORM_WORDS and not w.isdigit()).strip()
def _variant(s):
    # canonical text keeps strength (conventin 300, augmentin 1 gm) but drops
    # frequency words that wreck retrieval (mebelex odma 1 daily -> mebelex)
    words=re.sub(r"[^a-z0-9 ]","",s.lower()).split()
    out=[]
    for i,w in enumerate(words):
        if w in ("daily","od","bd","tds","qid","odma","once","twice","morning","night","x"):
            continue
        if w.isdigit() and int(w)<10 and not (i+1<len(words) and words[i+1] in ("mg","gm","g","ml","mcg","iu")):
            continue
        if w in FORM_WORDS and w not in ("mg","gm","g","ml","mcg","iu"):
            continue
        out.append(w)
    return " ".join(out).strip()
def _sim(a,b):
    import difflib
    return difflib.SequenceMatcher(None,a,b).ratio()

def combine_readings(readings, *, real_patient=False, paid_privacy_confirmed=False):
    """readings: [{provider, lines:[str], cost_usd}] -> consensus lines."""
    used=[]; refused=[]
    for r in readings:
        info=PROVIDERS.get(r["provider"],{})
        if real_patient and info.get("kind")=="cloud_free" and not paid_privacy_confirmed:
            refused.append({"provider":r["provider"],"reason":"free_tier_real_patient_refused"}); continue
        used.append(r)
    WEIGHT={"gemini_free":3,"gemini_free_pass2":2,"openrouter_muse_ember_free":2,
            "groq_qwen_free":1,"cloudflare_llama_vision_free":1,"openai_gpt":3,"gemini_flash":3}
    # marvin 2026-12-18: readings arrive in provider completion order, so
    # whichever model answered first set the canonical spelling of a
    # fuzzy-merged line and the prescription order. After OpenAI was added
    # its faster, worse spelling (Noval/Mosedin) replaced Gemini's correct
    # one (Novaldol/Mesedin). Process primaries in a fixed order instead:
    # Gemini first, then OpenAI, then the second Gemini pass.
    PRIORITY={"gemini_free":0,"gemini_flash":1,"openai_gpt":2,"gemini_free_pass2":3}
    used=sorted(used,key=lambda r:PRIORITY.get(r["provider"],3))
    votes=Counter(); providers_of={}; first_seen={}; variants={}; variant_prio={}
    for r in used:
        for pos,line in enumerate(r.get("lines",[])):
            key=_norm(line)
            if not key or len(key.split())>4 or len(key)<3: continue
            if key in ("each","daily","weekly","once","twice","morning","night","after food","before food","date","time","contact","advice","investigations","follow up"): continue
            if any(w in key for w in ("transcrib","handwritten","unclear names","drug names","prescription","following","here are","specialty","inference","drug lines","final output","reexamine","ink analysis","no drug","rest at home","general practice","emergency medicine","lifestylerehabdiet","lets ","so it is","xray","x ray","investigat","advice","avoid ","follow up","review after","usg ","ecg","cbc","blood test","urine test","bed rest","therapy","examination","diagnosis","history","complaints","allergies","screening","provisional","exercise","fomentation","diet","review ","fu x")): continue
            key=key.replace(" unclear","").replace("unclear ","").strip()
            if not key: continue
            # merge near-identical lines across passes (fuzzy consensus).
            # Best match, not first; first-token similarity counts too, so a
            # line read with a trailing word still merges with the bare name.
            match=None; best=0.72
            for existing in list(votes):
                score=max(_sim(key,existing),
                          _sim(key.split()[0],existing.split()[0]))
                # same slot in the prescription = same line, even when the
                # two primaries spell it far apart (anyma / enzymax, 0.67):
                # without this both survive as separate single-source items.
                if first_seen.get(existing,(9,99))[1]==pos:
                    score=max(score,0.72) if score>=0.55 else score
                if score>=best:
                    match=existing; best=score
            key=match or key
            variants.setdefault(key,Counter())[_variant(line)]+=1
            vp=variant_prio.setdefault(key,{})
            vp[_variant(line)]=min(vp.get(_variant(line),9),PRIORITY.get(r["provider"],3))
            # one provider, one vote per line: a model listing the same drug
            # twice must not double-count or duplicate the result.
            if r["provider"] in providers_of.get(key,set()):
                continue
            votes[key]+=WEIGHT.get(r["provider"],1); providers_of.setdefault(key,set()).add(r["provider"])
            # prescription order: position in the first primary's reading
            # (Gemini, per PRIORITY above); later primaries never overwrite.
            if r["provider"] in ("gemini_free","gemini_flash","openai_gpt") and key not in first_seen:
                first_seen[key]=(0, pos)
            elif key not in first_seen:
                first_seen[key]=(1, len(first_seen))
    lines=[]
    for key,count in sorted(votes.items(), key=lambda kv: first_seen[kv[0]]):
        # marvin 2026-12-18: 3-item prescription returned 6+ invented items.
        # Keep only lines Gemini saw (weight 3) or >=2 providers agreed on.
        if count < 3:
            continue
        # canonical spelling: the variant the other readings agree with
        # most (medoid), shortest on a tie -- not whichever came first.
        vs=variants.get(key,Counter({key:1}))
        vp=variant_prio.get(key,{})
        text=max(vs,key=lambda v:(-vp.get(v,9),
                                  sum(_sim(v,o)*c for o,c in vs.items()),
                                  len(v)))
        lines.append({"text":text,"votes":count,"providers":sorted(providers_of[key]),
                      "agreement":"consensus" if len(providers_of[key])>=2 else "single_source",
                      "requires_pharmacist_review":True})
    return {"lines":lines,"providers_used":[r["provider"] for r in used],
            "providers_refused":refused,
            "total_cost_usd":round(sum(r.get("cost_usd",0) for r in used),6),
            "scope_note":"Raw recognition consensus only; drug interpretation separate."}

"""Quarantined EDA scrape as LEAD evidence only: names found there are
labelled eda_scrape_lead, never trusted, never raise confidence alone.
Official EDDB manual verification is required to confirm."""
from __future__ import annotations
import csv, os, re
from pathlib import Path
_cache={}
def _norm(s): return re.sub(r'[^a-z0-9 ]',' ',str(s).lower()).strip()
def load_eda_leads(path=None):
    p=Path(path or os.environ.get("PHARMA_EDA_LEADS",""))
    if not str(p) or not p.exists(): return set()
    if str(p) in _cache: return _cache[str(p)]
    names=set()
    for row in csv.DictReader(open(p,encoding='utf-8',errors='ignore')):
        name=row.get('Trade Name','')
        if name: names.add(_norm(name).split(' ')[0])
    _cache[str(p)]=names; return names
def eda_lead_evidence(candidate_name, leads):
    first=_norm(candidate_name).split(' ')[0] if candidate_name else ""
    return {"eda_scrape_lead": first in leads,
            "eda_official_verified": False} if leads else {}

"""Pharmacist-confirmed alias dictionary: hard ink spellings learned
from reviewed corrections. Only independently reviewed entries are
trusted; unreviewed entries are labelled and never confirmed."""
from __future__ import annotations
import json, os
from pathlib import Path

def load_aliases(path=None):
    p = Path(path or os.environ.get("PHARMA_ALIASES", "data/aliases.json"))
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {}
    out = {}
    if isinstance(data, dict):
        for ink, entry in data.items():
            if isinstance(entry, dict) and isinstance(entry.get("drug"), str):
                out[str(ink).lower().strip()] = {
                    "drug": entry["drug"][:128],
                    "reviewed": entry.get("reviewed") is True,
                    "reviewer": str(entry.get("reviewer", ""))[:64]}
    try:  # learned from pharmacist confirmations (DB)
        import sqlite3
        db = os.environ.get("PHARMA_DB", "")
        if db and Path(db).exists():
            conn = sqlite3.connect(db)
            for ink, drug, conf in conn.execute(
                    "SELECT ink,drug,confirmations FROM learned_aliases"):
                out[str(ink).lower()] = {"drug": drug,
                    "reviewed": conf >= 2, "reviewer": "pharmacist-confirmations"}
            conn.close()
    except Exception:
        pass
    return out

def alias_candidate(raw_text, aliases):
    key = str(raw_text).lower().strip()
    entry = aliases.get(key)
    if not entry:  # strip trailing form words: "condiche sup"
        forms = {"tab","tabs","cap","caps","sup","supp","syrup","amp",
                 "vial","cream","gel","drops","sachet"}
        parts = key.split()
        while parts and (parts[-1] in forms or any(ch.isdigit() for ch in parts[-1])
                         or parts[-1] in {"od","odma","daily","mg","gm","ml","1d","odneo"}):
            parts.pop()
        entry = aliases.get(" ".join(parts))
    if not entry:
        return None
    # A pharmacist's own correction outranks fuzzy index guesses
    # (which reach ~0.82) even before a second confirmation, while
    # staying below reviewed entries and never auto-confirmed.
    return {"name": entry["drug"], "score": 0.95 if entry["reviewed"] else 0.9,
            "confirmed": False, "requires_pharmacist_review": True,
            "evidence": {"pharmacist_alias": True,
                         "alias_reviewed": entry["reviewed"]}}

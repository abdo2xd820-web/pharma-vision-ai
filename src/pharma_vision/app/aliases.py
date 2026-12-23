"""Pharmacist-confirmed alias dictionary: hard ink spellings learned
from reviewed corrections. Only independently reviewed entries are
trusted; unreviewed entries are labelled and never confirmed."""
from __future__ import annotations
import difflib, json, os, re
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
                # Curated file aliases win: a stray learned row
                # (mimimex -> Neurimax) must not override the
                # pharmacist-taught file entry (mimimex -> Calmi Mix).
                if str(ink).lower().strip() in out:
                    continue
                out[str(ink).lower()] = {"drug": drug,
                    "reviewed": conf >= 2, "reviewer": "pharmacist-confirmations"}
            conn.close()
    except Exception:
        pass
    return out

def _strip_form_words(key):
    forms = {"tab","tabs","cap","caps","sup","supp","syrup","amp",
             "vial","cream","gel","drops","sachet"}
    parts = key.split()
    while parts and (parts[-1] in forms or any(ch.isdigit() for ch in parts[-1])
                     or parts[-1] in {"od","odma","daily","mg","gm","ml","1d","odneo"}):
        parts.pop()
    return " ".join(parts)

def _letters(text):
    return re.sub(r"[^a-z]", "", str(text).lower())

def _fuzzy_alias(key, aliases):
    """Near-spelling of a taught ink reading.

    Each re-read of the same prescription invents a new spelling
    (kembalta -> kembelta -> kembarita), so exact-only aliases chase
    spellings forever. A taught correction should also cover a
    reading that is letter-close to it -- but only letter-close:
    ratio >= 0.85 on letters alone, length >= 5, and a clear margin
    over the best alias pointing at a *different* drug, so a close
    call between two drugs never resolves through this path.
    """
    query = _letters(_strip_form_words(key))
    if len(query) < 5:
        return None
    scored = []
    for ink, entry in aliases.items():
        ink_letters = _letters(_strip_form_words(ink))
        if len(ink_letters) < 5 or abs(len(ink_letters) - len(query)) > 2:
            continue
        ratio = difflib.SequenceMatcher(None, query, ink_letters).ratio()
        scored.append((ratio, ink, entry))
    if not scored:
        return None
    best = max(scored, key=lambda item: item[0])
    best_other = max((ratio for ratio, _ink, entry in scored
                      if entry["drug"] != best[2]["drug"]), default=0.0)
    if best[0] < 0.85 or best[0] - best_other < 0.05:
        return None
    return best

def alias_candidate(raw_text, aliases):
    key = str(raw_text).lower().strip()
    entry = aliases.get(key) or aliases.get(_strip_form_words(key))
    if entry:
        # A pharmacist's own correction outranks fuzzy index guesses
        # (which reach ~0.82) even before a second confirmation, while
        # staying below reviewed entries and never auto-confirmed.
        return {"name": entry["drug"],
                "score": 0.95 if entry["reviewed"] else 0.9,
                "confirmed": False, "requires_pharmacist_review": True,
                "evidence": {"pharmacist_alias": True,
                             "alias_reviewed": entry["reviewed"]}}
    fuzzy = _fuzzy_alias(key, aliases)
    if not fuzzy:
        return None
    ratio, ink, entry = fuzzy
    # Below an exact taught spelling, above fuzzy index guesses.
    return {"name": entry["drug"], "score": 0.88,
            "confirmed": False, "requires_pharmacist_review": True,
            "evidence": {"pharmacist_alias": True, "fuzzy_alias": True,
                         "alias_ink": ink,
                         "alias_similarity": round(ratio, 3),
                         "alias_reviewed": entry["reviewed"]}}

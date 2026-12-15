"""Importers for downloaded free drug-data sources.

Builds a normalized name index (brand/generic/ingredient -> forms,
strengths, ingredients) from openFDA NDC + RxNorm CSVs. Foreign data
proves plausible combinations only; Egyptian registration/availability
must come from the Egyptian layer (EDA/pharmacist seed).
"""
from __future__ import annotations

import csv
import json
import re
import zipfile
from collections import defaultdict
from pathlib import Path


def normalize_name(name: str) -> str:
    name = name.strip().lower()
    name = re.sub(r"[^a-z0-9\u0600-\u06ff ]+", " ", name)
    return re.sub(r"\s+", " ", name).strip()


def load_openfda_ndc(zip_path: str | Path) -> list[dict]:
    with zipfile.ZipFile(zip_path) as zf:
        inner = zf.namelist()[0]
        return json.load(zf.open(inner))["results"]


def build_name_index(ndc_records: list[dict], finished_only: bool = True) -> dict:
    """Index normalized names to forms/strengths/ingredients/brands."""
    index: dict[str, dict] = {}

    def entry(name: str) -> dict:
        return index.setdefault(normalize_name(name), {
            "display_name": name.strip(),
            "forms": set(), "strengths": set(), "ingredients": set(),
            "brands": set(), "routes": set(), "sources": set(),
            "key_types": set(),
        })

    for record in ndc_records:
        if finished_only and not record.get("finished"):
            continue
        ingredients = [ai.get("name", "").title() for ai in record.get("active_ingredients") or [] if ai.get("name")]
        strengths = [ai.get("strength") for ai in record.get("active_ingredients") or [] if ai.get("strength")]
        typed = [(record.get("brand_name"), "brand"),
                 (record.get("generic_name"), "generic")]
        typed += [(i, "active_ingredient") for i in ingredients]
        for name, key_type in typed:
            if not name:
                continue
            e = entry(name)
            e["key_types"].add(key_type)
            e["sources"].add("openfda_ndc")
            if record.get("dosage_form"):
                e["forms"].add(record["dosage_form"].title())
            e["strengths"].update(strengths)
            e["ingredients"].update(ingredients)
            if record.get("brand_name"):
                e["brands"].add(record["brand_name"].strip())
            e["routes"].update(r.title() for r in record.get("route") or [])
    return {
        key: {k: (sorted(v) if isinstance(v, set) else v) for k, v in value.items()}
        for key, value in index.items() if key
    }


def load_rxnorm_concepts(csv_path: str | Path) -> list[dict]:
    with open(csv_path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def merge_rxnorm(index: dict, concepts: list[dict]) -> dict:
    """Add RxNorm brand/ingredient names to the index (vocabulary layer)."""
    for concept in concepts:
        if concept.get("term_type") not in ("BN", "IN", "PIN", "MIN"):
            continue
        key = normalize_name(concept.get("name", ""))
        if not key:
            continue
        e = index.setdefault(key, {
            "display_name": concept["name"].strip(), "forms": [], "strengths": [],
            "ingredients": [], "brands": [], "routes": [], "sources": [],
            "key_types": [],
        })
        _kt = {"BN": "brand", "IN": "active_ingredient",
               "PIN": "active_ingredient", "MIN": "active_ingredient"}[
                   concept["term_type"]]
        if _kt not in e.setdefault("key_types", []):
            e["key_types"].append(_kt)
        if "rxnorm_prescribable" not in e["sources"]:
            e["sources"].append("rxnorm_prescribable")
        e["rxcui"] = concept.get("rxcui")
    return index


def index_stats(index: dict) -> dict:
    return {
        "names_indexed": len(index),
        "with_forms": sum(1 for e in index.values() if e.get("forms")),
        "with_strengths": sum(1 for e in index.values() if e.get("strengths")),
        "with_rxcui": sum(1 for e in index.values() if e.get("rxcui")),
        "sources": sorted({s for e in index.values() for s in e.get("sources", [])}),
    }


# --- Egyptian layer: DRUG EYE APK database (user-supplied) ---
# Provenance: user-stated permission ("البرنامج سامح عادي نستخدم البيانات",
# Marvin, 2026-12-15). No licence text was found inside the APK, so this
# must never be described as a documented licence. Records are unverified:
# prices may be outdated and some routes are wrong in the source.

import sqlite3

_FORM_KEYWORDS = [
    ("effervescent_tablet", ["EFF. TABS", "EFF TABS", "EFFERVESCENT"]),
    ("tablet", ["F.C.TABS", "F.C. TABS", "F.C.TAB", "F.C. TAB", "TABS.", "TABS", "TAB.", "TAB"]),
    ("capsule", ["CAPS.", "CAPS", "CAP.", "CAP"]),
    ("suspension", ["SUSP.", "SUSP", "PD. FOR ORAL SUSP", "FOR ORAL SUSP"]),
    ("syrup", ["SYRUP", "SYP."]),
    ("cream", ["CREAM"]),
    ("ointment", ["OINT.", "OINTMENT"]),
    ("gel", [" GEL", "GEL "]),
    ("lotion", ["LOTION"]),
    ("eye_drops", ["EYE DROPS", "EYE DROP"]),
    ("ear_drops", ["EAR DROPS", "EAR DROP"]),
    ("nasal_spray", ["NASAL SPRAY"]),
    ("spray", ["SPRAY"]),
    ("drops", ["DROPS", "DROP"]),
    ("vial", ["VIAL"]),
    ("ampoule", ["AMP.", "AMPOULE", "AMP"]),
    ("injection", ["INJ.", "INJECTION", "I.V.", "I.M."]),
    ("suppository", ["SUPP.", "SUPP", "SUPPOSITORIES"]),
    ("sachet", ["SACHET", "SACHETS"]),
    ("patch", ["PATCH", "PATCHES"]),
    ("solution", ["SOLUTION", "SOLN"]),
    ("shampoo", ["SHAMPOO"]),
    ("soap", ["SOAP"]),
    ("powder", ["POWDER", "PD."]),
    ("inhaler", ["INHALER", "INHALATION"]),
    ("enema", ["ENEMA"]),
    ("lozenge", ["LOZENGES", "LOZENGE"]),
    ("gargle", ["GARGLE", "MOUTH WASH", "MOUTHWASH"]),
]

_STRENGTH_RE = re.compile(
    r"(\d+(?:\.\d+)?\s*(?:/\s*\d+(?:\.\d+)?)?\s*(?:MG|GM|G|MCG|IU|ML|%)"
    r"(?:\s*/\s*\d+(?:\.\d+)?\s*(?:ML|MG|GM|G))?)",
    re.IGNORECASE,
)
_STOP_TOKENS = {
    "MG", "GM", "G", "MCG", "IU", "ML", "TAB", "TABS", "CAP", "CAPS",
    "F.C.", "F.C.TABS.", "F.C.TAB.", "SUSP.", "CREAM", "OINT.", "GEL",
    "LOTION", "DROPS", "VIAL", "AMP.", "SUPP.", "SPRAY", "SOLUTION",
    "SYRUP", "SACHET", "PATCH", "SHAMPOO", "SOAP", "POWDER",
}


def parse_egyptian_product_name(raw_name: str) -> dict:
    """Split an Egyptian product string into brand, strength and form.

    Example: 'CONVENTIN 300 MG 30 CAPS.' ->
    brand 'Conventin', strength '300 MG', form 'capsule'.
    """
    name = re.sub(r"\s+", " ", (raw_name or "").strip().upper())
    form = None
    for form_name, keywords in _FORM_KEYWORDS:
        if any(kw in name for kw in keywords):
            form = form_name
            break
    strengths = []
    for s in _STRENGTH_RE.findall(name):
        s = re.sub(r"\s+", " ", s).strip()
        # Standalone large volumes are pack sizes, not strengths (e.g. 70 ML).
        m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*ML", s, re.IGNORECASE)
        if m and float(m.group(1)) > 30:
            continue
        strengths.append(s)
    brand_tokens = []
    for token in name.split(" "):
        clean = token.strip(".,()")
        if any(ch.isdigit() for ch in clean) or clean in _STOP_TOKENS:
            break
        brand_tokens.append(clean)
        if len(brand_tokens) >= 4:
            break
    brand = " ".join(brand_tokens).title() if brand_tokens else name.title()
    return {"brand": brand, "strengths": strengths, "dosage_form": form, "raw_name": raw_name}


def load_drugeye_records(db_path: str | Path) -> list[dict]:
    """Load and normalize the DRUG EYE `persons` table."""
    conn = sqlite3.connect(str(db_path))
    # Some source rows contain non-UTF-8 bytes; decode leniently.
    conn.text_factory = lambda b: b.decode("utf-8", errors="replace")
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT ID, FirstName, LastName, price, priceold, Company, "
            "Pharmacology, Route FROM persons"
        ).fetchall()
    finally:
        conn.close()
    records = []
    for row in rows:
        parsed = parse_egyptian_product_name(row["FirstName"] or "")
        ingredients = [
            part.strip().title()
            for part in re.split(r"\+", row["LastName"] or "")
            if part.strip()
        ]
        def _price(value):
            try:
                return float(value)
            except (TypeError, ValueError):
                return None
        records.append({
            "source_id": "drugeye_egypt",
            "source_record_id": row["ID"],
            "raw_name": row["FirstName"],
            "brand": parsed["brand"],
            "strengths": parsed["strengths"],
            "dosage_form": parsed["dosage_form"],
            "active_ingredients": ingredients,
            "company": (row["Company"] or "").strip().title() or None,
            "pharmacology": (row["Pharmacology"] or "").strip().title() or None,
            "route_raw": (row["Route"] or "").strip().upper() or None,
            "price_egp": _price(row["price"]),
            "price_old_egp": _price(row["priceold"]),
            "price_as_of": None,  # unknown in source; never present as current
            "verification_status": "unverified",
            "provenance": "user-stated permission, licence text not found in APK",
        })
    return records


def merge_egyptian(index: dict, records: list[dict]) -> dict:
    """Merge Egyptian products into the name index (summary level)."""
    for record in records:
        typed = [(normalize_name(record["brand"]), "brand", record["brand"])]
        first = record["brand"].split(" ")[0] if record["brand"] else ""
        if first:
            typed.append((normalize_name(first), "brand", first))
        # Ingredient keys are semantically distinct: their display name
        # is the ingredient itself, never a commercial brand that
        # happens to contain it (Amoxicillin is not Augmentin).
        typed += [(normalize_name(i), "active_ingredient", i)
                  for i in record["active_ingredients"]]
        for key, key_type, display in typed:
            if not key:
                continue
            e = index.setdefault(key, {
                "display_name": display, "forms": [], "strengths": [],
                "ingredients": [], "brands": [], "routes": [], "sources": [],
                "key_types": [],
            })
            if key_type not in e.setdefault("key_types", []):
                e["key_types"].append(key_type)
            if key_type == "active_ingredient" and \
                    "brand" not in e["key_types"] and \
                    "generic" not in e["key_types"]:
                e["display_name"] = display
            if "drugeye_egypt" not in e["sources"]:
                e["sources"].append("drugeye_egypt")
            e["egyptian_product_count"] = e.get("egyptian_product_count", 0) + 1
            for field, values in [
                ("forms", [record["dosage_form"]] if record["dosage_form"] else []),
                ("strengths", record["strengths"]),
                ("ingredients", record["active_ingredients"]),
                ("brands", [record["brand"]]),
                ("routes", [record["route_raw"].title()] if record["route_raw"] else []),
            ]:
                for value in values:
                    if value and value not in e[field]:
                        e[field].append(value)
    return index

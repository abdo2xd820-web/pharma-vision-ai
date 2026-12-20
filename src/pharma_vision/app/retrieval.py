"""Phase 2.3 / 2.3.1: candidate retrieval + explainable ranking.

Visual/textual evidence is primary; context is a bounded reranker and
can never override contradictory evidence. Rank-first never means
confirmed: below-threshold or close-call results abstain for
pharmacist review. LASA neighbours are always surfaced.

Phase 2.3.1 wires retrieval to the full drug name index (86,425 names,
incl. the Egyptian layer) when configured via PHARMA_NAME_INDEX (or an
explicit index_path). The index file is NOT bundled with the repo: it
is loaded lazily on first use, cached, and any missing/corrupt file
fails safe to the seed catalog with an honest index_status flag —
retrieval never crashes because of the index. Without configuration
the behaviour is the seed-catalog behaviour of Phase 2.3 (one
deliberate change: a LASA neighbour is now scored on its own name
instead of inheriting the matched drug's exact-match score).
"""
from __future__ import annotations

import bisect
from array import array
import difflib
import heapq
import json
import os
import re
import threading
from collections import Counter
from pathlib import Path

from .catalog import SEED_CANDIDATES, present_candidate

ABSTAIN_BELOW = 0.55
CLOSE_CALL_MARGIN = 0.08
CONTEXT_MAX_BONUS = 0.05  # bounded: context cannot override ink
MAX_CANDIDATES = 5
MAX_PER_NAME_KEY = 1        # presentation diversity caps (see _select)
MAX_PER_INGREDIENT_GROUP = 3
MIN_SIMILARITY = 0.35       # below this an index name is not shown
PREFILTER_POOL = 400        # max trigram-overlap names per query
MAX_INDEX_BYTES = 256 * 1024 * 1024
MAX_INDEX_ENTRIES = 500_000
MAX_NORM_KEY_LEN = 100      # longer keys are ingredient lists, not names
MAX_QUERY_LEN = 64  # normalized drug-name reading; longer is noise
# Phase 2.3.2 resource limits, enforced during validation/construction
# before excessive allocation.
MAX_KEY_LEN = 256
MAX_STRING_LEN = 512
MAX_COLLECTION = 64
MAX_POSTING_LIST = 200_000
MAX_TOTAL_POSTINGS = 8_000_000
KEY_TYPES = ("brand", "generic", "active_ingredient")
INGREDIENT_ONLY_SCORE_CAP = 0.84  # never an exact commercial match

# Source -> (category, verification_status, jurisdiction). Categories
# are never conflated: the Egyptian layer is unverified, reference
# sources are reference-only and never presented as Egyptian.
SOURCE_PRESENTATION = {
    "drugeye_egypt": ("egyptian_unverified", "unverified", None),
    "rxnorm_prescribable": ("international_reference", "reference_only", None),
    # openFDA NDC is US FDA directory data (not label text); the
    # category is the US-reference bucket and source_id distinguishes
    # it from openfda_label. Jurisdiction is always shown.
    "openfda_ndc": ("us_fda_labeling", "reference_only", "United States"),
    "openfda_label": ("us_fda_labeling", "reference_only", "United States"),
}
_SOURCE_PRIORITY = {"drugeye_egypt": 0, "rxnorm_prescribable": 1,
                    "openfda_ndc": 2, "openfda_label": 2}

# Known look-alike/sound-alike pairs (normalized names). When one side
# is a plausible match the other is always surfaced, scored honestly
# on its own name, even though trigram prefiltering would miss it
# (Conventin/Coversyl share no trigram).
LASA_PAIRS = (("conventin", "coversyl"),)

_INGREDIENT_ALIASES = {
    "clavulanate": "clavulanic acid",
    "clavulanate potassium": "clavulanic acid",
    "potassium clavulanate": "clavulanic acid",
}
_FORM_SYNONYMS = {
    "tab": "tablet", "tabs": "tablet", "cap": "capsule", "caps": "capsule",
    "inj": "injection", "amp": "ampoule", "susp": "suspension",
    "syr": "syrup", "oint": "ointment", "supp": "suppository",
}


def _norm(text) -> str:
    if not isinstance(text, str):
        return ""
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _norm_strength(text) -> str:
    if not isinstance(text, str):
        return ""
    value = re.sub(r"[^a-z0-9./]", "", text.lower())
    return value.replace("grams", "g").replace("gram", "g").replace("gm", "g")


def _ingredient_group(ingredients) -> str | None:
    names = []
    for item in ingredients or ():
        if isinstance(item, str) and item.strip():
            name = item.strip().lower()
            names.append(_INGREDIENT_ALIASES.get(name, name))
    if not names:
        return None
    return "ing:" + "|".join(sorted(set(names)))


# ---------------------------------------------------------------- index

class _Entry:
    __slots__ = ("norm", "name", "forms", "strengths", "ingredients",
                 "sources", "egyptian_product_count", "key_type",
                 "matched_key", "brands")

    def __init__(self, norm, name, forms, strengths, ingredients,
                 sources, egyptian_product_count, key_type="generic",
                 matched_key="", brands=()):
        self.norm = norm
        self.key_type = key_type
        self.matched_key = matched_key
        self.brands = brands
        self.name = name
        self.forms = forms
        self.strengths = strengths
        self.ingredients = ingredients
        self.sources = sources
        self.egyptian_product_count = egyptian_product_count


class NameIndex:
    """Pruned, query-ready form of name-index.json.

    Only fields retrieval needs are kept (brands/routes/rxcui dropped,
    lists capped) to bound memory. Immutable after construction, so
    concurrent queries need no locking.
    """

    __slots__ = ("entries", "exact", "sorted_norms", "trigrams",
                 "skipped_long_keys")

    def __init__(self, raw: dict):
        entries = []
        exact: dict[str, list[int]] = {}
        trigrams: dict[str, list[int]] = {}
        skipped = 0
        total_postings = 0
        interned: dict[str, str] = {}

        def intern(value: str) -> str:
            return interned.setdefault(value, value)

        def valid_strings(record, field):
            """Return capped tuple or None if the field is malformed.

            Malformed = non-list/tuple, oversized collection, or any
            element that is not a bounded string (unhashable/nested
            values included). One bad record never crashes loading.
            """
            values = record.get(field)
            if values is None:
                return ()
            if not isinstance(values, (list, tuple)):
                return None
            # Oversized collections are truncated, not fatal: the cap
            # bounds construction memory while keeping the record.
            out = []
            for v in values[:MAX_COLLECTION]:
                if not isinstance(v, str) or len(v) > MAX_STRING_LEN:
                    return None
                out.append(intern(v[:200]))
            return tuple(out)

        if not isinstance(raw, dict) or len(raw) > MAX_INDEX_ENTRIES:
            raise ValueError("invalid index")
        for key, record in raw.items():
            if not isinstance(key, str) or len(key) > MAX_KEY_LEN or \
                    not isinstance(record, dict):
                continue
            norm = _norm(key)
            if not norm:
                continue
            if len(norm) > MAX_NORM_KEY_LEN:
                skipped += 1
                continue
            sources_raw = record.get("sources")
            if not isinstance(sources_raw, (list, tuple)) or \
                    len(sources_raw) > MAX_COLLECTION or \
                    any(not isinstance(s, str) or len(s) > MAX_STRING_LEN
                        for s in sources_raw):
                continue
            sources = tuple(s for s in sources_raw
                            if s in SOURCE_PRESENTATION)
            if not sources:
                continue
            display = record.get("display_name")
            if display is not None and (not isinstance(display, str)
                                        or len(display) > MAX_STRING_LEN):
                continue
            fields = {}
            malformed = False
            for field in ("forms", "strengths", "ingredients", "brands"):
                value = valid_strings(record, field)
                if value is None:
                    malformed = True
                    break
                fields[field] = value
            if malformed:
                continue
            count = record.get("egyptian_product_count")
            if count is not None and (isinstance(count, bool)
                                      or not isinstance(count, int)
                                      or count < 0 or count > 10_000_000):
                continue
            # Semantic key type: explicit key_types win; legacy records
            # are inferred conservatively (ingredient key whose display
            # is a different brand is an ingredient, never a brand).
            declared = record.get("key_types")
            key_type = None
            if isinstance(declared, (list, tuple)) and declared and \
                    all(isinstance(k, str) for k in declared):
                # Safest label wins: a name that is also a generic/
                # ingredient must not be claimed as exact brand.
                for wanted in ("generic", "active_ingredient", "brand"):
                    if wanted in declared:
                        key_type = wanted
                        break
            display_name = (display or key)[:200]
            if key_type is None:
                ingredient_norms = {_norm(i) for i in fields["ingredients"]}
                if norm in ingredient_norms and _norm(display_name) != norm:
                    key_type = "active_ingredient"
                    display_name = next(
                        i for i in fields["ingredients"]
                        if _norm(i) == norm)[:200]
                elif norm in ingredient_norms:
                    key_type = "generic"
                else:
                    key_type = "brand"
            elif key_type == "active_ingredient" and \
                    _norm(display_name) != norm:
                display_name = key[:200].title()
            grams = [norm[i:i + 3] for i in range(len(norm) - 2)]
            if total_postings + len(grams) > MAX_TOTAL_POSTINGS:
                skipped += 1
                continue
            entry = _Entry(
                norm=norm, name=display_name,
                forms=fields["forms"], strengths=fields["strengths"],
                ingredients=fields["ingredients"], sources=sources,
                egyptian_product_count=count, key_type=key_type,
                matched_key=key[:MAX_KEY_LEN], brands=fields["brands"][:16])
            idx = len(entries)
            entries.append(entry)
            exact.setdefault(norm, []).append(idx)
            for gram in grams:
                posting = trigrams.setdefault(gram, [])
                if len(posting) < MAX_POSTING_LIST:
                    posting.append(idx)
                    total_postings += 1
        self.entries = tuple(entries)
        self.exact = exact
        self.sorted_norms = sorted(exact)
        self.trigrams = {gram: array("i", ids)
                         for gram, ids in trigrams.items()}
        self.skipped_long_keys = skipped

    def prefilter(self, query: str) -> list[dict]:
        """Cheap candidate pool: exact + prefix + trigram overlap.

        Never scans all entries; difflib only sees a bounded pool.
        A length-ratio bound drops names that cannot reach
        MIN_SIMILARITY even before bonuses.
        """
        ids: set[int] = set(self.exact.get(query, ()))
        # Names starting with the query (query is a name prefix).
        pos = bisect.bisect_left(self.sorted_norms, query)
        added = 0
        while pos < len(self.sorted_norms) and added < 200:
            norm = self.sorted_norms[pos]
            if not norm.startswith(query):
                break
            ids.update(self.exact[norm])
            pos += 1
            added += 1
        # Names that are a prefix of the query (extra trailing text).
        for end in range(3, len(query)):
            ids.update(self.exact.get(query[:end], ()))
        if len(query) >= 3:
            overlap: Counter = Counter()
            # Distinct trigrams only: a repeated-trigram query must
            # not rescan the same posting list dozens of times.
            for gram in {query[i:i + 3]
                         for i in range(len(query) - 2)}:
                overlap.update(self.trigrams.get(gram, ()))
            for idx, _count in heapq.nlargest(PREFILTER_POOL,
                                              overlap.items(),
                                              key=lambda kv: kv[1]):
                ids.add(idx)
        pool = []
        for idx in ids:
            entry = self.entries[idx]
            norm = entry.norm
            bound = 2 * min(len(query), len(norm)) / \
                (len(query) + len(norm))
            if bound >= MIN_SIMILARITY or norm == query:
                pool.append(entry)
        return pool


_cache_lock = threading.Lock()
_cache: dict = {}  # (path, mtime_ns, size) -> (NameIndex | None, status)


def _load_index(path: str):
    """Lazy, cached, fail-safe index load. Returns (index, status).

    Status is a coarse category only — no filesystem path or exception
    text ever reaches the API response.
    """
    try:
        stat = os.stat(path)
    except OSError:
        return None, "missing"
    if stat.st_size > MAX_INDEX_BYTES:
        return None, "too_large"
    cache_key = (str(Path(path).resolve()), stat.st_mtime_ns,
                 stat.st_size)
    # Load under the lock: concurrent first queries wait for the one
    # build instead of each parsing the file (memory spike). Only the
    # current index is kept, so a replaced file cannot pin the old
    # (large) index in memory forever.
    with _cache_lock:
        if cache_key in _cache:
            return _cache[cache_key]
        index, status = None, "corrupt"
        try:
            if str(path).endswith(".gz"):
                import gzip as _gz
                with _gz.open(path, "rt", encoding="utf-8") as handle:
                    raw = json.load(handle)
            else:
                with open(path, "r", encoding="utf-8") as handle:
                    raw = json.load(handle)
            if isinstance(raw, dict) and \
                    0 < len(raw) <= MAX_INDEX_ENTRIES:
                built = NameIndex(raw)
                del raw
                if built.entries:
                    index, status = built, "loaded"
                else:
                    status = "invalid"
            else:
                status = "invalid"
        except (OSError, ValueError, MemoryError, TypeError, KeyError,
                AttributeError, RecursionError):
            index, status = None, "corrupt"
        _cache.clear()
        _cache[cache_key] = (index, status)
        return index, status


def clear_index_cache() -> None:
    """Test/maintenance hook: drop the cached index."""
    with _cache_lock:
        _cache.clear()


# ------------------------------------------------------------- scoring

def _phonetic_key(text: str) -> str:
    """Egyptian-prescription phonetic folding: doctors write by sound.
    ph->f, c/k/q, s/z, soft endings, doubled letters, silent h."""
    s = _norm(text).replace(" ", "")
    s = re.sub(r"c(?=[eiy])", "s", s)  # soft c
    for a, b in (("ph", "f"), ("ck", "k"), ("c", "k"), ("q", "k"),
                 ("z", "s"), ("x", "ks"), ("y", "i"), ("v", "f"),
                 ("g", "j"), ("th", "s"), ("dh", "d")):
        s = s.replace(a, b)
    s = re.sub(r"(.)\1+", r"\1", s)          # collapse doubles
    s = re.sub(r"[aeiou]+$", "", s)          # trailing vowel sound
    s = re.sub(r"(?<=[bcdfjklmnpqrstvwxz])h", "", s)  # silent h
    return s


def _phonetic_similarity(a: str, b: str) -> float:
    ka, kb = _phonetic_key(a), _phonetic_key(b)
    if not ka or not kb:
        return 0.0
    return difflib.SequenceMatcher(None, ka, kb).ratio()


def _score(query, name_norm, cand, form, strength, context_hint,
           forms=(), strengths=(), ingredients=()):
    visual = difflib.SequenceMatcher(None, query, name_norm).ratio()
    phonetic = _phonetic_similarity(query, name_norm)
    # Doctors write by sound: phonetic evidence can lift a candidate,
    # never above visual+0.05, and is labelled in evidence.
    similarity = max(visual, min(phonetic, visual + 0.05))
    score = similarity
    evidence = {"name_similarity": round(visual, 3),
                "phonetic_similarity": round(phonetic, 3)}
    if query and query == name_norm:
        score = max(score, 0.97)
        evidence["exact_name"] = True
    if isinstance(form, str) and form.strip():
        wanted = _FORM_SYNONYMS.get(form.strip().lower()[:32],
                                    form.strip().lower()[:32])
        matched = next((f for f in forms
                        if wanted == f.lower()
                        or (len(wanted) >= 3 and wanted in f.lower())),
                       None)
        if matched is None and len(wanted) >= 3 and \
                wanted in cand["name"].lower():
            matched = form
        if matched is not None:
            score += 0.08
            evidence["form_match"] = str(matched)[:64]
        elif forms:
            # Known forms, none is the written form (e.g. syrup written,
            # only capsules exist): demote, never silently ignore.
            score -= 0.06
            evidence["form_mismatch"] = wanted
    if isinstance(strength, str) and strength.strip():
        wanted = _norm_strength(strength)[:32]
        # Boundary-aware: "5mg" must not match inside "15mg"/"25mg",
        # but "1g" should match "1g/125mg".
        pattern = re.compile(r"(?<![0-9.])" + re.escape(wanted) +
                             r"(?![0-9])") if wanted else None
        matched = next((s for s in strengths
                        if pattern and pattern.search(
                            _norm_strength(s))), None)
        if matched is None and pattern and \
                pattern.search(_norm_strength(cand["name"])):
            matched = strength
        if matched is not None:
            score += 0.08
            evidence["strength_match"] = str(matched)[:64]
        elif strengths:
            score -= 0.06
            evidence["strength_mismatch"] = wanted
    if isinstance(context_hint, str) and context_hint.strip():
        hint = context_hint.strip().lower()[:64]
        haystacks = [str(i).lower() for i in ingredients]
        if cand.get("ingredient"):
            haystacks.append(cand["ingredient"].lower())
        if any(hint in h for h in haystacks):
            bonus = min(CONTEXT_MAX_BONUS, 0.05)
            score += bonus
            evidence["context_bonus_capped"] = bonus
    return max(0.0, min(score, 1.0)), similarity, evidence


def _seed_pool(query, form, strength, context_hint):
    pool = []
    for key, candidates in SEED_CANDIDATES.items():
        for seed in candidates:
            # Score each seed candidate on its own name (first word),
            # so a LASA neighbour no longer inherits an exact match.
            words = seed["name"].split("(")[0].split()
            name_norm = _norm(words[0]) if words else _norm(key)
            ingredients = tuple(p.strip() for p in
                                seed.get("ingredient", "").split("+")
                                if p.strip())
            cand = dict(seed)
            cand["matched_key"] = name_norm
            cand["matched_key_type"] = (
                "generic" if name_norm in {_norm(i) for i in ingredients}
                else "brand")
            score, similarity, evidence = _score(
                query, name_norm, cand, form, strength, context_hint,
                ingredients=ingredients)
            pool.append({"score": score, "similarity": similarity,
                         "cand": cand, "evidence": evidence,
                         "norm": name_norm,
                         "group": _ingredient_group(ingredients)
                         or f"key:{name_norm}"})
    return pool


def _index_entry_pool(entry, query, form, strength, context_hint):
    pool = []
    for source_id in entry.sources:
        category, verification, jurisdiction = \
            SOURCE_PRESENTATION[source_id]
        cand = {
            "name": entry.name,
            "ingredient": ", ".join(entry.ingredients)[:300] or None,
            "category": category,
            "source_id": source_id,
            "verification_status": verification,
            "jurisdiction": jurisdiction,
        }
        score, similarity, evidence = _score(
            query, entry.norm, cand, form, strength, context_hint,
            forms=entry.forms, strengths=entry.strengths,
            ingredients=entry.ingredients)
        evidence["matched_key"] = entry.matched_key
        evidence["matched_key_type"] = entry.key_type
        cand["matched_key"] = entry.matched_key
        cand["matched_key_type"] = entry.key_type
        if entry.key_type == "active_ingredient":
            # An ingredient reading is not a commercial product match:
            # cap the score, label the evidence, and list containing
            # brands only as related products for pharmacist review.
            score = min(score, INGREDIENT_ONLY_SCORE_CAP)
            evidence["ingredient_match_only"] = True
            evidence["requires_pharmacist_review"] = True
            if entry.brands:
                evidence["related_brands"] = list(entry.brands[:8])
        evidence["sources"] = list(entry.sources)
        if entry.egyptian_product_count is not None:
            evidence["egyptian_product_count"] = \
                entry.egyptian_product_count
        pool.append({"score": score, "similarity": similarity,
                     "cand": cand, "evidence": evidence,
                     "norm": entry.norm,
                     "group": _ingredient_group(entry.ingredients)
                     or f"key:{entry.norm}"})
    return pool


def _index_pool(index, query, form, strength, context_hint):
    pool = []
    for entry in index.prefilter(query):
        similarity = difflib.SequenceMatcher(
            None, query, entry.norm).ratio()
        if similarity < MIN_SIMILARITY and entry.norm != query:
            continue
        pool.extend(_index_entry_pool(entry, query, form, strength,
                                      context_hint))
    return pool


def _merge_into(winner, loser):
    sources = winner["evidence"].setdefault("sources", [])
    for s in loser["evidence"].get("sources", []):
        if s not in sources:
            sources.append(s)
    if loser["cand"]["source_id"] not in sources:
        sources.append(loser["cand"]["source_id"])
    if loser["cand"].get("lasa_of") and not winner["cand"].get("lasa_of"):
        winner["cand"]["lasa_of"] = loser["cand"]["lasa_of"]
    if not winner["cand"].get("ingredient") and \
            loser["cand"].get("ingredient"):
        winner["cand"]["ingredient"] = loser["cand"]["ingredient"]
    for field in ("form_match", "strength_match", "context_bonus_capped"):
        if field in loser["evidence"] and field not in winner["evidence"]:
            winner["evidence"][field] = loser["evidence"][field]
            winner["score"] = min(
                winner["score"] + (CONTEXT_MAX_BONUS
                                   if field == "context_bonus_capped"
                                   else 0.05), 1.0)


def _dedupe(pool):
    """One candidate per (name key, source); earlier pool entries win
    ties (index before seed), LASA flag / evidence merged from loser."""
    best: dict[tuple, dict] = {}
    for item in pool:
        # Per-source rows stay separate: catalog categories must
        # never be conflated (duplicate-looking rows carry distinct
        # source/category/verification labels by design).
        key = (item["norm"], item["cand"]["source_id"])
        current = best.get(key)
        if current is None:
            best[key] = item
        elif item["score"] > current["score"]:
            _merge_into(item, current)
            best[key] = item
        else:
            _merge_into(current, item)
    return list(best.values())


def _sort_key(item):
    return (-item["score"],
            _SOURCE_PRIORITY.get(item["cand"]["source_id"], 9),
            item["cand"]["name"].lower())


def _select(pool):
    """Top candidates with diversity caps, so one drug's source/variant
    rows cannot crowd out a different-drug close call or LASA name."""
    selected, per_key, per_group = [], Counter(), Counter()
    for item in sorted(pool, key=_sort_key):
        if len(selected) >= MAX_CANDIDATES:
            break
        if per_key[item["norm"]] >= MAX_PER_NAME_KEY:
            continue
        if item["cand"]["name"].lower() in per_key:
            continue
        if per_group[item["group"]] >= MAX_PER_INGREDIENT_GROUP:
            continue
        selected.append(item)
        per_key[item["norm"]] += 1
        per_key[item["cand"]["name"].lower()] += 1
        per_group[item["group"]] += 1
    return selected


def _lasa_partner_item(index, query, form, strength, context_hint,
                       partner_norm, present_name):
    """Build the LASA neighbour directly (prefilter may miss it)."""
    candidates = []
    if index is not None:
        for idx in index.exact.get(partner_norm, ()):
            candidates.extend(_index_entry_pool(
                index.entries[idx], query, form, strength, context_hint))
    candidates.extend(item for item in
                      _seed_pool(query, form, strength, context_hint)
                      if item["norm"] == partner_norm)
    if not candidates:
        return None
    best = min(_dedupe(candidates), key=_sort_key)
    best["cand"]["lasa_of"] = present_name
    best["evidence"]["lasa_neighbour"] = True
    return best


def _surface_lasa(selected, index, query, form, strength, context_hint):
    for left, right in LASA_PAIRS:
        for present_norm, partner_norm in ((left, right), (right, left)):
            if partner_norm == query.split(" ")[0]:
                continue  # neighbour is the query itself, not LASA
            present = [i for i in selected
                       if i["norm"].split(" ")[0] == present_norm
                       and i["score"] >= ABSTAIN_BELOW]
            if not present:
                continue
            existing = [i for i in selected
                        if i["norm"].split(" ")[0] == partner_norm]
            if existing:
                for item in existing:
                    item["cand"]["lasa_of"] = present_norm.capitalize()
                    item["evidence"]["lasa_neighbour"] = True
                    # LASA neighbour scored on its own name, capped
                    # below abstain threshold: never looks confirmed.
                    item["score"] = min(item["score"], ABSTAIN_BELOW - 0.01)
                continue
            partner = _lasa_partner_item(
                index, query, form, strength, context_hint,
                partner_norm, present[0]["cand"]["name"])
            if partner is None:
                continue
            if len(selected) < MAX_CANDIDATES:
                selected.append(partner)
            else:
                # Replace the weakest candidate; never the top match.
                selected[-1] = partner
            selected.sort(key=_sort_key)
    return selected


def _same_drug(a, b) -> bool:
    if a["group"] == b["group"]:
        return True
    short, long = sorted((a["norm"], b["norm"]), key=len)
    # Variant names (augmentin/augmentinduo, conventin/conventinxr)
    # are the same drug line, not a dangerous close call.
    return len(short) >= 5 and long.startswith(short)


_UNSET = object()


def retrieve(raw_text: str, form: str | None = None,
             strength: str | None = None,
             context_hint: str | None = None,
             index_path=_UNSET) -> dict:
    """Ranked candidates for one raw drug-name reading.

    index_path: unset -> PHARMA_NAME_INDEX env var; None -> seed only;
    a path -> that index file (fail-safe to seed, see index_status).
    """
    # Strength digits (20mg) must not pollute name matching: "flutin 20mg"
    # ranked Rutin 200Mg above Flutin. Strip them; keep as strength hint.
    import re as _re
    _m = _re.search(r"(\d+(?:\.\d+)?)\s*(mg|gm|g|ml|mcg)", raw_text or "", _re.I)
    if _m and not strength:
        strength = _m.group(1) + _m.group(2).lower()
    _clean = _re.sub(r"\d+(?:\.\d+)?\s*(mg|gm|g|ml|mcg)?\b", " ", raw_text or "", flags=_re.I)
    query = _norm(_clean)[:MAX_QUERY_LEN] or _norm(raw_text)[:MAX_QUERY_LEN]
    if index_path is _UNSET:
        index_path = os.environ.get("PHARMA_NAME_INDEX") or None
    index, index_status = None, "not_configured"
    if index_path:
        index, index_status = _load_index(str(index_path))

    pool = [item for item in _seed_pool(query, form, strength,
                                        context_hint)
            if item["similarity"] >= MIN_SIMILARITY
            or item["norm"] == query]
    if index is not None and query:
        # Index pool first so it wins dedupe ties against the seed.
        pool = _index_pool(index, query, form, strength,
                           context_hint) + pool
    selected = _surface_lasa(_select(_dedupe(pool)), index, query,
                             form, strength, context_hint)

    if not selected or not query or selected[0]["score"] < ABSTAIN_BELOW:
        state = "abstain_unreadable"
    elif any(selected[0]["score"] - other["score"] < CLOSE_CALL_MARGIN
             for other in selected[1:]
             if not _same_drug(selected[0], other)):
        state = "ambiguous_abstain"
    else:
        state = "requires_pharmacist_review"

    for item in selected:
        if item["norm"] == query:
            item["cand"].pop("lasa_of", None)
    presented = []
    # Pharmacist-confirmed alias dictionary: hard ink spellings learned
    # from reviewed corrections surface first, still unconfirmed.
    try:
        from .aliases import load_aliases, alias_candidate
        alias = alias_candidate(raw_text, load_aliases())
    except Exception:
        alias = None
    if alias:
        presented.append({"rank": 0, "name": alias["name"],
                          "score": alias["score"], "confirmed": False,
                          "requires_pharmacist_review": True,
                          "evidence": alias["evidence"]})
        if state == "abstain_unreadable":
            state = "requires_pharmacist_review"
    for rank, item in enumerate(selected, start=1):
        entry = present_candidate(item["cand"], rank, item["evidence"],
                                  state)
        entry["score"] = round(item["score"], 3)
        entry["confirmed"] = False  # rank-first is never confirmation
        presented.append(entry)
    return {
        "raw_text": raw_text[:512] if isinstance(raw_text, str) else "",
        "state": state,
        "candidates": presented,
        "catalog": {
            "source": "name_index+seed" if index is not None else "seed",
            "index_status": index_status,
            "index_entries": len(index.entries) if index is not None
            else None,
        },
        "scope_note": "Retrieval/ranking only; pharmacist confirms.",
    }

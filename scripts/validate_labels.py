#!/usr/bin/env python3
"""Stream-validate the openFDA label partitions without loading them whole.

Checks per partition and overall: record count vs the download index,
SHA-256, JSON parse failures, required-field presence, duplicate SPL
`id` / `set_id`, unique brand/generic/substance/product-NDC counts,
clinical-section coverage, product types, effective_time range.

Original records are only read, never modified or normalized.

Requires ijson for streaming:  pip install ijson
Usage:
  PYTHONPATH=src:/tmp/pylibs python3 scripts/validate_labels.py \
      --folder ../drug-data-sources/raw/openfda-label \
      --index ../drug-data-sources/raw/openfda-download-index.json \
      --out ../drug-data-sources/label-validation.json
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import zipfile
from pathlib import Path

import ijson

SECTIONS = [
    "indications_and_usage", "dosage_and_administration", "contraindications",
    "warnings", "boxed_warning", "adverse_reactions", "drug_interactions",
    "active_ingredient", "purpose", "warnings_and_cautions",
    "pregnancy", "pediatric_use", "geriatric_use", "overdosage",
    "mechanism_of_action", "pharmacodynamics", "storage_and_handling",
    "how_supplied", "inactive_ingredient", "do_not_use", "ask_doctor",
    "stop_use", "keep_out_of_reach_of_children",
]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--folder", required=True)
    parser.add_argument("--index", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    folder = Path(args.folder)
    index = json.loads(Path(args.index).read_text(encoding="utf-8"))["results"]["drug"]["label"]
    expected = {Path(p["file"]).name: p for p in index["partitions"]}

    ids: collections.Counter = collections.Counter()
    set_ids: collections.Counter = collections.Counter()
    brands, generics, substances, ndcs, manufacturers = set(), set(), set(), set(), set()
    section_counts: collections.Counter = collections.Counter()
    product_types: collections.Counter = collections.Counter()
    missing: collections.Counter = collections.Counter()
    eff_min, eff_max = None, None
    partitions = []
    total = 0

    for name in sorted(expected):
        path = folder / name
        entry = {"file": name, "expected_records": expected[name]["records"],
                 "expected_size_mb": expected[name]["size_mb"]}
        if not path.exists():
            entry["status"] = "MISSING"
            partitions.append(entry)
            continue
        entry["bytes"] = path.stat().st_size
        entry["sha256"] = sha256(path)
        count = 0
        parse_error = None
        meta = {}
        try:
            with zipfile.ZipFile(path) as zf:
                entry["zip_test"] = "ok" if zf.testzip() is None else "BAD"
                inner = zf.namelist()[0]
                entry["inner_file"] = inner
                entry["uncompressed_bytes"] = zf.infolist()[0].file_size
                with zf.open(inner) as fh:
                    head = fh.read(4096).decode("utf-8", errors="replace")
                import re
                m = re.search(r'"last_updated":\s*"([^"]+)"', head)
                if m:
                    meta["last_updated"] = m.group(1)
                m = re.search(r'"total":\s*(\d+)', head)
                if m:
                    meta["results_total"] = int(m.group(1))
                with zf.open(inner) as fh:
                    for record in ijson.items(fh, "results.item"):
                        count += 1
                        if not isinstance(record, dict):
                            missing["non_object_record"] += 1
                            continue
                        rid, sid = record.get("id"), record.get("set_id")
                        if rid:
                            ids[rid] += 1
                        else:
                            missing["id"] += 1
                        if sid:
                            set_ids[sid] += 1
                        else:
                            missing["set_id"] += 1
                        if not record.get("effective_time"):
                            missing["effective_time"] += 1
                        else:
                            eff = str(record["effective_time"])
                            eff_min = eff if eff_min is None or eff < eff_min else eff_min
                            eff_max = eff if eff_max is None or eff > eff_max else eff_max
                        if not record.get("version"):
                            missing["version"] += 1
                        for section in SECTIONS:
                            if record.get(section):
                                section_counts[section] += 1
                        openfda = record.get("openfda") or {}
                        if not openfda:
                            missing["openfda_block"] += 1
                        for value in openfda.get("brand_name", []):
                            brands.add(value.strip().lower())
                        for value in openfda.get("generic_name", []):
                            generics.add(value.strip().lower())
                        for value in openfda.get("substance_name", []):
                            substances.add(value.strip().lower())
                        for value in openfda.get("product_ndc", []):
                            ndcs.add(value.strip())
                        for value in openfda.get("manufacturer_name", []):
                            manufacturers.add(value.strip().lower())
                        for value in openfda.get("product_type", []):
                            product_types[value] += 1
                        if not openfda.get("brand_name"):
                            missing["brand_name"] += 1
                        if not openfda.get("generic_name"):
                            missing["generic_name"] += 1
        except Exception as exc:  # parse/zip failure for this partition
            parse_error = f"{type(exc).__name__}: {exc}"
        entry.update(meta=meta, parsed_records=count, parse_error=parse_error,
                     status="ok" if parse_error is None and count == entry["expected_records"] else "CHECK")
        partitions.append(entry)
        total += count
        print(name, count, entry["status"], flush=True)

    report = {
        "source": "openFDA drug labeling (SPL)",
        "export_date": index.get("export_date"),
        "index_total_records": index.get("total_records"),
        "parsed_total_records": total,
        "partitions": partitions,
        "unique_spl_ids": len(ids),
        "duplicate_spl_ids": sum(1 for v in ids.values() if v > 1),
        "records_with_duplicated_spl_id": sum(v for v in ids.values() if v > 1),
        "unique_set_ids": len(set_ids),
        "duplicate_set_ids": sum(1 for v in set_ids.values() if v > 1),
        "unique_brand_names": len(brands),
        "unique_generic_names": len(generics),
        "unique_substances": len(substances),
        "unique_product_ndcs": len(ndcs),
        "unique_manufacturers": len(manufacturers),
        "product_types": dict(product_types.most_common()),
        "section_coverage": {s: section_counts.get(s, 0) for s in SECTIONS},
        "missing_fields": dict(missing),
        "effective_time_min": eff_min,
        "effective_time_max": eff_max,
    }
    Path(args.out).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "partitions"}, indent=2))


if __name__ == "__main__":
    main()

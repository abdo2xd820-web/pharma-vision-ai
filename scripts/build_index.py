#!/usr/bin/env python3
"""Rebuild the normalized name index from downloaded sources.

Usage:
  PYTHONPATH=src python3 scripts/build_index.py \
      --raw ../drug-data-sources/raw \
      --out ../drug-data-sources/normalized
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from pharma_vision.sources import (
    build_name_index,
    index_stats,
    load_drugeye_records,
    load_openfda_ndc,
    load_rxnorm_concepts,
    merge_egyptian,
    merge_rxnorm,
)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--raw", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    raw, out = Path(args.raw), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    index = build_name_index(load_openfda_ndc(raw / "openfda-ndc.json.zip"))
    index = merge_rxnorm(index, load_rxnorm_concepts(raw / "rxnorm-concepts.csv"))

    egyptian = load_drugeye_records(raw / "drugeye-finor249.sqlite")
    with (out / "egyptian-products.jsonl").open("w", encoding="utf-8") as fh:
        for record in egyptian:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    index = merge_egyptian(index, egyptian)

    (out / "name-index.json").write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"egyptian_records": len(egyptian), **index_stats(index)}, indent=2))


if __name__ == "__main__":
    main()
